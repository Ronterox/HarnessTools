"""Rebuild the offline search evidence from the Flask fixture, using only stdlib."""
import ast
import json
import re
import sqlite3
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1] / 'aiblob/demo/app'
trees = {p.stem: ast.parse(p.read_text()) for p in sorted(APP.glob('*.py'))}
ddl = next(ast.literal_eval(n.value) for n in trees['db'].body
           if isinstance(n, ast.Assign) and n.targets[0].id == 'SCHEMA')
with sqlite3.connect(':memory:') as con:
    con.executescript(ddl)
    tables = {name: [col[1] for col in con.execute(f'PRAGMA table_info("{name}")')]
              for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")}
    foreign_keys = {f'{table}.{row[3]}': f'{row[2]}.{row[4]}'
                    for table in tables for row in con.execute(f'PRAGMA foreign_key_list("{table}")')}

symbols = {}
for module, tree in trees.items():
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        names = {fn.name}
        for n in ast.walk(fn):
            if isinstance(n, ast.Name):
                names.add(n.id)
            elif isinstance(n, ast.Attribute):
                names.add(n.attr)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                value = n.value
                if value.isidentifier():
                    names.add(value)
                # The fixture uses single-table SQL. Keep only columns named in this statement.
                for table in re.findall(r'\b(?:FROM|INTO|UPDATE)\s+(\w+)', value, re.I):
                    if table in tables:
                        names.add(table)
                        names.update(f'{table}.{col}' for col in tables[table]
                                     if re.search(rf'\b{col}\b', value, re.I))
        symbols[f'{module}.{fn.name}'] = sorted(names)
data = dict(tables=tables, foreignKeys=foreign_keys, symbols=symbols)
(HERE / 'recall-index.js').write_text('// Generated with build-recall-index.py\nconst recallIndex = ' +
                                      json.dumps(data, sort_keys=True, indent=2) + '\n')
