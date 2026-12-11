from types import ModuleType
import json
import sys

import pytest

from analyze import parse_module
from demo.connection_pair import VARIANTS, build
from timeline import expand


def writes(source):
    funcs = parse_module('db.py', source)['funcs']
    return [r for f in funcs for r in getattr(f, 'resources', ()) if r['role'] == 'write']


def test_compacted_pair_explains_repeat_calls(tmp_path, monkeypatch):
    build(tmp_path)
    snapshots = expand(json.loads((tmp_path / 'connection-pair.json').read_text()))
    flask = ModuleType('flask')

    class Context(dict):
        __getattr__ = dict.__getitem__
        __setattr__ = dict.__setitem__

    monkeypatch.setitem(sys.modules, 'flask', flask)
    for i, (source, step) in enumerate(zip(VARIANTS, snapshots)):
        flask.g = Context()
        ns = {}
        exec(source, ns)
        first, second = ns['get_db'](), ns['get_db']()
        try:
            row, = [r for b in step['blobs'] for f in b['funcs'] for r in f.get('resources', [])
                    if r['role'] == 'write']
            assert row['mode'] == ('when absent', 'direct assignment')[i]
            assert row['secondCall'] == ('reuse' if first is second else 'open again')
            assert row['value']['type'] == 'sqlite3.Connection'
            assert row['line'] == (7, 6)[i]
            clear, = [r for b in step['blobs'] for f in b['funcs'] for r in f.get('resources', [])
                      if r['role'] == 'clear']
            assert source.splitlines()[clear['closeLine']-1].strip() == 'conn.close()'
            assert [r['registrations'][0]['source'] for b in step['blobs'] for f in b['funcs']
                    for r in f.get('resources', []) if r['role'] == 'clear'] == ['app.teardown_appcontext(close_db)']
        finally:
            first.close()
            second.close()


@pytest.mark.parametrize('condition', ['"other" not in g', 'enabled', '"db" in g'])
def test_other_guard_stays_unknown(condition):
    row, = writes(VARIANTS[0].replace('"db" not in g',condition))
    assert row['mode'] == 'unknown'
    assert 'secondCall' not in row


def test_local_g_and_nondefault_connection():
    assert not writes(VARIANTS[1].replace('get_db():','get_db(g):'))
    row, = writes(VARIANTS[1].replace('":memory:"','":memory:", factory=custom'))
    assert 'value' not in row and 'secondCall' not in row


def test_decorated_writer_keeps_its_source_position():
    row, = writes(VARIANTS[0].replace('def get_db():','@app.route("/")\ndef get_db():'))
    assert row['line'] == 8

@pytest.mark.parametrize('replacement', ['other.close()', 'conn.commit()'])
def test_removing_a_field_does_not_prove_the_removed_object_was_closed(replacement):
    source = VARIANTS[0].replace('conn.close()', replacement)
    funcs = parse_module('db.py', source)['funcs']
    clear, = [r for f in funcs for r in getattr(f, 'resources', ()) if r['role'] == 'clear']
    assert 'closeLine' not in clear
