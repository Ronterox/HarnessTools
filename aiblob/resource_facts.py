"""Source-backed operations on Flask context fields, for the review view.

The analyzer supplies scope-checked symbols. A guard describes this assignment site,
not the lifetime of every value ever written to a field.
"""
import ast


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _name(node.value)
        if base:
            return base + '.' + node.attr
    return ''


def _field(node):
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f'{node.value.id}.{node.attr}'
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        key = node.slice
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            return f'{node.value.id}.{key.value}'
    return ''


def _missing_key(test, field):
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.NotIn):
        key, obj = test.left, test.comparators[0]
        return (isinstance(key, ast.Constant) and isinstance(obj, ast.Name)
                and isinstance(key.value, str) and field == f'{obj.id}.{key.value}')
    return False


def _def_start(node):
    return min([node.lineno] + [d.lineno for d in node.decorator_list])


def _default_connection(call):
    return (isinstance(call, ast.Call) and _name(call.func) == 'sqlite3.connect'
            and len(call.args) < 6 and not any(isinstance(arg, ast.Starred) for arg in call.args)
            and all(kw.arg not in (None, 'factory') for kw in call.keywords))


def _sqlite_factories(tree, funcs, imports, lines):
    """Recognize a direct return (or a single local binding) of sqlite3.connect."""
    factories = {}
    definitions = {f.start: f for f in funcs}
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or _def_start(fn) not in definitions or fn.decorator_list:
            continue
        f = definitions[_def_start(fn)]
        # Limit this inference to sequential functions with one return.
        if not isinstance(fn.body[-1], ast.Return) or any(
                not isinstance(stmt, (ast.Expr, ast.Assign, ast.Return)) for stmt in fn.body):
            continue
        returns = [stmt for stmt in fn.body if isinstance(stmt, ast.Return)]
        if len(returns) != 1:
            continue
        value = returns[0].value
        if isinstance(value, ast.Name):
            bindings = [stmt.value for stmt in fn.body if isinstance(stmt, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id == value.id for t in stmt.targets)]
            stores = [n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == value.id
                      and isinstance(n.ctx, (ast.Store, ast.Del))]
            value = bindings[0] if len(bindings) == len(stores) == 1 else None
        if (_default_connection(value)
                and imports.get('sqlite3') == 'sqlite3' and 'sqlite3' not in f.own and 'sqlite3' not in f.imports):
            factories[fn.name] = dict(type='sqlite3.Connection', qual=f.qual,
                                      line=value.lineno, source=lines[value.lineno - 1].strip())
    return factories


def _teardowns(tree, funcs, lines):
    """Record literal callback registrations in same-module, top-level functions."""
    found = {}
    definitions = {f.start: f for f in funcs if not f.cls}
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or _def_start(fn) not in definitions:
            continue
        f = definitions[_def_start(fn)]
        for stmt in fn.body:
            if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
                continue
            call = stmt.value
            if (isinstance(call.func, ast.Attribute) and call.func.attr == 'teardown_appcontext'
                    and len(call.args) == 1 and isinstance(call.args[0], ast.Name)
                    and call.args[0].id not in f.own):
                found.setdefault(call.args[0].id, []).append(dict(
                    qual=f.qual, line=stmt.lineno, source=lines[stmt.lineno - 1].strip()))
    return found


def _close_after_pop(body, pop):
    """Recognize the two-statement cleanup of the very object removed from the field."""
    match body:
        case [ast.Assign(targets=[ast.Name(id=local)], value=value),
              ast.If(test=ast.Compare(left=ast.Name(id=tested), ops=[ast.IsNot()],
                                      comparators=[ast.Constant(value=None)]),
                     body=[ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id=receiver),
                                                                      attr='close'), args=[], keywords=[])) as close],
                     orelse=[])] if value is pop and local == tested == receiver:
            return close.lineno
    return None


def annotate(info, text, rebound):
    """Attach evidence only to functions whose resource identity is already resolved."""
    candidates = {f.start: f for f in info['funcs']
                  if any(s.startswith(('ctx:g.', 'ctx:session.')) for s in f.data)}
    if not candidates:
        return
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return
    lines = text.splitlines()
    factories = {} if 'sqlite3' in rebound else _sqlite_factories(tree, info['funcs'], info['imports'], lines)
    for name in list(factories):
        if sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == name
               or isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id == name
               or isinstance(n, ast.alias) and (n.asname or n.name.split('.')[0]) == name
               for n in ast.walk(tree)) != 1:
            del factories[name]
    teardowns = _teardowns(tree, info['funcs'], lines)
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or _def_start(fn) not in candidates:
            continue
        f = candidates[_def_start(fn)]
        imports = {**info['imports'], **f.imports}
        fields = {s[4:] for s in f.data if s.startswith('ctx:')
                  and imports.get(s[4:].split('.')[0]) in ('flask.g', 'flask.session')}
        if not fields:
            continue
        records = []
        body = fn.body[1:] if ast.get_docstring(fn) is not None else fn.body

        def record(node, field, role, **extra):
            records.append(dict(field='ctx:' + field, role=role, line=node.lineno,
                                source=lines[node.lineno - 1].strip(), **extra))

        def visit(node, parents):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda,
                                 ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                return
            field = _field(node)
            if field in fields:
                if isinstance(node.ctx, ast.Store):
                    stmt = parents[-1]
                    if isinstance(stmt, ast.AnnAssign) and stmt.value is None:
                        return
                    mode = 'unknown'
                    extra = {}
                    if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                        if len(parents) == 2 and isinstance(parents[0], ast.If) and stmt in parents[0].body:
                            test = parents[0].test
                            if _missing_key(test, field):
                                mode = 'when absent'
                                extra.update(guard=ast.get_source_segment(text, test), guardLine=test.lineno)
                        elif len(parents) == 1:
                            preceding = fn.body[:fn.body.index(stmt)]
                            if all(isinstance(p, (ast.Expr, ast.Assign, ast.AnnAssign)) for p in preceding):
                                mode = 'direct assignment'
                        if isinstance(stmt.value, ast.Call):
                            factory = _name(stmt.value.func)
                            if factory:
                                extra['factory'] = factory
                            if factory in factories and factory not in f.own and factory not in imports:
                                extra['value'] = factories[factory]
                            elif (_default_connection(stmt.value) and imports.get('sqlite3') == 'sqlite3'
                                  and 'sqlite3' not in f.own | rebound):
                                extra['value'] = dict(type='sqlite3.Connection', qual=f.qual,
                                                      line=stmt.lineno, source=lines[stmt.lineno - 1].strip())
                    if (field.startswith('g.') and not fn.decorator_list and len(body) == 2 and isinstance(body[-1], ast.Return)
                            and _field(body[-1].value) == field and extra.get('value')
                            and isinstance(stmt, ast.Assign) and len(stmt.targets) == 1):
                        if mode == 'direct assignment' and body[0] is stmt:
                            extra['secondCall'] = 'open again'
                        elif (mode == 'when absent' and body[0].body == [stmt] and not body[0].orelse):
                            extra['secondCall'] = 'reuse'
                    record(node, field, 'write', mode=mode, **extra)
                else:
                    record(node, field, 'clear' if isinstance(node.ctx, ast.Del) else 'read')
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args:
                base, method, key = _name(node.func.value), node.func.attr, node.args[0]
                if method in ('pop', 'get') and isinstance(key, ast.Constant) and isinstance(key.value, str):
                    field = f'{base}.{key.value}'
                    if field in fields:
                        close_line = _close_after_pop(body, node) if method == 'pop' else None
                        record(node, field, 'clear' if method == 'pop' else 'read',
                               **({'closeLine': close_line} if close_line else {}))
            for child in ast.iter_child_nodes(node):
                visit(child, parents + [node])

        for statement in fn.body:
            visit(statement, [])
        if not f.cls and f.name in teardowns:
            for row in records:
                if row['role'] == 'clear':
                    row['registrations'] = teardowns[f.name]
        if records:
            f.resources = records
