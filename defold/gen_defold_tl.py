#!/usr/bin/env python3
"""Generate defold.d.tl (Teal declarations for the Defold runtime API).

Input : the `ref-doc.zip` asset of a Defold release (or an extracted `doc/`
        folder). Only the structured `*_doc.json` files are read.
Output: a single Teal declaration file, meant to be used as `global_env_def`.

Usage (stdlib only, no installs):
    python3 -I gen_defold_tl.py ref-doc.zip defold.d.tl --version 1.14.1
    python3 -I gen_defold_tl.py ref-doc.zip defold.d.tl --with-b2d-v3 --with-bullet3d

The output is deterministic for a given input.
"""
import argparse
import html
import io
import json
import os
import re
import sys
import zipfile
from collections import OrderedDict

# --- which JSON files describe the *runtime* Lua API ------------------------
SKIP_PREFIXES = (
    "dmsdk", "cs-dmsdk",            # C++/C# extension SDK
    "lua_", "luasocket",            # Lua stdlib / luasocket (Teal ships its own std)
    "editor", "engine_doc", "fontgen",
    "scripts-box2d-v2-", "scripts-box2d-v3-", "scripts-bullet3d-",  # opt-in below
)
OPT_IN = {
    "b2d_v2": "scripts-box2d-v2-",
    "b2d_v3": "scripts-box2d-v3-",
    "bullet3d": "scripts-bullet3d-",
}

# Lifecycle callbacks and Lua base functions: not part of the declarations.
SKIP_TOP_FUNCS = {
    "init", "final", "update", "fixed_update", "late_update", "on_message",
    "on_input", "on_reload", "hash", "message", "animation", "enable", "disable",
}

LUA_RESERVED = {
    "and", "break", "do", "else", "elseif", "end", "false", "for", "function",
    "goto", "if", "in", "local", "nil", "not", "or", "repeat", "return", "then",
    "true", "until", "while",
    # contextual in Teal, but problematic as names in declarations
    "record", "enum", "global", "type", "is", "interface", "userdata", "where",
}

PRIMS = {"number", "integer", "string", "boolean", "nil", "any", "thread"}
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Hand-written core value types (fields come from the CLASS entries).
METAMETHODS = {
    "vector3": [
        "metamethod __add: function(vector3, vector3): vector3",
        "metamethod __sub: function(vector3, vector3): vector3",
        "metamethod __mul: function(vector3, number): vector3",
        "metamethod __mul: function(number, vector3): vector3",
        "metamethod __unm: function(vector3): vector3",
        "metamethod __eq: function(vector3, vector3): boolean",
    ],
    "vector4": [
        "metamethod __add: function(vector4, vector4): vector4",
        "metamethod __sub: function(vector4, vector4): vector4",
        "metamethod __mul: function(vector4, number): vector4",
        "metamethod __mul: function(number, vector4): vector4",
        "metamethod __unm: function(vector4): vector4",
        "metamethod __eq: function(vector4, vector4): boolean",
    ],
    "quaternion": [
        "metamethod __mul: function(quaternion, quaternion): quaternion",
        "metamethod __eq: function(quaternion, quaternion): boolean",
    ],
    "matrix4": [
        "metamethod __mul: function(matrix4, matrix4): matrix4",
        "metamethod __mul: function(matrix4, vector4): vector4",
        "metamethod __eq: function(matrix4, matrix4): boolean",
    ],
    "hash": [
        # `hash` is both a function and a type in Defold. Teal has a single
        # namespace for global values and types, so the type is made callable.
        "metamethod __call: function(self: hash, s: string): hash",
        "metamethod __eq: function(hash, hash): boolean",
    ],
    "url": [
        "metamethod __eq: function(url, url): boolean",
    ],
    "node": [
        "metamethod __eq: function(node, node): boolean",
    ],
}
# `vector` (dynamic numeric vector): indexable array of numbers.
VECTOR_DECL = [
    "global record vector is {number}, userdata",
    "end",
]


def clean(text, limit=400):
    text = re.sub(r"<[^>]+>", "", text or "")
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "..."
    return text


def safe_name(n):
    return n + "_" if n in LUA_RESERVED else n


# --- type expression parsing -------------------------------------------------
def split_top(s, sep):
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch in "<({[":
            depth += 1
        elif ch in ">)}]":
            depth -= 1
        if ch == sep and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return [p.strip() for p in out]


class Types:
    def __init__(self, ns_roots, declared_global, declared_nested, rename, alias_like):
        self.alias_like = alias_like
        self.ns_roots = ns_roots
        self.rename = rename
        self.declared_global = declared_global
        self.declared_nested = declared_nested
        self.unknown = {}
        self.collapsed = 0

    def nominal(self, name):
        if name in PRIMS:
            return name
        if name in ("bool",):
            return "boolean"
        if name in ("uint32_t", "int", "uint", "long"):
            return "integer"
        if name in ("userdata", "table", "{}", "object", "function"):
            return {"table": "{any:any}", "{}": "{any:any}", "function": "function"}.get(name, "any")
        if name == "...":
            return "any"
        if name.startswith('"') or name.startswith("'"):
            return "string"
        if "." in name:
            root = name.split(".")[0]
            if root in self.ns_roots:
                full = name
            else:
                full = name.replace(".", "_")
            if full in self.declared_nested or full in self.declared_global:
                return self.rename.get(full, full)
        elif name in self.declared_global:
            return name
        self.unknown[name] = self.unknown.get(name, 0) + 1
        return "any"

    def expr(self, t):
        t = t.strip()
        if not t:
            return "any"
        parts = split_top(t, "|")
        if len(parts) > 1:
            conv = []
            for p in parts:
                if p == "nil":
                    continue
                c = self.expr(p)
                if c not in conv:
                    conv.append(c)
            if not conv:
                return "nil"
            if "any" in conv:
                return "any"
            # Teal cannot discriminate a union of several table/userdata types.
            tablish = [c for c in conv if c.startswith("{") or (
                c not in PRIMS and c not in ("function",) and c not in self.alias_like)]
            if len(tablish) > 1:
                self.collapsed += 1
                return "any"
            return " | ".join(conv)
        if t.startswith("(") and t.endswith(")") and split_top(t[1:-1], "|") != [t[1:-1]]:
            return self.expr(t[1:-1])
        if t.startswith("(") and t.endswith(")"):
            return self.expr(t[1:-1])
        if t.endswith("[]"):
            return "{" + self.expr(t[:-2]) + "}"
        m = re.match(r"^table<(.*)>$", t)
        if m:
            kv = split_top(m.group(1), ",")
            if len(kv) == 2:
                k, v = self.expr(kv[0]), self.expr(kv[1])
                if " | " in k:
                    k = "any"
                return "{" + k + ":" + v + "}"
            return "{any:any}"
        if t.startswith("fun("):
            return "function"  # callbacks: keep permissive (any function)
        if t.startswith("{") or t.endswith("*"):
            return "any"
        return self.nominal(t)


# --- loading -----------------------------------------------------------------
def load_docs(src, opts):
    docs = {}
    if os.path.isdir(src):
        for n in os.listdir(src):
            docs[n] = lambda p=os.path.join(src, n): open(p, "rb").read()
    else:
        z = zipfile.ZipFile(src)
        for n in z.namelist():
            docs[os.path.basename(n)] = lambda n=n: z.read(n)
    allowed_opt = tuple(OPT_IN[k] for k in opts)
    files = []
    for n in sorted(docs):
        if not n.endswith("_doc.json"):
            continue
        if n.startswith(allowed_opt) and allowed_opt:
            files.append(n)
            continue
        if n.startswith(SKIP_PREFIXES):
            continue
        files.append(n)
    out = []
    for n in files:
        d = json.loads(docs[n]().decode("utf-8"))
        out.append((n, d))
    return out


class Node:
    def __init__(self, name):
        self.name = name
        self.children = OrderedDict()   # nested namespaces
        self.fields = OrderedDict()     # name -> list of (sig, doc)
        self.types = OrderedDict()      # name -> ('alias', target) | ('record', members)

    def child(self, name):
        if name not in self.children:
            self.children[name] = Node(name)
        return self.children[name]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ref_doc", help="ref-doc.zip or extracted doc/ directory")
    ap.add_argument("output")
    ap.add_argument("--version", default="unknown")
    ap.add_argument("--with-b2d-v2", dest="o_b2d_v2", action="store_true")
    ap.add_argument("--with-b2d-v3", dest="o_b2d_v3", action="store_true")
    ap.add_argument("--with-bullet3d", dest="o_bullet3d", action="store_true")
    ap.add_argument("--no-docs", action="store_true", help="omit doc comments")
    a = ap.parse_args()

    opts = [k for k in OPT_IN if getattr(a, "o_" + k)]
    if "b2d_v2" not in opts and "b2d_v3" not in opts:
        opts.append("b2d_v2")  # default physics API of Defold
    files = load_docs(a.ref_doc, opts)

    # Pass 1: collect elements, de-duplicated; discover namespaces and types.
    elements = []
    seen = set()
    for fname, d in files:
        for e in d["elements"]:
            key = (e["type"], e["name"], json.dumps(e.get("parameters"), sort_keys=True),
                   json.dumps(e.get("returnvalues"), sort_keys=True), json.dumps(e.get("members"), sort_keys=True))
            if key in seen:
                continue
            seen.add(key)
            elements.append(e)

    ns_roots = set()
    for e in elements:
        if e["type"] in ("FUNCTION", "CONSTANT", "VARIABLE", "ENUM") and "." in e["name"]:
            r = e["name"].split(".")[0]
            if r not in SKIP_TOP_FUNCS and r != "editor":
                ns_roots.add(r)
    ns_roots -= {"on_input", "message"}

    # Teal records share one namespace for fields and nested types: when a
    # struct/enum type has the same full name as a function, constant or
    # sub-namespace, the type gets a trailing underscore (e.g. resource.atlas_).
    value_names = set()
    for e in elements:
        n = e["name"]
        if e["type"] in ("FUNCTION", "CONSTANT", "VARIABLE"):
            value_names.add(n)
        elif e["type"] == "ENUM":
            value_names.update(m["name"] for m in e.get("members", []))
    prefixes = set()
    for n in list(value_names):
        parts = n.split(".")
        for i in range(1, len(parts)):
            prefixes.add(".".join(parts[:i]))
    rename = {}
    for e in elements:
        n = e["name"]
        if e["type"] in ("STRUCT", "ENUM", "TYPEDEF", "CLASS") and "." in n and n.split(".")[0] in ns_roots:
            if n in value_names or n in prefixes:
                rename[n] = n + "_"

    declared_global = set()
    declared_nested = set()
    for e in elements:
        n = e["name"]
        if e["type"] in ("TYPEDEF", "CLASS") and "." not in n and IDENT.match(n):
            declared_global.add(n)
        elif e["type"] in ("STRUCT", "ENUM", "TYPEDEF", "CLASS") and "." in n:
            root = n.split(".")[0]
            declared_nested.add(n if root in ns_roots else n.replace(".", "_"))
    declared_global.add("script_instance")
    alias_like = set()
    for e in elements:
        n = e["name"]
        if e["type"] == "ENUM" or (e["type"] == "TYPEDEF" and "." in n):
            full = n if n.split(".")[0] in ns_roots else n.replace(".", "_")
            alias_like.add(rename.get(full, full))
    alias_like.add("script_instance")  # {string:any}, handled as a map below
    types = Types(ns_roots, declared_global, declared_nested, rename, alias_like)

    root = Node("")
    flat_records = OrderedDict()   # flattened struct name -> members
    flat_aliases = OrderedDict()
    global_funcs = OrderedDict()   # name -> list[sig]
    global_records = OrderedDict() # typedef/class records

    def tname(full):
        return rename.get(full, full).split(".")[-1]

    def place(name):
        parts = name.split(".")
        node = root
        for p in parts[:-1]:
            node = node.child(p)
        return node, parts[-1]

    def members_to_lines(members):
        lines = []
        for m in members:
            mn = m["name"].rstrip("?")
            if not IDENT.match(mn):
                continue
            lines.append((safe_name(mn), types.expr(m.get("type", "")), clean(m.get("doc", ""), 200)))
        return lines

    def func_sig(e):
        params = []
        for p in e.get("parameters", []):
            pn = p["name"]
            tl = p.get("types") or ["any"]
            opt = str(p.get("is_optional", "False")).lower() == "true"
            if pn == "..." or pn.endswith("..."):
                params.append("...: " + types.expr(" | ".join(tl)))
                continue
            if not IDENT.match(pn):
                pn = re.sub(r"\W", "_", pn) or "arg"
            ty = types.expr(" | ".join(tl))
            if ty == "nil":
                ty = "any"
            if "nil" in tl:
                opt = True
            params.append("%s%s: %s" % (safe_name(pn), "?" if opt else "", ty))
        rets = []
        for r in e.get("returnvalues", []):
            tl = r.get("types") or ["any"]
            if tl == ["nil"]:
                continue
            rets.append(types.expr(" | ".join(tl)))
        sig = "function(" + ", ".join(params) + ")"
        if rets:
            sig += ": " + ", ".join(rets)
        return sig

    def func_doc(e):
        if a.no_docs:
            return []
        out = []
        b = clean(e.get("brief", ""), 300)
        if b:
            out.append(b)
        for p in e.get("parameters", []):
            dd = clean(p.get("doc", ""), 200)
            tl = p.get("types") or []
            tdesc = " | ".join(tl) if len(tl) > 1 else ""
            if dd or tdesc:
                out.append("@param %s%s %s" % (p["name"], " (%s)" % tdesc if tdesc else "", dd))
        for r in e.get("returnvalues", []):
            dd = clean(r.get("doc", ""), 200)
            if dd:
                out.append("@return %s" % dd)
        return out

    for e in elements:
        t, n = e["type"], e["name"]
        if t == "FUNCTION":
            if n.startswith("editor.") or n.split(".")[0] in SKIP_TOP_FUNCS or ":" in n:
                continue
            sig = func_sig(e)
            if "." not in n:
                if not IDENT.match(n) or n in LUA_RESERVED:
                    continue
                global_funcs.setdefault(n, []).append((sig, func_doc(e)))
            else:
                if n.split(".")[0] not in ns_roots:
                    continue
                node, leaf = place(n)
                if not IDENT.match(leaf):
                    continue
                node.fields.setdefault(safe_name(leaf), []).append((sig, func_doc(e)))
        elif t == "ENUM":
            rootn = n.split(".")[0]
            if rootn == "editor":
                continue
            if rootn in ns_roots and "." in n:
                node, leaf = place(n)
                leaf = tname(n)
                node.types[leaf] = ("alias", "number", clean(e.get("brief", ""), 200))
                for m in e.get("members", []):
                    mn = m["name"].split(".")[-1]
                    mnode, _ = place(m["name"])
                    if IDENT.match(mn):
                        mnode.fields.setdefault(mn, []).append((leaf, [clean(m.get("doc", ""), 200)] if not a.no_docs else []))
            else:
                flat = n.replace(".", "_")
                flat_aliases[flat] = "number"
        elif t in ("CONSTANT", "VARIABLE"):
            if n.startswith("editor.") or "." not in n or n.split(".")[0] not in ns_roots:
                continue
            ty = "any"
            if e.get("parameters"):
                ty = types.expr(" | ".join(e["parameters"][0].get("types") or ["any"]))
            node, leaf = place(n)
            if IDENT.match(leaf):
                node.fields.setdefault(leaf, []).append((ty, [clean(e.get("brief", ""), 200)] if not a.no_docs else []))
        elif t == "STRUCT":
            if n.startswith("editor.") or not IDENT.match(n.replace(".", "_")):
                continue
            ms = members_to_lines(e.get("members", []))
            if n.split(".")[0] in ns_roots and "." in n:
                node, leaf = place(n)
                leaf = tname(n)
                node.types[leaf] = ("record", ms, clean(e.get("brief", ""), 200))
            else:
                flat_records[n.replace(".", "_")] = ms
        elif t == "TYPEDEF":
            if "." in n:
                if n.split(".")[0] in ns_roots:
                    node, leaf = place(n)
                    node.types[tname(n)] = ("alias", "any", "")
                continue
            global_records[n] = ("userdata", [], clean(e.get("brief", ""), 200))
        elif t == "CLASS":
            global_records[n] = ("class", members_to_lines(e.get("members", [])), clean(e.get("brief", ""), 200))

    # --- emit ----------------------------------------------------------------
    out = io.StringIO()
    w = out.write
    w("-- Defold %s API for Teal. GENERATED by gen_defold_tl.py from ref-doc.zip. Do not edit.\n" % a.version)
    w("-- Source: https://github.com/defold/defold/releases (ref-doc.zip). Docs: https://defold.com/ref/stable/\n")
    w("--\n")
    w("-- Notes:\n")
    w("--  * `hash` is a userdata type that is also callable (`hash(\"x\")`) via a __call metamethod,\n")
    w("--    because Teal cannot declare a global function and a global type with the same name.\n")
    w("--  * Enum types (go.EASING, gui.PIVOT, ...) are aliases of `number`; their constants are typed as such.\n")
    w("--  * Callback parameters (`fun(...)` in the docs) are typed as bare `function`.\n")
    w("--  * Functions are declared as in the docs; polymorphic overloads are repeated declarations.\n\n")

    # script_instance: the `self` of Defold scripts.
    w("global type script_instance = {string:any}\n\n")

    def emit_record_body(members, indent):
        for (mn, mt, md) in members:
            if md and not a.no_docs:
                w("%s-- %s\n" % (indent, md))
            w("%s%s: %s\n" % (indent, mn, mt))

    # core userdata / class types
    order = sorted(global_records)
    for n in order:
        kind, ms, brief = global_records[n]
        if n == "vector":
            if brief and not a.no_docs:
                w("-- %s\n" % brief)
            w("\n".join(VECTOR_DECL) + "\n\n")
            continue
        if brief and not a.no_docs:
            w("-- %s\n" % brief)
        w("global record %s is userdata\n" % n)
        emit_record_body(ms, "\t")
        for mm in METAMETHODS.get(n, []):
            w("\t%s\n" % mm)
        w("end\n\n")
    for n in ("vector3", "vector4", "quaternion", "matrix4", "hash", "url", "node", "vector"):
        if n not in global_records and n not in ("vector",):
            sys.stderr.write("warning: expected core type %s missing from docs\n" % n)

    # flattened aliases/records (e.g. on_input_action)
    for n, tgt in sorted(flat_aliases.items()):
        w("global type %s = %s\n" % (n, tgt))
    if flat_aliases:
        w("\n")
    for n, ms in sorted(flat_records.items()):
        w("global record %s\n" % n)
        emit_record_body(ms, "\t")
        w("end\n\n")

    def emit_node(node, indent, top):
        for tn, spec in sorted(node.types.items()):
            if spec[0] == "alias":
                if spec[2] and not a.no_docs:
                    w("%s-- %s\n" % (indent, spec[2]))
                w("%stype %s = %s\n" % (indent, tn, spec[1]))
            else:
                if spec[2] and not a.no_docs:
                    w("%s-- %s\n" % (indent, spec[2]))
                w("%srecord %s\n" % (indent, tn))
                emit_record_body(spec[1], indent + "\t")
                w("%send\n" % indent)
        names = sorted(set(node.children) | set(node.fields))
        for fname in names:
            if fname in node.children and fname not in node.fields:
                ch = node.children[fname]
                # a namespace may also hold types named like it; keep as nested record
                w("%srecord %s\n" % (indent, safe_name(fname)))
                emit_node(ch, indent + "\t", False)
                w("%send\n" % indent)
                continue
            seen_sigs = []
            for sig, doc in node.fields.get(fname, []):
                if sig in seen_sigs:
                    continue
                seen_sigs.append(sig)
                for line in doc:
                    w("%s-- %s\n" % (indent, line))
                w("%s%s: %s\n" % (indent, fname, sig))

    for rn in sorted(ns_roots):
        node = root.children.get(rn)
        if node is None:
            continue
        if rn in global_records or rn in global_funcs:
            sys.stderr.write("warning: namespace %s clashes with another global\n" % rn)
            continue
        w("global record %s\n" % rn)
        emit_node(node, "\t", True)
        w("end\n\n")

    w("-- Global functions\n")
    for fn, sigs in sorted(global_funcs.items()):
        if fn in ns_roots or fn in global_records:
            continue
        done = []
        for sig, doc in sigs:
            if sig in done:
                continue
            done.append(sig)
            for line in doc:
                w("-- %s\n" % line)
            w("global %s: %s\n" % (fn, sig))
    w("\n")

    with open(a.output, "w", encoding="utf-8", newline="\n") as f:
        f.write(out.getvalue())
    if types.unknown:
        sys.stderr.write("unions collapsed to any (several table/userdata members): %d\n" % types.collapsed)
        sys.stderr.write("types mapped to any: %s\n" % ", ".join("%s(%d)" % kv for kv in sorted(types.unknown.items())))
    sys.stderr.write("wrote %s (%d lines)\n" % (a.output, out.getvalue().count("\n")))


if __name__ == "__main__":
    main()
