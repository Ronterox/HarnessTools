"""The frozen trial's logic must remain reproducible from the same text the control sees."""
import hashlib
import json
from pathlib import Path

from demo.edit_trial import extract


def test_source_and_logic_share_one_version_and_line_coordinates():
    path = Path(__file__).resolve().parents[1] / 'web' / 'edit-trial-data.json'
    files = json.loads(path.read_text())['files']
    for f in files:
        raw = f['source'].encode()
        assert hashlib.sha256(raw).hexdigest() == f['sha256']
        assert extract(f['path'], raw) == f
        for fn in f['functions']:
            for fact in fn['flow']:
                assert all(fn['start'] <= p['line'] <= fn['end'] for p in fact['parts'])

    menu = next(fn for f in files for fn in f['functions'] if fn['name'] == 'menuView')
    buttons = {a['text']: b['text'] for fact in menu['flow'] if fact['kind'] == 'button'
               for a,b in [fact['parts']]}
    assert buttons['🎲 Roll for gold'] == '() => game.roll()'
    assert 'localStorage.clear()' in buttons['Clear State']
