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
