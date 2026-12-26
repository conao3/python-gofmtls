import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from gofmtls.main import Data, get_tcp_data, main_tcp_server, serve
from gofmtls.protocol import FramingError, read_packet


def message(method, **fields):
    return {"jsonrpc": "2.0", "method": method, **fields}


def frame(message):
    return Data.from_body_dict(message).encode()


def raw_frame(body):
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


def responses(data):
    stream = io.BytesIO(data)
    messages = []
    while (packet := read_packet(stream)) is not None:
        messages.append(json.loads(packet[1].body))
    return messages


def exchange(*messages):
    reader = io.BytesIO(
        b"".join(item if isinstance(item, bytes) else frame(item) for item in messages)
    )
    writer = io.BytesIO()
    code = serve(reader, writer)
    return code, responses(writer.getvalue())


def exchange_initialized(*messages):
    code, [_, *replies] = exchange(message("initialize", id="init"), *messages)
    return code, replies


def opened(uri, text):
    return message(
        "textDocument/didOpen", params={"textDocument": {"uri": uri, "text": text}}
    )


def changed(uri, *changes):
    return message(
        "textDocument/didChange",
        params={"textDocument": {"uri": uri}, "contentChanges": list(changes)},
    )


def formatting(uri, request_id):
    return message(
        "textDocument/formatting", id=request_id, params={"textDocument": {"uri": uri}}
    )


def execute(arguments, request_id=1):
    return message(
        "workspace/executeCommand",
        id=request_id,
        params={"command": "format", "arguments": arguments},
    )


class ShortReads(io.BytesIO):
    def read(self, size=-1):
        return super().read(min(size, 133))


class NoData(io.BytesIO):
    def read(self, size=-1):
        return None


class FramingTests(unittest.TestCase):
    def test_two_frames_with_short_reads_and_unicode_byte_length(self):
        body = '{"text":"' + "猫🐈" * 180 + '"}'
        wire = raw_frame(body.encode())
        first = wire.replace(
            b"Content-Length:",
            b"Content-Type: application/vscode-jsonrpc; charset=utf-8\r\ncontent-length:\t",
        )
        connection = ShortReads(first + frame(message("shutdown", id=2)))
        raw, data = read_packet(connection)
        self.assertTrue(raw.startswith(b"Content-Type"))
        self.assertEqual(json.loads(data.body)["text"], "猫🐈" * 180)
        self.assertEqual(
            data.header[b"content-length"], str(len(body.encode())).encode()
        )
        self.assertEqual(json.loads(read_packet(connection)[1].body)["id"], 2)
        self.assertIsNone(read_packet(connection))

    def test_content_length_is_regenerated_on_encoding(self):
        data = Data(
            header={b"content-length": b"999", b"Content-Type": b"example"},
            body=b"short",
        )
        encoded = data.encode()
        self.assertEqual(
            encoded, b"Content-Length: 5\r\nContent-Type: example\r\n\r\nshort"
        )
        round_trip = Data.from_body_bytes_with_parse(encoded)
        self.assertEqual(round_trip.header[b"Content-Type"], b"example")
        self.assertEqual(round_trip.body, b"short")

    def test_bad_header_or_truncated_body_does_not_parse(self):
        for raw in (
            b"Content-Type: application/json\r\n\r\n{}",
            b"Content-Length: 2\r\n",
            b"Content-Length: 3\r\n\r\n{}",
        ):
            with self.subTest(raw=raw), self.assertRaises(FramingError):
                read_packet(io.BytesIO(raw))

    def test_both_parsers_require_crlf_header_lines(self):
        for field in (b"X: a\nb", b"X: a\rb", b"X: a\r", b"X\r: a", b"\nX: a"):
            raw = field + b"\r\nContent-Length: 2\r\n\r\n{}"
            with self.subTest(field=field):
                with self.assertRaises(FramingError):
                    read_packet(io.BytesIO(raw))
                with self.assertRaises(FramingError):
                    Data.from_body_bytes_with_parse(raw)

    def test_line_endings_in_body_are_preserved(self):
        raw = raw_frame(b"\r\n\r\n\n\r")
        self.assertEqual(read_packet(io.BytesIO(raw))[1].body, b"\r\n\r\n\n\r")
        self.assertEqual(Data.from_body_bytes_with_parse(raw).body, b"\r\n\r\n\n\r")

    def test_body_reads_handle_empty_missing_and_unavailable_data(self):
        self.assertEqual(read_packet(NoData(raw_frame(b"")))[1].body, b"")
        for stream in (
            NoData(raw_frame(b"{}")),
            io.BytesIO(b"Content-Length: 2\r\n\r\n"),
            ShortReads(raw_frame(b"x" * 200)[:-1]),
        ):
            with (
                self.subTest(stream=stream),
                self.assertRaisesRegex(FramingError, "EOF within LSP body"),
            ):
                read_packet(stream)

    def test_compatibility_helper_leaves_next_frame_for_next_call(self):
        # A fake socket exposes the same unbuffered stream to each call without a
        # real listening socket or TCP connection.
        stream = ShortReads(
            frame(message("initialize", id=1)) + frame(message("shutdown", id=2))
        )
        context = MagicMock()
        context.__enter__.return_value = stream
        connection = MagicMock()
        connection.makefile.return_value = context
        for request_id in (1, 2):
            payload = Data.from_body_bytes_with_parse(get_tcp_data(connection))
            self.assertEqual(json.loads(payload.body)["id"], request_id)
        self.assertIsNone(get_tcp_data(connection))
        connection.makefile.assert_called_with("rb", buffering=0)


class ServerTests(unittest.TestCase):
    def test_json_rpc_errors_and_notifications(self):
        code, replies = exchange(
            raw_frame(b"not JSON"),
            raw_frame(b"null"),
            message("initialize", id=0),
            message("unavailable", id=1),
            message("unavailable"),
            message("shutdown", id="done"),
            message("initialize", id=2),
            message("exit"),
        )
        self.assertEqual(code, 0)
        self.assertEqual([r["id"] for r in replies], [None, None, 0, 1, "done", 2])
        self.assertEqual([r["error"]["code"] for r in replies[:2]], [-32700, -32600])
        self.assertEqual(replies[3]["error"]["code"], -32601)
        capabilities = replies[2]["result"]["capabilities"]
        self.assertEqual(
            capabilities["textDocumentSync"], {"openClose": True, "change": 1}
        )
        self.assertIs(capabilities["documentFormattingProvider"], True)
        self.assertEqual(
            capabilities["executeCommandProvider"], {"commands": ["format"]}
        )
        self.assertIsNone(replies[4]["result"])
        self.assertEqual(replies[5]["error"]["code"], -32600)

    @patch("gofmtls.main.subprocess.run")
    def test_messages_before_initialize_are_rejected_or_dropped(self, run):
        uri = "untitled:example.go"
        code, replies = exchange(
            opened(uri, "package main\n"),
            formatting(uri, 1),
            execute(["example.go"], 2),
            message("unavailable", id=3),
            message("shutdown", id=4),
            message("initialize", id=5),
            formatting(uri, 6),
            message("shutdown", id=7),
            message("exit"),
        )
        self.assertEqual(code, 0)
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual([r["error"]["code"] for r in replies[:4]], [-32002] * 4)
        self.assertIn("capabilities", replies[4]["result"])
        # The early didOpen was dropped, so the document is still unknown.
        self.assertEqual(replies[5]["error"]["code"], -32602)
        self.assertIsNone(replies[6]["result"])
        run.assert_not_called()

    def test_repeated_initialize_is_rejected_without_ending_session(self):
        _, replies = exchange_initialized(
            message("initialize", id=1), message("shutdown", id=2)
        )
        self.assertEqual(replies[0]["error"]["code"], -32600)
        self.assertIsNone(replies[1]["result"])

    def test_exit_without_shutdown_returns_unsuccessful_status(self):
        self.assertEqual(exchange(message("exit")), (1, []))

    def test_incomplete_frame_returns_unsuccessful_status(self):
        with self.assertLogs("gofmtls.main", "WARNING"):
            self.assertEqual(exchange(b"Content-Length: 2\r\n\r\n{"), (1, []))

    @patch("gofmtls.main.socket.create_server")
    def test_tcp_preserves_localhost_port_and_uses_same_framing(self, create_server):
        listener = create_server.return_value.__enter__.return_value
        connection = MagicMock()
        listener.accept.return_value = (connection, ("localhost", 0))
        reader = io.BytesIO(frame(message("initialize", id=1)))
        writer = io.BytesIO()
        connection.makefile.return_value.__enter__.side_effect = [reader, writer]
        self.assertEqual(main_tcp_server(15329), 0)
        create_server.assert_called_once_with(("localhost", 15329))
        self.assertEqual(responses(writer.getvalue())[0]["id"], 1)

    @patch("gofmtls.main.socket.create_server")
    def test_tcp_client_disconnect_before_response_returns_unsuccessful_status(
        self, create_server
    ):
        connection, client = socket.socketpair()
        listener = create_server.return_value.__enter__.return_value
        listener.accept.return_value = (connection, ("localhost", 0))
        with client:
            client.sendall(frame(message("initialize", id=1)))
        with self.assertLogs("gofmtls.main", "WARNING"):
            self.assertEqual(main_tcp_server(15329), 1)
        self.assertEqual(connection.fileno(), -1)

    @patch("gofmtls.main.subprocess.run")
    def test_legacy_command_reports_bad_arguments_and_runs_go_fmt_for_a_path(self, run):
        run.return_value.stdout = b"example.go\n"
        _, replies = exchange_initialized(
            execute([], 1), execute(["path with spaces/example.go"], 2)
        )
        self.assertEqual(replies[0]["error"]["code"], -32602)
        self.assertIsNone(replies[1]["result"])
        self.assertEqual(
            run.call_args.args[0], ["go", "fmt", "--", "path with spaces/example.go"]
        )
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    @patch("gofmtls.main.subprocess.run")
    def test_formatter_failures_are_reported_without_stopping_server(self, run):
        run.side_effect = [
            FileNotFoundError(),
            subprocess.TimeoutExpired("go", 15),
            subprocess.CalledProcessError(2, "go", stderr=b"example.go: invalid Go"),
        ]
        _, replies = exchange_initialized(
            execute(["example.go"], 1),
            execute(["example.go"], 2),
            execute(["example.go"], 3),
            message("shutdown", id=4),
        )
        self.assertEqual(
            [reply["error"]["code"] for reply in replies[:3]], [-32603] * 3
        )
        self.assertIn("not found", replies[0]["error"]["message"])
        self.assertIn("timed out", replies[1]["error"]["message"])
        self.assertEqual(replies[2]["error"]["message"], "example.go: invalid Go")
        self.assertIsNone(replies[3]["result"])

    @patch("gofmtls.main.subprocess.run")
    def test_full_sync_and_utf16_range_for_unsaved_text(self, run):
        run.return_value.stdout = b"package main\n\n// formatted\n"
        uri = "untitled:example.go"
        source = "package main\r\n// 🐈"
        _, replies = exchange_initialized(
            opened(uri, "package other"),
            changed(uri, {"text": "package temp"}, {"text": source}),
            formatting(uri, 1),
            message("textDocument/didClose", params={"textDocument": {"uri": uri}}),
            formatting(uri, 2),
        )
        [edit] = replies[0]["result"]
        self.assertEqual(edit["range"]["end"], {"line": 1, "character": 5})
        self.assertEqual(edit["newText"], "package main\n\n// formatted\n")
        self.assertEqual(run.call_args.args[0], ["gofmt"])
        self.assertEqual(run.call_args.kwargs["input"], source.encode())
        self.assertEqual(replies[1]["error"]["code"], -32602)

    @patch("gofmtls.main.subprocess.run")
    def test_invalid_change_preserves_text_and_noop_returns_empty_edits(self, run):
        run.return_value.stdout = b"package main\n"
        uri = "untitled:example.go"
        with self.assertLogs("gofmtls.main", "WARNING"):
            _, replies = exchange_initialized(
                opened(uri, "package main\n"),
                changed(
                    uri, {"text": "package other\n"}, {"range": {}, "text": "broken"}
                ),
                formatting(uri, 1),
            )
        self.assertEqual(replies[0]["result"], [])
        self.assertEqual(run.call_args.kwargs["input"], b"package main\n")


@unittest.skipUnless(
    shutil.which("gofmt") and shutil.which("go"), "Go toolchain unavailable"
)
class EntryPointTests(unittest.TestCase):
    def test_real_stdio_entry_point_preserves_stdout_and_go_fmt_compatibility(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            directory = Path(temp)
            legacy = directory / "legacy sample.go"
            source = 'package sample\nfunc Info(){println("日本語")}\n'
            legacy.write_text(source, encoding="utf-8")
            uri = (directory / "editor.go").as_uri()
            requests = [
                message("initialize", id=1),
                opened(uri, source),
                formatting(uri, 2),
                execute([str(legacy)], 3),
                message("shutdown", id=4),
                message("exit"),
            ]
            proc = subprocess.run(
                [sys.executable, "-m", "gofmtls.main"],
                input=b"".join(map(frame, requests)),
                capture_output=True,
                check=False,
                timeout=25,
                cwd=directory,
                env={
                    **{
                        key: os.environ[key]
                        for key in ("PATH", "SYSTEMROOT")
                        if key in os.environ
                    },
                    "HOME": str(directory),
                    "XDG_CONFIG_HOME": str(directory / "config"),
                    "XDG_CACHE_HOME": str(directory / "cache"),
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")
                    + os.pathsep
                    + os.getenv("PYTHONPATH", ""),
                    "GOPROXY": "off",
                    "GOSUMDB": "off",
                    "GOTOOLCHAIN": "local",
                    "GOENV": "off",
                    "GOWORK": "off",
                    "GOPATH": str(directory / "gopath"),
                    "GOCACHE": str(directory / "gocache"),
                },
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode())
            self.assertEqual(proc.stderr, b"")
            replies = responses(proc.stdout)
            self.assertEqual([reply["id"] for reply in replies], [1, 2, 3, 4])
            expected = 'package sample\n\nfunc Info() { println("日本語") }\n'
            [edit] = replies[1]["result"]
            self.assertEqual(edit["newText"], expected)
            self.assertEqual(edit["range"]["end"], {"line": 2, "character": 0})
            self.assertFalse((directory / "editor.go").exists())
            self.assertIsNone(replies[2]["result"], replies[2])
            self.assertEqual(legacy.read_text(encoding="utf-8"), expected)


if __name__ == "__main__":
    unittest.main()
