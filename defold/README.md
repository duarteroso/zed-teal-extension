# Teal types and helpers for Defold

Optional companion files for using Teal in a Defold project (via `defold/extension-teal`) from an editor that runs `teal-language-server`, such as Zed. Nothing here is loaded by the Zed extension itself; copy what you need into the game project.

| File | Purpose |
|---|---|
| `defold.d.tl` | Generated Teal declarations for the Defold 1.14.1 runtime API (go, gui, vmath, msg, sys, physics, render, ...). |
| `gen_defold_tl.py` | The generator (Python 3 stdlib only). Reads Defold's `ref-doc.zip`. |
| `tlconfig.sample.lua` | `tlconfig.lua` with `global_env_def = "defold"`. |
| `snippets/teal.json` | Lifecycle snippets (`defscript`, `init`, `update`, `on_message`, `on_input`, ...). |
| `tasks.json` | Sample Zed tasks running `cyan check` (nothing is written to disk). |

## Setup

1. Copy `defold.d.tl` to the project root (or to a folder such as `types/`, then add `include_dir = { "types" }`).
2. Make the project's `tlconfig.lua` match `tlconfig.sample.lua` (the only addition to extension-teal's documented config is `global_env_def = "defold"`).
3. Optional: copy `snippets/teal.json` to `~/.config/zed/snippets/teal.json` and `tasks.json` to `<project>/.zed/tasks.json`.
4. Recommended project settings for Teal files: `"hard_tabs": true` (the game project uses tabs).

## Regenerating

```sh
curl -L -o ref-doc.zip https://github.com/defold/defold/releases/download/1.14.1/ref-doc.zip   # use a fresh empty directory
python3 -I gen_defold_tl.py ref-doc.zip defold.d.tl --version 1.14.1
```

Output is deterministic (verified: two runs are byte-identical). Optional flags: `--with-b2d-v3`, `--with-bullet3d`, `--no-docs`. By default the Box2D v2 API (`b2d.*`) is included and Bullet3D and Box2D v3 are not. Skipped on purpose: the Lua standard library (Teal ships its own), luasocket, the editor scripting API (`editor.*`), the C/C# extension SDK, and message definitions (`msg.post` takes a plain table).

Input used for the committed file: Defold 1.14.1 `ref-doc.zip` (sha256 `a4a69dcd5d4b0441fd0e81d74ba2bc055acca17583d172422598981fc1e910fe`).

## Reuse versus generate

| Option | Finding |
|---|---|
| `mikatuo/defold-lsp-annotations` | Has a Teal flavour (`defold-teal-<ver>.zip`, MIT), but the last release is 1.11.2. It types `hash` as `number` (alias `hashed`) and was produced by a C# generator with hand-written patches. Not usable for 1.14.1 without regenerating. |
| `astrochili/defold-annotations` | Releases track recent Defold versions, but this is LuaLS annotations (Lua), not Teal. Not checked beyond the release list. |
| Forum thread 77778 ("Defold Teal Annotations") | Original announcement of the mikatuo output (Aug 2024). Discussion confirms the Teal pain points: global type and function with the same name (`hash`), `repeat` as a parameter name, and that Defold had a backlog item (defold/defold#8903) to generate Teal externs officially. A docs PR (defold/defold#9420) was opened for renames; I did not verify whether it landed. |
| Defold `ref-doc.zip` | Structured `*_doc.json` per module, per release. Basis of the generator here, so any Defold version can be regenerated. |

Decision: generate from `ref-doc.zip` (reproducible, version-matched).

## How Teal limitations are handled

These are real type-precision losses, caused by checker restrictions found while validating:

- **`hash`**: Defold has both a function `hash("x")` and a userdata type `hash`. Teal allows one global with that name, so `hash` is declared as a userdata record with a `__call` metamethod. `hash("x")` returns `hash`, `local h: hash` works, and `==` is typed.
- **Unions of several userdata/table types** (`string | hash | url`, `number | vector3 | vector4`, ...) are rejected by Teal ("cannot discriminate a union"). 141 such parameters/returns are declared `any`; the original union is kept in the doc comment above the declaration. So `go.set_position("x")` is caught, but `go.delete(5)` is not.
- **Enums** (`go.EASING`, `gui.PIVOT`, ...) are `type X = number`; constants have that alias type. No protection against passing the wrong enum.
- **Callbacks** (`fun(...)` in the docs) are the bare `function` type.
- Reserved or contextual Teal words used as names get a trailing underscore (`repeat` -> `repeat_`).
- When a type has the same name as a function in the same table (for example `resource.atlas`), the type gets a trailing underscore.
- Types that the docs reference but never define (`b2BodyType`, `b2Shape`, `message.physics.ray_cast_response`) fall back to `any`.
- Names whose namespace is also a lifecycle function (`on_input.action`) are flattened: use `on_input_action`.

## Writing Teal for Defold

`.script`, `.gui_script`, `.render_script` and `.editor_script` files must be Lua: only `.tl` modules are transpiled by extension-teal. Put the logic in a Teal module (snippet `defscript`) and forward from the script:

```lua
local mod = require("main.player")
function init(self) mod.init(self) end
function update(self, dt) mod.update(self, dt) end
function on_message(self, message_id, message, sender) mod.on_message(self, message_id, message, sender) end
function on_input(self, action_id, action) return mod.on_input(self, action_id, action) end
```

## What was verified (Linux x86_64, bundled cyan 0.4.1 / tl 0.24.4 / teal-language-server 0.1.1)

- `cyan check` on the generated `defold.d.tl` plus a test module: no errors. `local p: vector3 = go.get_position()` and `go.get_position(hash("x"))` type check; `local bad: number = go.get_position()` reports `got vector3, expected number`; `go.set_position("nope")` is rejected. `vector3 * number`, `number * vector3`, `matrix4 * vector4`, `quat * quat`, `msg.url(...)`, `timer.delay`, `go.animate` with constants, and `hash` comparisons also type check.
- Output of the `defscript` snippet type checks.
- The bundled `teal-language-server` reads `global_env_def` from `tlconfig.lua`: it reports `n: got vector3, expected number` for `local n: number = go.get_position()`, global completion includes `go`, `msg`, `vmath`, and member completion on a `vector3` offers `x`, `y`, `z`. Tested by driving the server over stdio from a script, not from Zed.

### How extension-teal's build treats `tlconfig.lua` (read from `extension-teal-1.6` sources, Java `TealTranspiler`)

Defold runs `cyan build --build-dir <tmp> --prune --include-dir <project root>` with the project root as working directory, so cyan reads the project's `tlconfig.lua` and the `global_env_def` key applies to real builds too. Reproducing that exact command in a scratch project: with `defold.d.tl` at the root, or in `types/` with `include_dir = {"types"}`, the build succeeds and emits only the `.lua` files of real sources (no output for `.d.tl`, and no `require("defold")` in generated code). With the file in a subfolder and no `include_dir`: `Could not initialize Teal environment: could not predefine module 'defold'`. Without `global_env_def`: type errors on every Defold global.

Consequence: once `global_env_def` is set, the Defold editor build type-checks all `.tl` files against `defold.d.tl`, so a wrong declaration breaks the game build, not only the editor diagnostics.

## Not verified

- Nothing was run inside Zed or the Defold editor; the Defold build was reproduced only by running its `cyan build` command line by hand.
- The declarations are checked for syntax and for the usages above, not against the engine at runtime. Parameter optionality and types come from Defold's docs and inherit their mistakes.
- `--with-b2d-v3 --with-bullet3d` output parses and loads (checked with a trivial module), but mixes v2 and v3 Box2D names and was not otherwise exercised.
- Zed snippet and task file locations follow Zed's documented conventions but were not exercised in Zed.
- Windows and macOS paths in `tasks.json` are not tested.
