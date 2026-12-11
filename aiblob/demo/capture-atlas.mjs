// Capture the small set of receipts used in the hand-authored concept demo.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { pathToFileURL, fileURLToPath } from 'node:url';

const fixture = fileURLToPath(new URL('../../test-webapp/', import.meta.url));
const git = (...args) => execFileSync('git', ['-C', fixture, ...args], { encoding: 'utf8' });
const rev = git('rev-parse', '92b79ca').trim();
const files = ['public/index.html', 'server.js', 'test.js'];
const sources = Object.fromEntries(files.map((file) => [file, git('show', `${rev}:${file}`)]));
const temp = mkdtempSync(path.join(tmpdir(), 'aiblob-atlas-'));
const dataFile = path.join(temp, 'data/todos.json');
let server, base, createServer;
async function start() {
  server = createServer({ dataFile });
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve));
  base = `http://127.0.0.1:${server.address().port}`;
}
async function stop() {
  if (server?.listening) await new Promise((resolve) => server.close(resolve));
}
async function request(method, route, expected, body) {
  const res = await fetch(base + route, { method, ...(body && { body: JSON.stringify(body) }) });
  const raw = await res.text();
  assert.equal(res.status, expected, `${method} ${route}`);
  return { method, route, status: res.status, body: raw ? JSON.parse(raw) : null };
}
const disk = () => JSON.parse(readFileSync(dataFile, 'utf8'));
const add = (title) => request('POST', '/api/todos', 201, { title });
const list = () => request('GET', '/api/todos', 200);
const clear = () => request('DELETE', '/api/todos?done=true', 204);
const undo = (code) => request('POST', '/api/undo-clear', code);
const runs = {};
try {
  mkdirSync(path.join(temp, 'public'));
  for (const file of files) writeFileSync(path.join(temp, file), sources[file]);
  ({ createServer } = await import(pathToFileURL(path.join(temp, 'server.js'))));
  await start();
  const created = await add('  Pack camera  ');
  runs.create = {
    input: { title: '  Pack camera  ' },
    response: created,
    list: await list(),
    file: disk(),
  };
  assert.equal(created.body.title, 'Pack camera');
  runs.blank = {
    input: { title: '   ' },
    response: await request('POST', '/api/todos', 400, { title: '   ' }),
    list: await list(),
    file: disk(),
  };
  runs.toggle = { response: await request('PATCH', '/api/todos/1', 200), file: disk() };
  await add('Charge batteries');
  runs.clear = { before: await list(), response: await clear(), file: disk() };
  const added = await add('Bring tripod');
  runs.undo = { secondClient: added, response: await undo(204), list: await list(), file: disk() };
  assert.deepEqual(
    runs.undo.list.body.map((t) => t.id),
    [1, 2, 3],
  );
  runs.empty = { response: await undo(409), list: await list(), file: disk() };
  await clear();
  await stop();
  await start();
  runs.restart = { response: await undo(409), file: disk(), list: await list() };
  assert.deepEqual(
    runs.restart.list.body.map((t) => t.id),
    [2, 3],
  );
  mkdirSync(dataFile + '.tmp'); // Reproducible write failure in the disposable directory.
  const failed = await request('POST', '/api/todos', 500, { title: 'Check light' });
  failed.body.error = failed.body.error.replaceAll(temp, '<temp>');
  runs.failed = { response: failed, list: await list(), file: disk() };
  assert.equal(runs.failed.list.body.at(-1).title, 'Check light');
  assert.equal(runs.failed.file.todos.length, 2);
  await stop();
  const checks = execFileSync(process.execPath, ['--test', '--test-reporter=tap', 'test.js'], {
    cwd: temp,
    encoding: 'utf8',
  });
  const passed = Number(checks.match(/^# pass (\d+)$/m)[1]);
  const changes = ['92b79ca', 'fc9c650'].map((id) => ({
    id: git('rev-parse', id).trim(),
    parent: git('rev-parse', `${id}^`).trim(),
    subject: git('show', '-s', '--format=%s', id).trim(),
    diff: git('show', '--format=', id, '--', ...files),
    stats: git('show', '--format=', '--numstat', id)
      .trim()
      .split('\n')
      .map((line) => line.split('\t')),
  }));
  const out = { revision: rev, sources, runs, changes, passed };
  writeFileSync(
    new URL('../web/atlas/fixture.js', import.meta.url),
    'const fixture = ' + JSON.stringify(out, null, 2) + ';\n',
  );
  console.log(
    `Captured ${Object.keys(runs).length} scenarios at ${rev.slice(0, 7)}. ${passed} fixture tests passed.`,
  );
} finally {
  await stop();
  rmSync(temp, { recursive: true, force: true });
}
