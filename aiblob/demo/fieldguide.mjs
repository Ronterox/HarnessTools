// Rebuild the offline field guide from the named test-webapp revision.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const repo = path.resolve(here, '../../test-webapp');
const out = path.resolve(here, '../web/fieldguide/snapshot.js');
const rev = '92b79ca3283b6d4d8653ea62f0b822c91dfa309e';
const git = (...args) => execFileSync('git', ['-C', repo, ...args], { encoding: 'utf8' });
const files = ['public/index.html', 'server.js', 'test.js'];
const source = Object.fromEntries(files.map((file) => [file, git('show', rev + ':' + file)]));
const camera = { id: 1, title: 'Pack camera', done: true };
const battery = { id: 2, title: 'Charge batteries', done: false };
const require = createRequire(import.meta.url);

function variantSource(read, write) {
  let js = source['server.js'];
  if (write)
    js = js.replace('JSON.stringify({ nextId, todos }', 'JSON.stringify({ nextId, todos, lastCleared }');
  if (read) {
    js = js
      .replace(/  \/\/ in memory only:[^\n]*\n  let lastCleared = \[\];\n\n/, '')
      .replace('  let raw = null;', '  let lastCleared = [];\n  let raw = null;')
      .replace(
        '    todos = list;',
        `    if (data.lastCleared !== undefined) {
      const batch = data.lastCleared;
      if (!Array.isArray(batch) || !batch.every((t) => Number.isInteger(t?.id) && typeof t.title === 'string' && t.done === true)) {
        throw fail('unexpected undo batch');
      }
      lastCleared = batch;
    }
    todos = list;`,
      );
  }
  return js;
}

async function withServer(factory, file, scenario) {
  const server = factory({ dataFile: file });
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve));
  const base = 'http://127.0.0.1:' + server.address().port + '/api/';
  try {
    return await scenario(async (route, method = 'GET', body) => {
      const response = await fetch(base + route, { method, body: JSON.stringify(body) });
      const raw = await response.text();
      return { status: response.status, body: raw ? JSON.parse(raw) : null };
    });
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
}

async function experiment(dir, read, write) {
  fs.mkdirSync(path.join(dir, 'public'), { recursive: true });
  for (const file of files) fs.writeFileSync(path.join(dir, file), source[file]);
  const js = variantSource(read, write);
  const serverFile = path.join(dir, 'server.js');
  fs.writeFileSync(serverFile, js);
  const { createServer } = require(serverFile);
  const file = path.join(dir, 'todos.json');
  // A fictional record in the legacy array format. The first mutation upgrades it.
  fs.writeFileSync(file, JSON.stringify([camera, battery]));
  const run = (fn) => withServer(createServer, file, fn);
  const before = await run(async (request) => {
    const loaded = await request('todos');
    assert.deepEqual(loaded.body, [camera, battery]);
    const clear = await request('todos?done=true', 'DELETE');
    assert.equal(clear.status, 204);
    const disk = JSON.parse(fs.readFileSync(file));
    assert.deepEqual(disk.todos, [battery]);
    const added = await request('todos', 'POST', { title: 'Print tickets' });
    assert.equal(added.body.id, 3);
    return { loaded, clear, disk, added };
  });
  const after = await run(async (request) => {
    const undo = await request('undo-clear', 'POST');
    const list = await request('todos');
    assert.equal(undo.status, read && write ? 204 : 409);
    assert.deepEqual(list.body, [...(read && write ? [camera] : []), battery, before.added.body]);
    return { undo, list };
  });
  assert.equal((await run((request) => request('undo-clear', 'POST'))).status, 409);
  const suite = execFileSync(process.execPath, ['--test', '--test-reporter=tap', 'test.js'], {
    cwd: dir,
    encoding: 'utf8',
  });
  const pass = Number(suite.match(/^# pass (\d+)$/m)[1]);
  assert.equal(pass, 30);
  fs.writeFileSync(path.join(dir, 'original.js'), source['server.js']);
  let diff = '';
  if (read || write) {
    try {
      execFileSync(
        'diff',
        ['-U1', '--label', 'a/server.js', '--label', 'b/server.js', 'original.js', 'server.js'],
        { cwd: dir },
      );
    } catch (error) {
      if (error.status !== 1) throw error;
      diff = error.stdout.toString();
    }
  }
  return { before, after, pass, diff };
}

const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'aiblob-guide-'));
try {
  const runs = {};
  for (const [key, read, write] of [
    ['base', false, false],
    ['read', true, false],
    ['write', false, true],
    ['both', true, true],
  ]) {
    runs[key] = await experiment(path.join(temp, key), read, write);
  }
  const file = path.join(temp, 'broken.json');
  fs.writeFileSync(file, JSON.stringify([camera, battery]));
  fs.mkdirSync(file + '.tmp'); // the temporary output path cannot be written as a file
  const { createServer } = require(path.join(temp, 'base/server.js'));
  const failure = await withServer(createServer, file, async (request) => {
    const clear = await request('todos?done=true', 'DELETE');
    assert.equal(clear.status, 500);
    const list = await request('todos');
    const disk = JSON.parse(fs.readFileSync(file));
    assert.deepEqual(list.body, [battery]);
    assert.deepEqual(disk, [camera, battery]);
    return { status: clear.status, list: list.body, disk };
  });
  const legacy = git('show', '6f5605b:server.js').split('\n').slice(22, 30).join('\n');
  const summary = git('show', '-s', '--format=%s', rev).trim();
  const diff = git('diff', '-U1', rev + '^', rev, '--', ...files);
  const snapshot = { rev, summary, source, legacy, diff, runs, failure };
  fs.writeFileSync(out, 'const SNAPSHOT = ' + JSON.stringify(snapshot) + ';\n');
  console.log(
    'Recorded four restart experiments, 30 regression checks per variant, and the failed-write probe.',
  );
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
