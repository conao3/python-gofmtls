import json
from typing import Any, BinaryIO, Self

import pydantic

MAX_HEADER_BYTES = 8 * 1024
MAX_BODY_BYTES = 16 * 1024 * 1024


class FramingError(ValueError):
    """A broken frame means the stream cannot reliably be read further."""


def _parse_headers(raw: bytes) -> tuple[dict[bytes, bytes], int]:
    if len(raw) + 4 > MAX_HEADER_BYTES:
        raise FramingError("LSP headers are too large")

    headers = {}
    lengths = []
    for line in raw.split(b"\r\n"):
        key, separator, value = line.partition(b":")
        if not key or not separator or b"\r" in line or b"\n" in line:
            raise FramingError("Invalid LSP header")
        value = value.strip()
        headers[key] = value
        if key.lower() == b"content-length":
            lengths.append(value)

    if len(lengths) != 1 or not lengths[0].isdigit():
        raise FramingError("Expected one decimal Content-Length header")

    digits = lengths[0].lstrip(b"0") or b"0"
    if len(digits) > len(str(MAX_BODY_BYTES)) or int(digits) > MAX_BODY_BYTES:
        raise FramingError("LSP message body is too large")
    return headers, int(digits)


class Data(pydantic.BaseModel):
    header: dict[bytes, bytes]
    body: bytes

    @classmethod
    def from_body_bytes_with_parse(cls, body: bytes) -> Self:
        header, separator, payload = body.partition(b"\r\n\r\n")
        if not separator:
            raise FramingError("Missing LSP header terminator")
        headers, length = _parse_headers(header)
        if len(payload) != length:
            raise FramingError("LSP body length does not match Content-Length")
        return cls(header=headers, body=payload)

    @classmethod
    def from_body_dict(cls, d: dict[str, Any]) -> Self:
        return cls(header={}, body=json.dumps(d, allow_nan=False).encode("utf-8"))

    def encode(self) -> bytes:
        headers = {b"Content-Length": str(len(self.body)).encode("ascii")}
        headers.update(
            (key, value)
            for key, value in self.header.items()
            if key.lower() != b"content-length"
        )
        raw = b"\r\n".join(b"%b: %b" % (key, value) for key, value in headers.items())
        return raw + b"\r\n\r\n" + self.body


def read_packet(stream: BinaryIO) -> tuple[bytes, Data] | None:
    """Read exactly one frame, retaining the original wire header for callers."""
    raw = bytearray()
    while True:
        line = stream.readline(MAX_HEADER_BYTES - len(raw) + 1)
        if not line:
            if not raw:
                return None
            raise FramingError("EOF within LSP headers")
        raw.extend(line)
        if len(raw) > MAX_HEADER_BYTES:
            raise FramingError("LSP headers are too large")
        if line == b"\r\n":
            break
        if not line.endswith(b"\r\n"):
            raise FramingError("Invalid LSP header line ending")

    headers, length = _parse_headers(bytes(raw[:-4]))
    # A complete first read avoids copying large bodies through a bytearray.
    first = stream.read(length) if length else b""
    if length and not first:
        raise FramingError("EOF within LSP body")
    if len(first) == length:
        return bytes(raw), Data(header=headers, body=first)

    body = bytearray(first)
    while len(body) < length:
        chunk = stream.read(length - len(body))
        if not chunk:
            raise FramingError("EOF within LSP body")
        body.extend(chunk)
    return bytes(raw), Data(header=headers, body=bytes(body))
