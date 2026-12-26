# Stage 1 review

Full source and test inventory in audit.json. All four findings require independent review. No removal is authorized by this report.

## 1. LSP initialization

src/gofmtls/main.py:143-235 (bug)

Session tracks shutdown only. A fresh session returns -32602 for formatting an unopened URI before initialize, where LSP requires -32002. Two successive initialize requests both return capabilities. Pre-initialize didOpen also stores text.

Check request order and ignored notifications before initialization. Several tests intentionally start directly with document messages, so review their setup together.

## 2. Header line endings

src/gofmtls/protocol.py:14-26,43-50,68-84 (bug)

For b"X: a\nb\r\nContent-Length: 2\r\n\r\n{}", Data.from_body_bytes_with_parse accepts a bare LF inside X. read_packet raises FramingError on the same bytes.

Check both public parsers against a shared set of valid and malformed headers.

## 3. Go sample output

sample/main.go:15 (bug)

The %d directive receives a string. go vet sample/main.go exits 1 and the program prints a formatting diagnostic.

Confirm whether the formatting fixture intentionally contains a type error before considering %s.

## 4. Repeated length conversion

src/gofmtls/protocol.py:32-35 (duplicated logic)

Every valid Content-Length passes through int(digits) twice, once for the limit and once for the return value.

Keep the digit count guard before conversion. Check leading zeros and both sides of the body limit if reusing the parsed value.

## Retained coverage

All 14 tests check observable results, errors, calls or process state. The raw frame fixture provides independent wire bytes. Mocked formatter failures and real Go execution exercise distinct behavior. No fixed sleeps occur, including in child processes.

The documented workspace command formats saved files. The compatibility socket helper preserves frame boundaries, and the stdio adapter selects binary streams. No dead legacy path or redundant wrapper identified. Comments explain buffering, atomic updates, UTF-16, retry behavior and fixture intent. No code-restating comments identified.
