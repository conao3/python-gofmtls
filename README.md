<p align="center"><img src="docs/assets/banner.png" alt="gofmtls: A simple language server for Go formatting" width="880"></p>
<p align="center"><strong>A simple language server for Go formatting</strong></p>
<p align="center"><a href="https://github.com/conao3/python-gofmtls/stargazers"><img src="https://img.shields.io/github/stars/conao3/python-gofmtls?style=flat" alt="GitHub stars"></a></p>
<p align="center"><a href="#installation">Install</a> | <a href="#usage">Usage</a> | <a href="#license">License</a></p>
<h1>gofmtls</h1>

gofmtls is a lightweight Language Server Protocol (LSP) server for formatting
Go code without a full Go language server.

- Standard document formatting runs `gofmt` against the open editor buffer,
  including unsaved changes. It returns edits to the editor without writing the
  file and returns no edits when the buffer is already formatted.
- The existing `format` workspace command runs `go fmt` on a path on disk.
- Start the server over standard input and output, or listen for one client on a
  local TCP port.

## Requirements

- Python 3.13 or later
- Go toolchain (`gofmt` for editor formatting, and `go` for the workspace command)
- PDM for installing and developing from this checkout

## Installation

```sh
pdm install
```

## Usage

Configure the editor to launch `gofmtls` (or point it at the executable in the
PDM environment if it isn't on the editor's PATH). To start the server over
standard input and output yourself:

```sh
pdm run gofmtls
```

Alternatively, start the same server over TCP and connect the editor to
`localhost:15329`:

```sh
pdm run gofmtls -p 15329
```

The server expects full document updates and formats only open documents. It
uses Go's own formatting rules rather than editor-specific indentation settings.
Standard input and output are reserved for LSP messages; logs go to standard
error.

### Emacs with Eglot

When `gofmtls` is on Emacs's PATH, add this entry:

```elisp
(with-eval-after-load 'eglot
  (add-to-list 'eglot-server-programs
               '((go-mode go-ts-mode) . ("gofmtls"))))
```

For a server you've started with `-p 15329`, use `("localhost" 15329)` in
place of `("gofmtls")`. Open a Go file, run `M-x eglot`, then run
`M-x eglot-format-buffer`.

### Legacy workspace command

Clients can still issue `workspace/executeCommand` with
`{"command": "format", "arguments": ["/path/to/example.go"]}`. The server runs
`go fmt` on that path, which formats the saved file in place. Use the normal
document formatting command instead for unsaved changes.

## Development

```sh
make check
```

This runs Ruff linting, the Ruff format check, and the standard-library
`unittest` suite. The entry-point test uses locally installed `go` and `gofmt`
with temporary Go files and no network access.

## License

Apache-2.0
