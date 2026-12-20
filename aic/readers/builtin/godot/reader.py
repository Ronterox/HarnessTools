"""The Python half of reader extension godot: what gdscript.scm can't see, across files.

A scene's `[connection signal="pressed" from="StartButton" to="." method="_on_StartButton_pressed"]` links the
emitting node's unit (`hud.tscn:StartButton`) to the handler in the script of the node it connects to
(`hud.gd:_on_StartButton_pressed`): a call edge, and a `signal` fact on both. When the emitting node runs a
script (its own, or the root script of the scene it instances) that emits that signal (gdscript.scm's `emits`
facts: `start_game.emit()`), the emitting functions get a call edge to the handler too.
"""
import posixpath
import re

SECTION = re.compile(r"\[(\w+)\s*(.*?)\]\s*$")
ATTR = re.compile(r'(\w+)=(?:"([^"]*)"|([^\s\]]+))')
EXT = re.compile(r'ExtResource\(\s*"?([^")\s]+)"?\s*\)')
INSTANCE = re.compile(r'\binstance=ExtResource\(\s*"?([^")\s]+)"?\s*\)')


def _attrs(s):
    return {k: a if a or not b else b for k, a, b in ATTR.findall(s)}


def _scene(text):
    """-> (ext resources {id: res path}, nodes {node path: {script, instance}}, root node path, connections)"""
    ext, nodes, conns, root, cur = {}, {}, [], None, None
    for line in text.split("\n"):
        m = SECTION.match(line.strip()) if line.startswith("[") else None
        if m:
            kind, a = m.group(1), _attrs(m.group(2))
            cur = None
            if kind == "ext_resource" and a.get("id") and a.get("path"):
                ext[a["id"]] = a["path"]
            elif kind == "node" and a.get("name"):
                parent = a.get("parent")
                path = a["name"] if parent in (None, ".") else "%s/%s" % (parent, a["name"])
                if parent is None:
                    root = path
                inst = INSTANCE.search(m.group(2))
                cur = nodes[path] = {"script": None, "instance": inst.group(1) if inst else None}
            elif kind == "connection":
                conns.append(a)
        elif cur is not None and line.startswith("script"):
            s = EXT.search(line)
            if s:
                cur["script"] = s.group(1)
    return ext, nodes, root, conns


def _res_root(rel, marks):
    """The directory of the project.godot above `rel` ('' when none: the project's root); marks: the directories
    holding one."""
    d = posixpath.dirname(rel)
    while True:
        if d in marks:
            return d
        if not d:
            return ""
        d = posixpath.dirname(d)


def _rel(res, base):
    if not res.startswith("res://"):
        return None
    return posixpath.normpath(posixpath.join(base, res[len("res://"):])) if base else posixpath.normpath(res[6:])


def facts(files, found, ctx):
    parsed, marks = {}, {posixpath.dirname(p) for p in ctx.paths if posixpath.basename(p) == "project.godot"}

    def scene(rel):
        if rel not in parsed:
            parsed[rel] = _scene(ctx.texts[rel]) if rel in ctx.texts else ({}, {}, None, [])
        return parsed[rel]

    def script_of(rel, node, depth=0):
        """The script a scene's node runs: its own, else the root script of the scene it instances."""
        ext, nodes, root, _ = scene(rel)
        n = nodes.get(root if node == "." else node)
        if not n or depth > 4:
            return None
        base = _res_root(rel, marks)
        if n["script"] and n["script"] in ext:
            return _rel(ext[n["script"]], base)
        if n["instance"] and n["instance"] in ext:
            sub = _rel(ext[n["instance"]], base)
            if sub and sub in ctx.texts:
                return script_of(sub, ".", depth + 1)
        return None

    emits = {}  # (script, signal) -> [unit symbol]
    for f in found:
        if f["kind"] == "fact" and f.get("name") == "emits":
            sym = f["unit"] if "unit" in f else ctx.unit_at(f["file"], f.get("line") or 0)
            emits.setdefault((f["file"], f["value"]), []).append(sym)
    for rel in sorted(files):
        if not rel.endswith((".tscn", ".escn")):
            continue
        _, nodes, root, conns = scene(rel)
        units = ctx.units(rel)
        for c in conns:
            sig, frm, to, method = c.get("signal"), c.get("from"), c.get("to"), c.get("method")
            if not (sig and frm and to and method):
                continue
            script = script_of(rel, to)
            if not script or method not in ctx.units(script):
                continue
            handler = ctx.unit_id(script, method)
            node = root if frm == "." else frm
            src = node if node in units else ""
            ctx.add(rel, "call", handler, unit=src, to=handler)
            ctx.add(rel, "fact", "%s → %s" % (sig, handler), unit=src, name="signal")
            ctx.add(script, "fact", "%s ← %s" % (sig, ctx.unit_id(rel, node)), unit=method, name="signal")
            emitter = script_of(rel, frm)
            for sym in emits.get((emitter, sig), []):
                if ctx.unit_id(emitter, sym) != handler:
                    ctx.add(emitter, "call", handler, unit=sym, to=handler)
    return found
