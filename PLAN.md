# Plan: Zed extension for Teal (+ Defold)

## Context
Teal (typed Lua dialect, `.tl` / `.d.tl`) has no Zed support. `defold-game/` already uses Teal through Defold's `defold/extension-teal` v1.6, so Defold compiles `.tl` to `build/tr/TealTranspiler/...lua` at build time. Goal: an extension in `zed-teal-extension/` (empty today) with highlighting, LSP (completion, diagnostics, hover, go-to-definition), and debugging. I'm assuming "team" meant Teal. This plan was checked twice by Opus subagents against current sources; their corrections are folded in.

## Dependency check
| Dependency | Status |
|---|---|
| Zed 1.31.0 | OK (builds extensions for `wasm32-wasip2`) |
| `cargo`/`rustc` 1.100 | Fedora system packages, no rustup |
| `wasm32-wasip2` std | **MISSING, and Fedora has no package for it.** Install rustup (Fedora `rustup` package or Homebrew), which would shadow the system Rust; Zed then adds the target itself, **but only if rustup's `rustc` comes first on PATH** (Zed checks `rustc --print target-libdir` first, and `/usr/bin` currently precedes `~/.cargo/bin`) |
| wasi-sdk (for grammar build) | Zed downloads it, or set `WASI_SDK_PATH`. The system clang isn't used |
| `luarocks` 3.13, `lua` 5.5.1, `luajit` | OK, but no Lua 5.4 interpreter, and tl 0.24.8 supports 5.1 to 5.4 only |
| `tl`, `cyan`, `teal-language-server` on PATH | MISSING. **A working toolchain already exists** at `defold-game/build/plugins/teal/plugins/bin/x86_64-linux/bin/` (Lua 5.4.1, server 0.1.1, tl 0.24.4, cyan 0.4.1; the `tl` wrapper is broken, `cyan` works) |
| Defold | 1.14.1 |

## Phases

### 0. Setup (needs your OK; installs software)
- Install rustup (not a Fedora wasm package), put `~/.cargo/bin` first on PATH for the environment Zed starts with, check that `which rustc` resolves to rustup's proxy, then verify a dev build works.
- Language server for development: reuse the Defold-bundled `teal-language-server` (zero install, matches what Defold builds with), or install the latest (0.3.0, needs tl 0.24.8 and C modules luv/ltreesitter/lua-cjson) via luarocks on Lua 5.4. Latest on Lua 5.5 is unproven, so don't use it. Optional, low confidence: luarocks with `--lua-version=5.1` against LuaJIT.

### 1. Scaffold + syntax
- `extension.toml`, `Cargo.toml` (`cdylib`, `zed_extension_api = "0.7.0"`), `languages/teal/config.toml` (`path_suffixes = ["tl"]`, which also covers `.d.tl`; also `line_comments = ["-- "]`, `block_comment`, `brackets`, and `debuggers = ["defold-teal"]` once Phase 4 exists). Use extension ID `teal`.
- `[grammars.teal]` -> `euclidianAce/tree-sitter-teal`, pinned `rev` (maintained, last push 2026-08).
- Queries: upstream only ships `highlights.scm`, `locals.scm`, `folds.scm`, using old Neovim capture names (`@parameter`, `@repeat`, `@conditional`, `@func`...). Translate to Zed's names (`@parameter` -> `@variable.parameter`, `@variable.builtin` -> `@variable.special`, `@repeat`/`@conditional` -> `@keyword`; drop the `@func`/`@entry`/`@base` helper captures; `folds.scm` isn't a documented Zed query, so don't rely on it), and write `brackets`, `indents`, `outline`, `textobjects`, `injections`, and consider `overrides.scm`, ourselves.
- Dev-install and test on `defold-game/main/greeter.tl`.

### 2. Language server
- `language_server_command` resolves, in order: user setting path, `worktree.which("teal-language-server")`, then `<worktree>/build/plugins/teal/plugins/bin/x86_64-linux/bin/teal-language-server` (exists after a Defold build or Fetch Libraries; the platform folder name needs per-OS handling). If none is found, return a clear error with install instructions. Note that `build/` is gitignored and wiped by a clean build, and the server needs `tlconfig.lua` at the worktree root (it fails if Zed opens the parent `RookiesGamesDefold/` folder).
- Add `language_server_initialization_options` / `workspace_configuration` and `label_for_completion` / `label_for_symbol`.
- Real feature set (v0.3.0): hover, go-to-definition, go-to-type-definition (0.3.0 only; the bundled 0.1.1 has only hover, definition, completion and signature help), completion (`.` `:`), signature help (`(`), diagnostics. **No references, rename, document symbols or formatting.** Document this honestly. The Defold-bundled 0.1.1 is older, and diagnostics may differ from luarocks versions.

### 3. Defold
- No official Defold Teal API types exist. Options: mikatuo/defold-lsp-annotations (`defold-teal-<ver>.zip`, stops at Defold 1.11.2, reported breakage), or astrochili/defold-annotations and the forum thread "Defold Teal Annotations" (forum.defold.com/t/77778), or generate `defold.d.tl` ourselves. The core API comes from the per-release `ref-doc.zip` (JSON/sdoc), not loose `.script_api` files. Start with generating, as a separate sub-task.
- Wiring: the server needs `global_env_def = "defold"` in `tlconfig.lua` and `defold.d.tl` on the include path. Check that extension-teal's build accepts this; without it, verification step 4 can't pass.
- Lifecycle snippets (`init`, `update`, `on_message`, `on_input`, `final`) in Teal types.
- Tasks: `cyan check` only (or set `build_dir` to a gitignored folder, because a plain `cyan build` writes `.lua` next to the `.tl` files and clashes with Defold's transpiled output) via a `tasks.json` plus `runnables.scm` (runnables need task definitions to work). Defold builds the Teal itself, so these are for standalone checking.
- Recommend language-specific Teal settings in `.zed/settings.json` (`hard_tabs`, etc.). Existing `*.lua` -> "Defold" mapping doesn't conflict.

### 4. Debugging (revised)
- Defold 1.14.1's engine has a **built-in DAP server** over TCP (default `127.0.0.1:8172`; `debugger.enabled/port/wait` in `game.project` or `--config`, or `debugger.start()` from Lua). mobdebug is gone, so no shim is needed.
- Implement a debug adapter extension: `[debug_adapters.defold-teal] schema_path = "debug_adapter_schemas/defold-teal.json"` (default dir is `debug_adapter_schemas/`, not `debug_adapters/`). In `src/lib.rs`: `get_dap_binary` returns `DebugAdapterBinary { command: None, connection: Some(TcpArguments{host 127.0.0.1, port 8172}) }` with an attach request (in the 0.7.0 WIT `host` is probably a `u32` IP, not a string, and there is an optional `timeout`); plus `dap_request_kind` and `dap_config_to_scenario` (note: not `dap_config_to_scheme`).
- Spike first: what source paths does the engine report for breakpoints (`main/greeter.lua`, `build/tr/...`, or `.tl`)? Teal output keeps line numbers identical to the source (verified on `greeter.tl`), so a path rewrite `.tl` <-> `.lua` should be enough, but the DAP proxy needed to do the rewrite is not guaranteed to be possible without a small local wrapper. Test record/enum-heavy files too, since the 1:1 line check used a 9-line file. Decide after the spike.
- Caveats: the editor opens its own listener for Debug > Start/Attach (port 8172 + `instance_index`), so test with Project > Build and `debugger.enabled=1`, not Debug > Start. `debugger.wait=1` holds startup until a client attaches. It works in debug/headless builds only, not release or HTML5.
- Dropped: `local-lua-debugger-vscode` (stale since 2022, Lua 5.4 unsupported, no release binaries, can't attach to editor-launched Defold). A generic non-Defold Lua debug mode is out of scope for v1.
- Reference: the installed `emmylua` extension's `emmylua_new` adapter and `lua` locator.

### 5. Release
README (setup, `tlconfig.lua` sample, Defold notes), LICENSE, icon. Publishing rules (zed.dev/docs/extensions/publishing/prerequisites): ID kebab-case without "zed"/"extension" (`teal`), allowed license (MIT), no bundled servers or adapters, and the extension must only support its own language, so the Defold types and snippets may need to ship as project files or a separate extension. No Teal extension is in the registry yet.

## Critical files
`extension.toml`, `Cargo.toml`, `src/lib.rs`, `languages/teal/*`, `debug_adapter_schemas/defold-teal.json`, `snippets/`, `tasks`. Reference only: `defold-game/tlconfig.lua`, `defold-game/game.project`, `defold-game/.zed/settings.json`, `defold-game/main/greeter.tl`, installed `~/.local/share/zed/extensions/installed/{lua,emmylua,defold}`.

## Verification
1. Dev-install in Zed; check `zed --foreground` logs for load errors.
2. Highlighting, outline, indentation on `greeter.tl` and a file with records, enums and generics.
3. LSP: type-error diagnostic, completion on `M.` / `template:`, hover, cross-file go-to-definition, signature help.
4. Defold types: `go.get_position()` type-checks and completes.
5. Debug: enable the debugger in `game.project`, run with Project > Build, attach from Zed, hit a breakpoint in a `.tl` file, step, and inspect locals.
6. A `.d.tl` file gets the Teal language.
7. Zed's LSP log shows the server's capabilities.
8. No installed lua/emmylua extension claims `.tl`.
9. With no server found, the error message shows install instructions.
