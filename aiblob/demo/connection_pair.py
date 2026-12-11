"""Build the two-step review example. Run from aiblob with PYTHONPATH=. .venv/bin/python demo/connection_pair.py."""
import json
from pathlib import Path


PREFIX = '''import sqlite3
from flask import g


def get_db():
'''
SUFFIX = '''    return g.db


def close_db(error=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_app(app):
    app.teardown_appcontext(close_db)
'''
VARIANTS = (
    PREFIX + '    if "db" not in g:\n        g.db = sqlite3.connect(":memory:")\n' + SUFFIX,
    PREFIX + '    g.db = sqlite3.connect(":memory:")\n' + SUFFIX,
)


def build(directory):
    from diffs import Static
    from replay import Step, _diff_counts
    from timeline import SCHEMA, analyzed_steps, compact

    writer = Static(str(directory / 'connection-pair.diffs'))
    snapshots = []
    for i, source in enumerate(VARIANTS):
        files = {'db.py': source}
        added, removed = _diff_counts(VARIANTS[i-1] if i else '', source)
        step = Step(i, f'2026-01-01T00:00:0{i}Z', 'Write' if not i else 'Edit',
                    'db.py', '', i, added, removed, content=files)
        snapshots.append((step, files))
    result = compact(analyzed_steps(snapshots, timings=False, diffs=writer))
    writer.close()
    data = dict(root='connection-pair', session='Synthetic comparison', schema=SCHEMA, steps=result)
    (directory / 'connection-pair.json').write_text(json.dumps(data, indent=1) + '\n')


if __name__ == '__main__':
    build(Path(__file__).resolve().parents[1] / 'web')
