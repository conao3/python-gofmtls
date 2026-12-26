import argparse
import json
import logging
import socket
import subprocess
import sys
from collections.abc import Callable
from typing import Any, BinaryIO

from .protocol import Data, FramingError, read_packet

Request = dict[str, Any]
Response = dict[str, Any] | None

LOGGER = logging.getLogger(__name__)
FORMAT_TIMEOUT = 15


class RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def get_tcp_data(s: socket.socket) -> bytes | None:
    # Do not buffer across calls: this compatibility helper returns one frame.
    with s.makefile("rb", buffering=0) as stream:
        packet = read_packet(stream)
    if packet is None:
        return None
    headers, data = packet
    return headers + data.body


def json_rpc_dict(d: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", **d}


def _params(req: Request) -> dict[str, Any]:
    params = req.get("params", {})
    if not isinstance(params, dict):
        raise RpcError(-32602, "Expected named parameters")
    return params


def _uri(document: Any) -> str:
    uri = document.get("uri") if isinstance(document, dict) else None
    if not isinstance(uri, str) or not uri:
        raise RpcError(-32602, "Expected a text document URI")
    return uri


def _source(document: dict[str, Any]) -> str:
    text = document.get("text")
    if not isinstance(text, str):
        raise RpcError(-32602, "Expected document text")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise RpcError(-32602, "Document text must be valid Unicode") from exc
    return text


def _run_formatter(command: list[str], source: bytes | None = None) -> str:
    try:
        result = subprocess.run(
            command,
            input=source,
            stdin=subprocess.DEVNULL if source is None else None,
            capture_output=True,
            timeout=FORMAT_TIMEOUT,
            check=True,
        )
    except FileNotFoundError as exc:
        raise RpcError(-32603, f"{command[0]} was not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise RpcError(-32603, f"{command[0]} timed out") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise RpcError(
            -32603, detail or f"{command[0]} exited with status {exc.returncode}"
        ) from exc
    except OSError as exc:
        raise RpcError(-32603, f"Could not run {command[0]}: {exc.strerror}") from exc

    try:
        return result.stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RpcError(-32603, f"{command[0]} produced invalid UTF-8") from exc


def handler_initialize(req: Request) -> Response:
    return {
        "result": {
            "capabilities": {
                "textDocumentSync": {"openClose": True, "change": 1},
                "documentFormattingProvider": True,
                "executeCommandProvider": {"commands": ["format"]},
            }
        }
    }


def handler_workspace_executeCommand(req: Request) -> Response:
    params = _params(req)
    command = params.get("command")
    if not isinstance(command, str):
        raise RpcError(-32602, "Expected a command name")
    if command != "format":
        raise RpcError(-32602, f"Unknown command: {command}")
    arguments = params.get("arguments")
    if (
        not isinstance(arguments, list)
        or not arguments
        or not isinstance(arguments[0], str)
    ):
        raise RpcError(-32602, "format expects a Go file path")
    filepath = arguments[0]
    if not filepath or "\x00" in filepath:
        raise RpcError(-32602, "format expects a Go file path")

    try:
        filepath.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise RpcError(-32602, "Go file path must be valid Unicode") from exc

    _run_formatter(["go", "fmt", "--", filepath])
    return {"result": None}


handlers: dict[str, Callable[[Request], Response]] = {
    "initialize": handler_initialize,
    "workspace/executeCommand": handler_workspace_executeCommand,
}


def handler(req: Request) -> Response:
    method = req.get("method")
    fn = handlers.get(method) if isinstance(method, str) else None
    return None if fn is None else fn(req)


class Session:
    def __init__(self) -> None:
        self.documents: dict[str, str] = {}
        self.shutdown = False
        self._initialized = False

    def _notification(self, method: str, req: Request) -> None:
        if method not in {
            "textDocument/didOpen",
            "textDocument/didChange",
            "textDocument/didClose",
        }:
            return
        params = _params(req)
        document = params.get("textDocument")
        uri = _uri(document)
        if method == "textDocument/didOpen":
            self.documents[uri] = _source(document)
        elif method == "textDocument/didClose":
            self.documents.pop(uri, None)
        elif uri in self.documents:
            changes = params.get("contentChanges")
            if not isinstance(changes, list) or any(
                not isinstance(change, dict)
                or "range" in change
                or "rangeLength" in change
                for change in changes
            ):
                raise RpcError(-32602, "Expected full document changes")
            # Validate the whole notification before replacing the prior text.
            texts = [_source(change) for change in changes]
            if texts:
                self.documents[uri] = texts[-1]

    def _format_document(self, req: Request) -> Response:
        uri = _uri(_params(req).get("textDocument"))
        if uri not in self.documents:
            raise RpcError(-32602, "Document is not open")
        source = self.documents[uri]
        formatted = _run_formatter(["gofmt"], source.encode("utf-8"))
        if formatted == source:
            return {"result": []}
        # LSP defaults to UTF-16 code units and accepts LF, CRLF and CR line endings.
        normalized = source.replace("\r\n", "\n").replace("\r", "\n")
        last_line = normalized[normalized.rfind("\n") + 1 :]
        end = {
            "line": normalized.count("\n"),
            "character": len(last_line.encode("utf-16-le")) // 2,
        }
        return {
            "result": [
                {
                    "range": {"start": {"line": 0, "character": 0}, "end": end},
                    "newText": formatted,
                }
            ]
        }

    def handle(self, req: Any) -> Response:
        if (
            not isinstance(req, dict)
            or req.get("jsonrpc") != "2.0"
            or not isinstance(method := req.get("method"), str)
        ):
            return _rpc_error(None, -32600, "Invalid request")

        if "id" not in req:
            if self._initialized and not self.shutdown:
                try:
                    self._notification(method, req)
                except RpcError as exc:
                    LOGGER.warning("Ignoring invalid %s notification: %s", method, exc)
            return None

        request_id = req["id"]
        if type(request_id) not in (int, str, type(None)):
            return _rpc_error(None, -32600, "Invalid request ID")

        try:
            if self.shutdown:
                raise RpcError(-32600, "Server has shut down")
            if method == "initialize":
                if self._initialized:
                    raise RpcError(-32600, "Server is already initialized")
            elif not self._initialized:
                raise RpcError(-32002, "Server is not initialized")
            if method == "shutdown":
                self.shutdown = True
                response = {"result": None}
            elif method == "textDocument/formatting":
                response = self._format_document(req)
            else:
                response = handler(req)
                if response is None:
                    raise RpcError(-32601, "Method not found")
                if method == "initialize":
                    self._initialized = True
        except RpcError as exc:
            return _rpc_error(request_id, exc.code, str(exc))
        return json_rpc_dict(dict(response, id=request_id))


def _rpc_error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return json_rpc_dict(
        {"id": request_id, "error": {"code": code, "message": message}}
    )


def _invalid_constant(value: str) -> None:
    raise ValueError(f"{value} is not a JSON value")


def serve(reader: BinaryIO, writer: BinaryIO) -> int:
    session = Session()
    try:
        while (packet := read_packet(reader)) is not None:
            _, frame = packet
            try:
                req = json.loads(
                    frame.body.decode("utf-8"), parse_constant=_invalid_constant
                )
            except (ValueError, RecursionError):
                response = _rpc_error(None, -32700, "Parse error")
            else:
                if (
                    isinstance(req, dict)
                    and req.get("jsonrpc") == "2.0"
                    and req.get("method") == "exit"
                    and "id" not in req
                ):
                    return 0 if session.shutdown else 1
                response = session.handle(req)
            if response is not None:
                writer.write(Data.from_body_dict(response).encode())
                writer.flush()
    except (FramingError, OSError) as exc:
        LOGGER.warning("Connection closed: %s", exc)
        return 1
    return 0


def main_tcp_server(port: int) -> int:
    with socket.create_server(("localhost", port)) as server:
        LOGGER.info("Listening on localhost:%s", server.getsockname()[1])
        conn, _ = server.accept()
        try:
            with conn, conn.makefile("rb") as reader, conn.makefile("wb") as writer:
                return serve(reader, writer)
        except OSError:
            # Closing the writer retries a flush that serve already reported.
            return 1


def main_stdio_server() -> int:
    return serve(sys.stdin.buffer, sys.stdout.buffer)


def _port(value: str) -> int:
    port = int(value)
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 0 and 65535")
    return port


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Go formatting language server")
    parser.add_argument(
        "-p", "--port", type=_port, help="listen on localhost instead of stdio"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    return main_stdio_server() if args.port is None else main_tcp_server(args.port)


if __name__ == "__main__":
    sys.exit(main())
