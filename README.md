<p align="center"><img src="docs/assets/banner.png" alt="gofmtls: A simple language server for Go formatting" width="880"></p>
<p align="center"><strong>A simple language server for Go formatting</strong></p>
<p align="center"><a href="LICENSE"><img src="https://img.shields.io/github/license/conao3/python-gofmtls" alt="License"></a> <a href="https://github.com/conao3/python-gofmtls/stargazers"><img src="https://img.shields.io/github/stars/conao3/python-gofmtls?style=flat" alt="GitHub stars"></a></p>
<p align="center"><a href="#installation">Install</a> | <a href="#usage">Usage</a> | <a href="#license">License</a></p>

Editors with LSP clients sometimes only need standard `gofmt` formatting without running a full-featured Go analysis server. `gofmtls` is a minimal Language Server Protocol server that implements `textDocument/formatting` by delegating directly to `gofmt`.

## Installation

Requires Python 3.13 or newer, PDM, and `gofmt` on your `PATH`. Clone the repository and install dependencies:

```bash
git clone https://github.com/conao3/python-gofmtls.git
cd python-gofmtls
pdm install
```

## Usage

### Stdio Mode (Default)

Start the language server over standard input and output:

```bash
pdm run gofmtls
```

### TCP Mode

Listen on a TCP port (default port example `15329`):

```bash
pdm run gofmtls -p 15329
# or
pdm run gofmtls --port 15329
```

### Emacs Eglot Example

Register `gofmtls` in `eglot-server-programs` for Go buffers:

```elisp
(with-eval-after-load 'eglot
  (add-to-list 'eglot-server-programs
               '((go-mode go-ts-mode) . ("pdm" "run" "gofmtls"))))
```

To connect over TCP when running `pdm run gofmtls -p 15329`:

```elisp
(with-eval-after-load 'eglot
  (add-to-list 'eglot-server-programs
               '((go-mode go-ts-mode) . ("localhost" 15329))))
```

## Capabilities

- Implements `textDocument/formatting` using the system `gofmt` binary.
- Supports both stdio and TCP (`-p` / `--port`) transports.

## License

Licensed under the [Apache-2.0 License](LICENSE). Copyright (c) conao3.
