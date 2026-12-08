# Phase 4 spike: debugging Teal in Defold 1.14.1 from Zed

Everything marked VERIFIED was run against Defold 1.14.1 (sha ee283d4) on Linux with a throwaway copy of
defold-game (defold-eos removed, `main/main.script` + `main/rec.tl` added, `debugger.enabled=1`, `--variant debug`)
and a hand-written DAP client. defold-game itself was not modified.

## 1. Engine DAP server (VERIFIED)

- Config keys in game.project `[debugger]` (strings in dmengine): `debugger.enabled`, `debugger.port`,
  `debugger.wait`, `debugger.address`. `debugger.start(port, [address])` from Lua also works
  (`_defold/debugger/start.lua` uses `8172 + project.instance_index`; `start_remote.lua` binds `0.0.0.0`).
- Engine log: `INFO:DEBUGGER: Lua DAP debugger listening on 127.0.0.1:8172`. Listen backlog is 1; a new client can reconnect after the previous one disconnects.
- Needs a debug engine (bob `--variant debug` and the editor's debug dmengine).
- Transport: standard `Content-Length` framing over TCP, one session at a time.
- `initialize` capabilities: configurationDone, conditional breakpoints, hit conditions, logpoints, evaluate for hovers,
  setVariable, setExpression, exceptionInfo, delayedStackTraceLoading, completions (`.` `:`), breakpointLocations,
  exception filter `uncaught`.
- Flow that works: `initialize` -> `attach` (empty args OK; reply arrives late, after configurationDone) -> `initialized` event
  -> `setBreakpoints` -> `configurationDone` -> `stopped` event (reason `breakpoint`, threadId 1, allThreadsStopped).
- `source` request is NOT supported ("Unsupported DAP request"). Only `attach` was tested; `launch` was not.
- `setBreakpoints` replies `verified:false, "Pending an executable Lua line"`, then a `breakpoint` `changed` event with
  `verified:true` once the script is loaded.

## 2. Paths reported by the engine (VERIFIED)

- Stack frames report project-relative, forward-slash, `.lua` paths of the *transpiled* module, e.g.
  `main/greeter.lua`, `main/rec.lua`, and `main/main.script` for scripts. Not `build/tr/TealTranspiler/...`, not `.tl`, not absolute.
- Breakpoint matching is by that exact string. Tested on fresh engines:
  - `main/rec.lua` line 13: hit, frame `mk` at line 13.
  - `main/rec.tl` line 13: never verified/hit.
  - `/abs/path/to/main/rec.lua`: never verified/hit. So even plain Lua needs absolute -> project-relative mapping.
  - Leading `/`, `build/tr/...` and bare names were also Pending in a post-load test (inconclusive since the modules were already loaded; not repeated on fresh engines).
- Line numbers: Teal output is line-preserving. `rec.tl` (record + enum + typed functions): all type declarations become blank lines,
  `mk` stays on line 12-13, `kind` on 17. A breakpoint at `.tl` line N maps to `.lua` line N. Caveat (UNVERIFIED): only this file and
  greeter.tl were checked; multi-line table constructors/generics/`local function` with long signatures might still shift lines.
  Zed sends absolute paths (DAP `pathFormat: path`), so the client can't be told to send relative ones.
- Frame `name` is `main` for a chunk's top level, function name otherwise.

## 3. Path rewrite without a proxy? No.

The Zed extension API gives no hook into DAP traffic, and the engine only matches the exact project-relative `.lua`
string, so connecting Zed straight to 127.0.0.1:8172 (the `connection: Some(TcpArguments)` plan) yields breakpoints that
never verify. A rewriting shim is required. It is small (~40 lines of Node, VERIFIED with a prototype below):

- Zed -> engine: any `arguments.source.path` absolute under projectRoot -> relative; `.tl` -> `.lua` (not `.d.tl`).
- Engine -> Zed: any `body.**.source.path` relative -> absolute; `.lua` -> `.tl` if the `.tl` exists; also set `source.name`.
- Verified end to end through the prototype: setBreakpoints with `/abs/.../main/rec.tl` line 13 -> stopped, stackTrace returned
  `/abs/.../main/rec.tl` line 13 and `/abs/.../main/main.script` line 5.

### Prototype (VERIFIED, stdio <-> TCP bridge; run as `node proxy.js <projectRoot> [port] [host]`)

```js
const net = require("net"), fs = require("fs"), path = require("path");
const root = path.resolve(process.argv[2] || process.cwd());
const port = +(process.argv[3] || 8172), host = process.argv[4] || "127.0.0.1";
const toEngine = (p) => {
  if (typeof p !== "string") return p;
  let r = path.isAbsolute(p) ? path.relative(root, p) : p;
  if (r.startsWith("..")) return p;
  r = r.split(path.sep).join("/");
  return r.endsWith(".tl") && !r.endsWith(".d.tl") ? r.slice(0, -3) + ".lua" : r;
};
const toZed = (s) => {
  const p = s.path;
  if (typeof p !== "string" || path.isAbsolute(p)) return;
  let abs = path.join(root, p);
  if (p.endsWith(".lua")) { const tl = abs.slice(0, -4) + ".tl"; if (fs.existsSync(tl)) abs = tl; }
  s.path = abs; s.name = path.basename(abs);       // not in the tested prototype: name stayed "rec.lua"
};
function walk(o, f) { if (o && typeof o === "object") { if (o.source && typeof o.source === "object") f(o.source);
  for (const v of Object.values(o)) walk(v, f); } }
function framer(onMsg) { let buf = Buffer.alloc(0);
  return (d) => { buf = Buffer.concat([buf, d]);
    for (;;) { const i = buf.indexOf("\r\n\r\n"); if (i < 0) return;
      const n = +/Content-Length:\s*(\d+)/i.exec(buf.slice(0, i).toString())[1];
      if (buf.length < i + 4 + n) return;
      const body = buf.slice(i + 4, i + 4 + n); buf = buf.slice(i + 4 + n); onMsg(JSON.parse(body.toString())); } }; }
const enc = (m) => { const b = Buffer.from(JSON.stringify(m)); return Buffer.concat([Buffer.from(`Content-Length: ${b.length}\r\n\r\n`), b]); };
const sock = net.connect(port, host);
sock.on("error", (e) => { console.error("defold-teal proxy: cannot reach engine: " + e.message); process.exit(1); });
sock.on("close", () => process.exit(0));
process.stdin.on("data", framer((m) => { walk(m.arguments, (s) => { s.path = toEngine(s.path); }); sock.write(enc(m)); }));
sock.on("data", framer((m) => { walk(m.body, toZed); process.stdout.write(enc(m)); }));
```

(The tested version walked `source.path` directly; this listing is the same logic with `name` fixed. Re-test after copying.)
Note `walk(m.body, ...)` also covers `breakpoint` events (`body.breakpoint.source`, if the engine ever sends one) and stackTrace frames.

## 4. Zed side (checked against zed_extension_api 0.7.0, wit/since_v0.6.0/dap.wit and src/extension_api.rs)

- Function names are exactly `get_dap_binary`, `dap_request_kind`, `dap_config_to_scenario` (plus optional `dap_locator_create_scenario`, `run_dap_locator`).
- Signatures: `get_dap_binary(&mut self, adapter_name: String, config: DebugTaskDefinition, user_provided_debug_adapter_path: Option<String>, worktree: &Worktree) -> Result<DebugAdapterBinary, String>`;
  `dap_request_kind(&mut self, adapter_name: String, config: serde_json::Value) -> Result<StartDebuggingRequestArgumentsRequest, String>`;
  `dap_config_to_scenario(&mut self, config: DebugConfig) -> Result<DebugScenario, String>`.
- `TcpArguments { port: u16, host: u32, timeout: Option<u64> }`: host IS a `u32` (not a string). `TcpArgumentsTemplate` has all-optional fields.
  `DebugAdapterBinary { command: Option<String>, arguments: Vec<String>, envs: Vec<(String,String)>, cwd: Option<String>, connection: Option<TcpArguments>, request_args: StartDebuggingRequestArguments { configuration: String, request } }`.
  Zed uses TCP only when `connection` is Some. For a stdio adapter set `connection: None`.
- Host encoding as `u32`: `u32::from(std::net::Ipv4Addr::new(127,0,0,1))` = 0x7F000001 (big-endian, as Zed converts with `Ipv4Addr::from(u32)`). UNVERIFIED (Zed source not available here; Zed side behaviour inferred).
- `DebugConfig { label, adapter, request: DebugRequest (Launch|Attach), stop_on_entry: Option<bool> }`; `DebugScenario { label, adapter, build: Option<..>, config: String (JSON), tcp_connection: Option<TcpArgumentsTemplate> }`.
- Node: `zed::node_binary_path()` exists (nodejs.wit), so the shim can run on Zed's own Node without installing anything.

### Proposed lib.rs snippets

```rust
use zed_extension_api::{self as zed, serde_json, Worktree, DebugAdapterBinary, DebugConfig, DebugRequest,
    DebugScenario, DebugTaskDefinition, StartDebuggingRequestArguments,
    StartDebuggingRequestArgumentsRequest};

const PROXY_JS: &str = include_str!("../debug_proxy/defold-dap-proxy.js"); // contents of the listing above

fn get_dap_binary(&mut self, adapter_name: String, config: DebugTaskDefinition,
        _user_path: Option<String>, worktree: &Worktree) -> Result<DebugAdapterBinary, String> {
    if adapter_name != "defold-teal" { return Err(format!("unknown adapter {adapter_name}")); }
    let cfg: serde_json::Value = serde_json::from_str(&config.config).map_err(|e| e.to_string())?;
    let port = cfg.get("port").and_then(|v| v.as_u64()).unwrap_or(8172);
    let host = cfg.get("host").and_then(|v| v.as_str()).unwrap_or("127.0.0.1");
    let root = cfg.get("projectRoot").and_then(|v| v.as_str()).map(str::to_string)
        .unwrap_or_else(|| worktree.root_path());
    let proxy = std::env::current_dir().map_err(|e| e.to_string())?.join("defold-dap-proxy.js"); // extension work dir (UNVERIFIED writable)
    std::fs::write(&proxy, PROXY_JS).map_err(|e| format!("cannot write proxy: {e}"))?;
    let node = zed::node_binary_path()?;
    Ok(DebugAdapterBinary {
        command: Some(node),
        arguments: vec![proxy.to_string_lossy().into_owned(), root, port.to_string(), host.to_string()],
        envs: vec![],
        cwd: Some(worktree.root_path()),
        connection: None, // stdio
        request_args: StartDebuggingRequestArguments { configuration: config.config, request: StartDebuggingRequestArgumentsRequest::Attach },
    })
}

fn dap_request_kind(&mut self, _adapter_name: String, _config: serde_json::Value)
        -> Result<StartDebuggingRequestArgumentsRequest, String> {
    Ok(StartDebuggingRequestArgumentsRequest::Attach) // Defold's engine is never launched by Zed
}

fn dap_config_to_scenario(&mut self, config: DebugConfig) -> Result<DebugScenario, String> {
    match config.request {
        DebugRequest::Attach(_) => {}
        DebugRequest::Launch(_) => return Err("Defold debugging is attach-only: start the game with Project > Build (debugger.enabled=1)".into()),
    }
    Ok(DebugScenario {
        label: config.label, adapter: config.adapter, build: None,
        config: r#"{"request":"attach","host":"127.0.0.1","port":8172}"#.to_string(),
        tcp_connection: None,
    })
}
```

(Not compiled here; the exact import paths/re-exports of `serde_json` should be checked with `cargo check`. If the proxy cannot
write into the work dir, fall back to a file the user places in the worktree, e.g. `.zed/defold-dap-proxy.js`.)

If, contrary to the recommendation below, a proxy-less direct attach were wanted, `connection: Some(TcpArguments { port: 8172, host: 0x7F00_0001, timeout: None })`
with `command: None` is what would be returned. It will connect but breakpoints will not bind (see section 2).

### extension.toml entries

```toml
[debug_adapters.defold-teal]
schema_path = "debug_adapter_schemas/defold-teal.json"   # default dir is debug_adapter_schemas/
```
and in `languages/teal/config.toml`: `debuggers = ["defold-teal"]`. Also add `debuggers = ["defold-teal"]` for Lua only if the extension may serve it
(publishing rule: extension should only support its own language). Example `.zed/debug.json` for users:

```json
[{ "label": "Defold attach", "adapter": "defold-teal", "request": "attach", "host": "127.0.0.1", "port": 8172 }]
```
(Adapter schema allows `request`, `host`, `port`, `projectRoot`; `dap_request_kind` ignores the config.)
Whether Zed requires `type` in debug.json: not verified.

## 5. Recommendation

Go, with a shim. The built-in server works well (breakpoints, stepping, `stackTrace`, variables, evaluate, completions all advertised;
breakpoints and stackTrace verified). Direct TCP attach is not enough: the engine matches only project-relative `.lua` paths
(`main/greeter.lua`) and Zed sends absolute `.tl` paths. Implement `get_dap_binary` to launch a ~40-line Node stdio<->TCP bridge on
Zed's own Node (`node_binary_path`) that rewrites `source.path` in both directions (prototype verified end to end incl. `.tl` breakpoint -> stop -> `.tl` stack frame).

Risks / UNVERIFIED:
- Zed behaviour not tested (no Zed run): u32 host byte order, whether an extension can write the JS file into its work dir, that Zed accepts a stdio adapter alongside `request_args`, and whether `.tl` files can even hold breakpoints in Zed without a language having `debuggers` set.
- Publishing rule "no bundled adapters": a proxy script embedded in the wasm may be questioned by reviewers; it is a path-mapper, not a debugger.
- Line mapping beyond `greeter.tl`/`rec.tl` untested; `.d.tl`-only and nested `require`d modules from dependencies (e.g. `defold-rookies/...`) unverified (non-Teal dependency scripts pass through as relative -> absolute under projectRoot, which may not exist for library paths).
- Only `attach` tested; `launch` untested. `debugger.wait=1` works as expected (engine blocks startup until the client sends configurationDone: the stop at the first line of the module occurred after attach).
- Debug engine required; release/HTML5 builds have no DAP server. Editor Debug > Start/Attach uses its own listener on 8172+instance_index, so use `bob build` / Project > Build with `debugger.enabled=1`.
- Side effect to know about: building the spike copy with bob sent the project (minus defold-eos) to Defold's public extender build server (build.defold.com) because extension-teal/rookies have native code. No local files were changed.
