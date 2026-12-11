"""Run the Field Guide's instrumented Chrome smoke pilot on disposable files."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

import fieldguide_live as guide


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Write the measured JSON report')
    args = parser.parse_args()
    session = 'todos-pilot-' + str(os.getpid())
    server = subprocess.Popen([sys.executable, '-u', guide.__file__, '--intent',
                               'I extracted the URL base and preserved the responses. (Fictional agent account.)'],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

    def browser(*parts):
        return subprocess.check_output(['agent-browser', '--session', session, *parts], text=True).strip()

    try:
        url = server.stdout.readline().strip().removeprefix('Open ')
        app = Path(server.stdout.readline().strip().removeprefix('Edit '))
        assert app.parent == Path(tempfile.gettempdir()) and app.name.startswith('aiblob-todos-')
        endpoint = url.split('?')[0] + '_edits.json'
        def view():
            with urlopen(endpoint) as response:
                return json.load(response)
        browser('--executable-path', shutil.which('google-chrome') or 'chromium', 'open', url)

        def painted():
            snap = view()
            browser('wait', '--fn', "document.querySelector('#editor-output')?.dataset.visibleVersion === " +
                    json.dumps(snap['version']))
            return snap, int(browser('eval', "Number(document.querySelector('#editor-output').dataset.visibleAt)"))

        def replay():
            browser('scrollintoview', '[data-replay]')
            browser('click', '[data-replay]')
            browser('wait', '--text', 'Replay these checks again')
            snap = view()
            assert snap['receipt']['version'] == snap['version']
            return snap['receipt']

        origin = guide.baseline()
        init, _ = painted()
        assert not init['changes'] and init['beforeCount'] == len(origin)
        results = []
        def perform(label, save):
            save()
            closed = time.time_ns() // 1_000_000
            snap, visible = painted()
            assert 'Pending' in browser('get', 'text', '#live-results')
            receipt = replay()
            result = dict(case=label, version=snap['version'], savedAtMs=closed, visibleAtMs=visible,
                          saveToVisibleMs=visible-closed, verificationMs=receipt['verificationMs'],
                          paths=[(c['file'], c['kind']) for c in snap['changes']])
            assert result['saveToVisibleMs'] >= 0, result
            results.append(result)
            return snap, receipt, result

        def reset():
            (app/'server.js').write_bytes(origin['server.js'].raw)
            painted()

        for case in guide.cases():
            snap, r, sample = perform(case['id'], lambda: guide.apply_case(app, case))
            family, expected = case['family'], case['expected']
            assert len(snap['changes']) == 1 and r['cases'] == [
                dict(id=case['id'], family=family, matchesExpected=True)]
            values = dict(before=r['before'][family], after=r['after'][family])
            assert values == expected and r['rules'][family]['reverted'] == expected['before']
            # Cross-check the shared probe on the same inputs and actual saved implementation.
            with tempfile.TemporaryDirectory() as d:
                file = Path(d)/'seed.json'
                file.write_text(json.dumps(case['probe']['seed']))
                output = subprocess.check_output(['node', guide.HERE/'probe-edit.mjs', app/case['file'], file,
                                                  case['probe']['method'], case['probe']['path']])
                assert json.loads(output) == expected['after']
            sample.update(output=values, rule=r['rules'][family]['new'], matchesSharedProbe=True)
            reset()

        _, r, sample = perform('undo-restart', lambda: guide.load_example(app))
        assert [r[k]['undo']['undo']['status'] for k in ('before','after')] == [409,204]
        assert r['rules']['undo']['reverted']['undo']['status'] == 409
        sample['status'] = [409,204,409]
        reset()

        def extra_files():
            (app/'.gitignore').unlink()
            (app/'outside').mkdir()
            (app/'outside/empty.txt').touch()
            (app/'outside/blob.bin').write_bytes(b'\x00\xff\x02')
        snap, r, sample = perform('inventory-only', extra_files)
        assert [(c['file'],c['kind'],c['untracked'],c['outside']) for c in snap['changes']] == [
            ('.gitignore','deleted',False,True), ('outside/blob.bin','added',True,True),
            ('outside/empty.txt','added',True,True)]
        assert (snap['beforeCount'],snap['afterCount']) == (4,5)
        assert all(r['before'][k] == r['after'][k] for k in r['before'])
        assert '3 changed files' in browser('get','text','#editor-output')
        # A broken module must invalidate the checked snapshot and surface unknown behavior.
        (app/'server.js').write_text('invalid source (')
        painted()
        assert 'Pending' in browser('get', 'text','#live-results')
        r = replay()
        assert all('error' in x for x in r['after'].values())
        assert 'Replay incomplete' in browser('get','text','#live-results')

        report = dict(revision=guide.REV, measuredUtc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
                      timer='same-host save close to second foreground animation frame; replay wall time logged separately',
                      browser=browser('--version'), node=subprocess.check_output(['node','--version'],text=True).strip(),
                      results=results, brokenSource='unknown', humanParticipants=0)
        raw = json.dumps(report, indent=2) + '\n'
        if args.output:
            args.output.write_text(raw)
        print(raw)
    finally:
        subprocess.run(['agent-browser','--session',session,'close'], capture_output=True)
        server.terminate()
        server.wait(timeout=5)
        if 'app' in locals() and app.parent == Path(tempfile.gettempdir()) and app.name.startswith('aiblob-todos-'):
            shutil.rmtree(app)


if __name__ == '__main__':
    main()
