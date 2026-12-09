# Teal for Zed

Syntax highlighting and `teal-language-server` integration for the [Teal](https://github.com/teal-language/tl) language (`.tl`, `.d.tl`).

## Language server
Resolved in order: `lsp.teal-language-server.binary.path` setting, then `teal-language-server` on PATH. Install with `luarocks install teal-language-server`.
Open the folder containing `tlconfig.lua` as the worktree root. Features: hover, go-to-definition, completion, signature help, diagnostics (no references, rename, symbols or formatting).

## Development
Needs rustup with the `wasm32-wasip2` target, then `zed: install dev extension`.
