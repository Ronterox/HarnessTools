"""The Python half of reader extension flask (Flask, and Quart, which shares its API), on the files that import
it, on top of extension python (its project, ctx.shared["python"]: the same units, walker and name resolution):

- routes: `@app.route("/x", methods=[...])`, `@bp.get("/x")` (the verb shortcuts), routes defined inside a
  function (`create_app`'s `@app.route`), their url prefix (the Blueprint's `url_prefix=`, or the one
  `register_blueprint(bp, url_prefix=...)` gives in another file) and endpoint (`bp_name.function`, or
  `endpoint=`), so `url_for("auth.login")` (`.login` in the same blueprint) links to the handler;
- error handlers (`@app.errorhandler(404)`, `register_error_handler(code, fn)`, a loop over a tuple of codes)
  with their codes, request hooks (`@bp.before_app_request`, `app.teardown_appcontext(close_db)`, ...), Flask
  CLI commands (`@app.cli.command("init-db")`), app factories (`create_app`, `make_app`);
- status codes a unit answers with (`return x, 404`, `redirect` 302, `make_response(x, 201)`, werkzeug's
  `NotFound`) and aborts with (raising them; `abort(404)` is python.scm's), `session:`/`g:`/`config:` data,
  `url_for("static", filename=...)` files.

What extension python read inside a decorator this one owns (a route's arguments) is dropped, as aic's ast
reader never read it as code.
"""
FACTORIES = {"create_app", "make_app"}
ROUTE_VERBS = {"route", "get", "post", "put", "delete", "patch"}
HOOKS = {"before_request", "after_request", "teardown_request", "before_app_request", "after_app_request",
         "teardown_app_request", "teardown_appcontext", "before_first_request", "context_processor",
         "app_context_processor", "url_value_preprocessor", "url_defaults"}
HANDLERS = {"errorhandler", "app_errorhandler"}
HTTP_ERRORS = {"BadRequest": 400, "Unauthorized": 401, "Forbidden": 403, "NotFound": 404, "MethodNotAllowed": 405,
               "NotAcceptable": 406, "Conflict": 409, "Gone": 410, "RequestEntityTooLarge": 413,
               "UnsupportedMediaType": 415, "UnprocessableEntity": 422, "TooManyRequests": 429,
               "InternalServerError": 500, "ServiceUnavailable": 503, "HTTPException": None}
CTX = {"session", "g", "current_app", "request"}
CTX_FROM = {"flask", "quart"}


def facts(files, found, ctx):
    py = ctx.shared["python"]
    P, F, raws = py.project, py.files, py.raws
    mine = {rel for rel in files if F.get(rel, {}).get("kind") == "py"}

    def decorator(d):
        call = d if d.type == "call" else None
        full = py.dotted(py.field(call, "function") if call is not None else d) or ""
        first = (py.call_parts(call)[1] or [None])[0] if call is not None else None
        return call, full.rsplit(".", 1)[-1], full.rsplit(".", 1)[0] if "." in full else None, first

    def route(d):
        """A route decorator (@bp.route("/x", methods=...), @app.get("/x")) -> {obj, path, methods[, endpoint]}."""
        call, last, obj, first = decorator(d)
        rule = py.str_value(first) if first is not None else py.str_value(py.kw(call, "rule"))
        if not (last in ROUTE_VERBS and obj and rule is not None and (last == "route" or rule.startswith("/"))):
            return None
        meths = py.strs(py.kw(call, "methods")) if py.kw(call, "methods") is not None else None
        r = {"obj": obj, "path": rule, "methods": [m.upper() for m in meths] if meths else
             (["GET"] if last == "route" else [last.upper()])}
        if py.str_value(py.kw(call, "endpoint")):
            r["endpoint"] = py.str_value(py.kw(call, "endpoint"))
        return r

    class Walker(py.Walker):
        """extension python's walk, keeping what Flask means instead."""

        def __init__(self, locs, test, pkg, names):
            super().__init__(locs, test, pkg)
            self.ctxm, self.owned = names, []
            self.routes, self.codes, self.aborts, self.fdata, self.endpoints, self.static = [], set(), set(), set(), \
                [], []
            self.registers, self.prefixes = [], []

        def skip_decorator(self, d, top):
            return route(d) is not None

        def on_nested_decorator(self, d, fn):
            r = route(d)
            if r:  # a route defined inside a function (create_app's @app.route)
                self.routes.append(dict(r, name=py.name_of(fn)))
                self.owned.append((d.start_byte, d.end_byte))

        def ctx_name(self, name):
            return name in self.ctxm

        def on_ctx_attribute(self, chain, n):
            what = self.ctxm[chain.split(".")[0]]
            if what in ("g", "session") and "." in chain:
                self.fdata.add("%s:%s" % (what, chain.split(".")[1]))

        def on_ctx_call(self, fn, n):
            parts = fn.split(".")
            what = self.ctxm[parts[0]]
            args = py.call_parts(n)[1]
            key = py.str_value(args[0]) if args else None
            if what in ("session", "g") and len(parts) == 2:
                if parts[1] in ("get", "pop", "setdefault") and key is not None:
                    self.fdata.add("%s:%s" % (what, key))
                elif parts[1] in ("clear", "update", "popitem"):
                    self.fdata.add(what)
            elif len(parts) >= 3 and parts[-2] == "config":
                self.config(parts[-1], n)

        def config(self, meth, n):
            _, args, kws = py.call_parts(n)
            key = py.str_value(args[0]) if args else None
            if meth in ("get", "setdefault", "pop") and key is not None:
                self.fdata.add("config:" + key)
            elif meth in ("from_mapping", "update"):
                self.fdata.update("config:" + k for k, _ in kws if k)

        def on_key(self, chain, key, n):
            head = chain.split(".")[0]
            if self.ctxm.get(head) in ("session", "g") and "." not in chain:
                self.fdata.add("%s:%s" % (self.ctxm[head], key))
            elif chain in ("os.environ", "environ"):
                pass  # (extension python's)
            elif chain.endswith("config") and (chain == "config" or chain.endswith(".config")):
                self.fdata.add("config:" + key)

        def on_in(self, c, key, n):
            if self.ctxm.get(c) in ("session", "g"):
                self.fdata.add("%s:%s" % (self.ctxm[c], key))

        def on_raise(self, n):
            x = (py.kids(n) or [None])[0]
            x = py.field(py.un(x), "function") if py.un(x) is not None and py.un(x).type == "call" else x
            name = py.dotted(x) if x is not None else None
            c = HTTP_ERRORS.get(name.rsplit(".", 1)[-1]) if name else None
            if c:
                self.codes.add(c)
                self.aborts.add(c)

        def on_return(self, n):
            v = py.elts((py.kids(n) or [None])[0])
            if v is not None:
                self.codes.update(c for c in (py.code(e) for e in v[1:]) if c)

        def special(self, fn, last, n, args, kws):
            first = args[0] if args else None
            parts = fn.split(".")
            if last == "abort":
                pass  # (python.scm: @error.abort)
            elif last == "redirect":
                k = py.kw(n, "code")
                c = py.code(k) if k is not None else (py.code(args[1]) if len(args) > 1 else None)
                self.codes.add(c or 302)
            elif last in ("make_response", "Response") and len(args) > 1 and py.code(args[1]):
                self.codes.add(py.code(args[1]))
            elif last in HTTP_ERRORS and HTTP_ERRORS[last]:
                self.codes.add(HTTP_ERRORS[last])
            elif last == "url_for" and py.str_value(first):
                if py.str_value(first) == "static" and py.str_value(py.kw(n, "filename")):
                    self.static.append(py.str_value(py.kw(n, "filename")))
                elif py.str_value(first) != "static":
                    self.endpoints.append(py.str_value(first))
            elif fn in py.ENV_CALLS or fn in py.OPEN_CALLS:
                pass  # (extension python's)
            elif len(parts) >= 3 and parts[-2] == "config":
                self.config(last, n)
            elif last == "register_error_handler" and len(args) == 2:
                self.register(args[0], args[1])
            elif last in HOOKS and len(parts) > 1 and len(args) == 1 and py.dotted(args[0]):
                self.registers.append(["hook", last, None, py.dotted(args[0]), None])
            elif last == "register_blueprint" and first is not None and py.dotted(first):
                p = py.str_value(py.kw(n, "url_prefix"))
                if p is not None:
                    self.prefixes.append([py.dotted(first), p])

        def register(self, c_node, target):
            t = py.dotted(target)
            if not t:
                return
            c, it = None, None
            if py.code(c_node):
                c = [py.code(c_node)]
            elif py.dotted(c_node):
                name = py.dotted(c_node)
                if HTTP_ERRORS.get(name.rsplit(".", 1)[-1]):
                    c = [HTTP_ERRORS[name.rsplit(".", 1)[-1]]]
                else:
                    it = self.loops.get(name) or name  # for code in HANDLED_CODES: ...(code, fn)
            self.registers.append(["error-handler", "register_error_handler", c, t, it])

    # -- read: each unit of the files that import flask
    blueprints, got = {}, {}
    for rel in sorted(mine):
        m = ctx.memo(rel)  # (what this file alone says: kept while it is the same)
        if "flask" in m:
            blueprints[rel] = m["flask"]["bps"]
            for uid, g in m["flask"]["got"].items():
                got[uid] = dict(g, codes=set(g["codes"]), aborts=set(g["aborts"]), data=set(g["data"]))
            continue
        f = F[rel]
        todo = f["todo"] if "todo" in f else py.todo_of(ctx.tree(rel))[1]
        names = {}
        for k, v in f["imports"].items():
            if v.split(".")[0] in CTX_FROM and v.rsplit(".", 1)[-1] in CTX:
                names[k] = v.rsplit(".", 1)[-1]
        if {b for b, _ in f["stars"]} & CTX_FROM:
            names.update({c: c for c in CTX if c not in f["defs"]})
        names = {k: v for k, v in names.items() if v != "request"}  # (everyone reads the request)
        bps = blueprints.setdefault(rel, {})
        for sym, kind, node, cls in todo:
            if kind == "name":
                v = py.un(py.assign_parts(node)[1])
                if v is not None and v.type == "call":
                    last = (py.dotted(py.field(v, "function")) or "").rsplit(".", 1)[-1]
                    args = py.call_parts(v)[1]
                    if last == "Blueprint":
                        bp = {"name": py.str_value(args[0]) if args else None}
                        if py.str_value(py.kw(v, "url_prefix")) is not None:
                            bp["prefix"] = py.str_value(py.kw(v, "url_prefix"))
                        bps[sym] = bp
                    elif last in ("Flask", "Quart"):
                        bps[sym] = {"name": None, "app": True}
            uid = "%s:%s" % (rel, sym)
            w = Walker(py.bound(py.unit_nodes(kind, node), kind != "def"), py.is_test(rel), f["pkg"], names)
            entry = {}

            def consume(x, d, sym, w=w, entry=entry):
                """A decorator of the unit's def this reader reads (not code): routes, handlers, hooks, CLI."""
                r = route(x)
                call, last, obj, first = decorator(x)
                if r:
                    entry.setdefault("routes", []).append(r)
                elif last in HANDLERS:
                    c = py.code(first) if first is not None else None
                    if c is None and first is not None and py.dotted(first):
                        c = HTTP_ERRORS.get(py.dotted(first).rsplit(".", 1)[-1])
                    entry.setdefault("handles", []).append(c)
                elif last in HOOKS and obj:
                    entry.setdefault("hook", last)
                elif last in ("command", "group") and (obj or "").endswith(".cli"):
                    n = py.str_value(first) if first is not None else py.str_value(py.kw(call, "name"))
                    entry.setdefault("command", n or sym.rsplit(".", 1)[-1].replace("_", "-"))
                else:
                    return False
                w.owned.append((x.start_byte, x.end_byte))
                return True
            py.read_unit(w, sym, kind, node, cls, skip_top=consume)
            g = got.setdefault(uid, {"rel": rel, "sym": sym, "entry": {}, "routes": [], "codes": set(),
                                     "aborts": set(), "data": set(), "endpoints": [], "static": [], "registers": [],
                                     "prefixes": [], "owned": []})
            if entry and not g["entry"]:  # (same-named definitions: one unit; the first one's decorators count)
                g["entry"] = entry
            for k, v in (("routes", w.routes), ("endpoints", w.endpoints), ("static", w.static),
                         ("registers", w.registers), ("prefixes", w.prefixes), ("owned", w.owned)):
                g[k] += [x for x in v if x not in g[k]]
            g["codes"] |= w.codes
            g["aborts"] |= w.aborts
            g["data"] |= w.fdata
        m["flask"] = {"bps": bps, "got": {uid: dict(g, codes=sorted(g["codes"]), aborts=sorted(g["aborts"]),
                                                    data=sorted(g["data"]))
                                          for uid, g in got.items() if g["rel"] == rel}}

    def blueprint(rel, raw, text):
        """(file, name) of the blueprint / app object a route decorator or register_blueprint names."""
        parts = text.split(".")
        if len(parts) == 1 and parts[0] in blueprints.get(rel, {}):
            return rel, parts[0]
        for x in P.lookup(rel, raw, text):
            r, _, name = x.partition(":")
            if name in blueprints.get(r, {}):
                return r, name
        return None

    # blueprint url prefixes set where they are registered (register_blueprint(bp, url_prefix=...))
    prefixes = {}
    for uid, (rel, raw) in raws.items():
        for target, p in (got.get(uid) or {}).get("prefixes", []):
            b = blueprint(rel, raw, target)
            if b:
                prefixes[b] = p

    def routes_of(rel, raw, rs_raw, sym):
        rs, eps = [], []
        for r in rs_raw:
            b = blueprint(rel, raw, r["obj"])
            bp = blueprints[b[0]][b[1]] if b else {}
            pre = prefixes.get(b, bp.get("prefix") or "")
            url = (pre.rstrip("/") + r["path"]) if pre else r["path"]
            rs.append([r["methods"], url or "/"])
            name = r.get("name", sym)
            eps.append(r.get("endpoint") or ("%s.%s" % (bp["name"], name) if bp.get("name") else name))
        return rs, eps, " | ".join("%s %s" % (",".join(m), u) for m, u in rs)

    # -- entries: the python extension's, with Flask's in their place (aic's ast reader's order)
    E, how = dict(py.chain), dict(py.how)
    for uid, (rel, raw) in raws.items():
        g = got.get(uid)
        if g is None:
            continue
        e, sym = g["entry"], g["sym"]
        test = py.units.get(uid, {}).get("test")
        if e.get("routes"):
            rs, eps, lab = routes_of(rel, raw, e["routes"], sym)
            E[uid] = {"kind": "route", "label": lab, "routes": rs, "endpoint": eps[0], "endpoints": eps}
        elif "handles" in e:
            E[uid] = handler(sorted({c for c in e["handles"] if c}) if None not in e["handles"] else [])
        elif e.get("hook"):
            E[uid] = {"kind": "hook", "label": "hook " + e["hook"]}
        elif e.get("command") and how.get(uid) != "command":
            E[uid] = {"kind": "command", "label": "command " + e["command"]}
        elif not test and sym in FACTORIES and (uid not in E or how.get(uid) == "subcommands"):
            E[uid] = {"kind": "factory", "label": "app factory"}
        if g["routes"]:  # routes defined inside it (create_app's @app.route)
            rs, eps, lab = routes_of(rel, raw, g["routes"], sym)
            x = E.setdefault(uid, {"kind": "route", "label": "", "endpoint": eps[0]})
            x = E[uid] = dict(x)
            x["label"] = "; ".join(y for y in (x["label"], lab) if y)
            x["routes"] = x.get("routes", []) + rs
            x["endpoints"] = x.get("endpoints", []) + eps
    for uid, (rel, raw) in raws.items():  # app.register_error_handler(code, fn), app.teardown_appcontext(fn)
        for kind, hook, codes, target, it in (got.get(uid) or {}).get("registers", []):
            for t in P.lookup(rel, raw, target):
                if codes is None and it:
                    codes = next((P.mods[x.partition(":")[0]]["consts"].get(x.partition(":")[2])
                                  for x in P.lookup(rel, raw, it) if P.kind(x) == "name"), None)
                if kind == "hook":
                    E.setdefault(t, {"kind": "hook", "label": "hook " + hook})
                else:
                    old = E.get(t, {}).get("codes", []) if E.get(t, {}).get("kind") == "error-handler" else []
                    E[t] = handler(sorted(set(old) | set(codes or [])))
        py.apply_cmds(P, E, how, rel, raw)

    # -- facts: drop what python read inside the decorators read here; add Flask's
    owned = {}
    for g in got.values():
        owned.setdefault(g["rel"], []).extend(g["owned"])
    keep = []
    for f in found:
        rs = owned.get(f.get("file"))
        if rs and f.get("by") == "python" and f.get("src"):
            left = [o for o in f["src"] if not any(a <= o < b for a, b in rs)]
            if not left:
                continue
            f["src"] = left
        keep.append(f)
    for uid in sorted(set(E) | set(py.entries)):
        if E.get(uid) != py.entries.get(uid) and E.get(uid):
            rel, _, sym = uid.partition(":")
            ctx.add(rel, "entry", E[uid]["label"], unit=sym, entry=E[uid], override=True)
    for uid, g in got.items():
        rel, sym, raw = g["rel"], g["sym"], raws[uid][1]
        for c in sorted(g["codes"] - g["aborts"]):
            ctx.add(rel, "code", c, unit=sym)
        for c in sorted(g["aborts"]):
            ctx.add(rel, "abort", c, unit=sym)
        for d in sorted(g["data"]):
            ctx.add(rel, "data", d, unit=sym)
        for ep in g["endpoints"]:
            if ep.startswith("."):  # url_for(".view"): the same blueprint
                bps = [b["name"] for b in blueprints.get(rel, {}).values() if b.get("name")]
                ep = (bps[0] + ep) if bps else ep[1:]
            ctx.add(rel, "link", ep, unit=sym, link="url_for")
        for lit in g["static"]:
            ctx.add(rel, "link", "static/" + lit.lstrip("/"), unit=sym, link="file")
        for _, _, _, target, _ in g["registers"]:
            for t in P.lookup(rel, raw, target):
                ctx.add(rel, "ref", t, unit=sym, to=t)
    return keep


def handler(codes):
    return {"kind": "error-handler", "codes": codes,
            "label": "error handler " + ",".join(str(c) for c in codes) if codes else "error handler"}
