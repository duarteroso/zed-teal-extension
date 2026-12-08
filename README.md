# Teal for Zed

Syntax highlighting, `teal-language-server` integration and (for Defold projects) debugging for the [Teal](https://github.com/teal-language/tl) language (`.tl`, `.d.tl`).

## Language server
Resolved in order: `lsp.teal-language-server.binary.path` setting, `teal-language-server` on PATH, then the copy bundled by Defold at `<worktree>/build/plugins/teal/plugins/bin/<platform>/bin/`. Install with `luarocks install teal-language-server`.
Open the folder containing `tlconfig.lua` as the worktree root. Features: hover, go-to-definition, completion, signature help, diagnostics (no references, rename, symbols or formatting).

## Defold
See `defold/README.md` for generated `defold.d.tl` types, a `tlconfig.sample.lua`, snippets and tasks (copy them into your project).

## Debugging (Defold 1.14+, attach only)
Set `debugger.enabled=1` in `game.project`, run with Project > Build (not Debug > Start), then attach from Zed with adapter `defold-teal`:
```json
[{ "label": "Defold attach", "adapter": "defold-teal", "request": "attach", "host": "127.0.0.1", "port": 8172 }]
```
A small Node shim rewrites `.tl` <-> `.lua` paths. Details: `docs/debug-spike.md`. Debug builds only.

## Development
Needs rustup with the `wasm32-wasip2` target, then `zed: install dev extension`.
