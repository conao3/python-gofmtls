# Stage 2 independent disproof

Reviewed `1a3c05ef85f05de8830820d8c6477da0ed3459b1`. The four audit findings yielded three survivors and one rejection. The two supplemental leads added one survivor and one veto.

**Survived 4 | Disproved 1 | Vetoed 1**

Python 3.14.10, Pydantic 2.14.4, Go 1.27.5. All 14 unittest tests passed without skips. Benchmarks used in-memory variants only. No fixed sleeps found. Preserve the mocked timeout and process deadlines. No API removals proposed. External consumers were not tested.

WORKFLOW_ACTIONS_LOCK_NEEDED: no

## 1. LSP initialization (survived)

`src/gofmtls/main.py:143-265`

Through serve, formatting before initialize returned -32602 instead of -32002. Session.handle stored an early didOpen, and two initialize requests both returned capabilities. LSP 3.17 Initialize Request requires dropping early notifications except exit and answering early requests with ServerNotInitialized. The once-only rule addresses the client. It does not prescribe a specific duplicate error.

Keep exit handling in serve, post-shutdown rejection and standalone handler exports. Document and command tests skip initialization, and test_json_rpc_errors_and_notifications expects -32601 before initialization. Exercise those behaviors after initialization, with separate early-message tests. Check legacy clients before changing ordering.

## 2. Header line endings (survived)

`src/gofmtls/protocol.py:14-50,68-84`

With X: a\nb followed by CRLF and a valid two-byte {} frame, Data.from_body_bytes_with_parse retained the bare LF while read_packet raised FramingError. Both accepted normal CRLF fields and both accepted a bare CR inside a value. LSP base protocol requires CRLF header lines.

Check residual CR or LF in each split header line before stripping whitespace. Leave payload bytes, valid extension headers, casing and get_tcp_data frame boundaries intact. The server uses read_packet. The public byte parser is also used by compatibility and round-trip tests.

## 3. Go sample output (survived)

`sample/main.go:15`

Go 1.27.5 vet reports a string passed to %d. Running the sample prints %!d(string=...) five times and ends with 55. The original add sample commit d71f0ed gives no indication the diagnostic is intentional. No test depends on that output. The integration test writes its own fixture.

Change only the string directive to %s. Retain the deliberately uneven layout, Japanese text and integer sum directive.

## 4. Repeated length conversion (disproved)

`src/gofmtls/protocol.py:32-35`

The conversion is repeated, but the second result is used. Reusing the first result after the digit-count guard measured only 1.025x median over nine pairs of 100000 _parse_headers calls with Content-Length: 0001234. No correctness failure. Zero padding and 16777216 were accepted, 16777217 and 5000 nines rejected.

Leave the guard and return unchanged. This does not meet the 1.5x threshold.

## 10wh. Complete large frame reads (survived)

`src/gofmtls/protocol.py:85-91`

Using the 15600169-byte frame and timer scope from 10wh.md, one warmup per variant then 24 alternating AB/BA pairs per stream gave 3.137x median for BytesIO (3.010x AB, 3.274x BA) and 1.011x for 64 KiB chunks. This measures frame decoding only. No fragmented or end-to-end speedup claimed.

The original B raises TypeError on a first read returning None instead of FramingError. Timings above include a guard before len(first) that raises FramingError('EOF within LSP body') if length and not first. Keep the zero-length shortcut and short-read loop. Compared results or exception type and message plus stream positions for full, empty, truncated, missing body and concatenated frames on BytesIO, Short and a None-returning reader.

## ci. Skip editable installation (vetoed)

`.github/workflows/ci.yml: Install dependencies`

PYTHONPATH=src and the subprocess module invocation can pass without building the distribution. The sole job's editable install exercises pdm-backend for the project declaring the gofmtls script. No equivalent packaging check replaces it. Warm local install timings do not establish hosted job savings.

Keep editable installation and actions.lock unchanged.
