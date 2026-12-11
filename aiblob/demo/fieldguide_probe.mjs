// Run the actual fixture behind loopback HTTP. Each start gets a fresh Node process.
import { fork } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const self = fileURLToPath(import.meta.url);
const [app, store, mode] = process.argv.slice(2);
if (mode === 'serve') {
  const { createServer } = createRequire(import.meta.url)(path.join(app, 'server.js'));
  const server = createServer({ dataFile: store });
  server.listen(0, '127.0.0.1', () => process.send(server.address().port));
  process.on('disconnect', () => process.exit(0));
} else {
  const probes = JSON.parse(fs.readFileSync(0, 'utf8'));
  async function run(file, action) {
    const child = fork(self, [app, file, 'serve'], { silent: true, cwd: app });
    let error = '';
    child.stderr.on('data', (chunk) => {
      error = (error + chunk).slice(-1500);
    });
    child.stdout.resume();
    const exited = once(child, 'exit');
    const startup = AbortSignal.timeout(3500);
    try {
      const [port] = await Promise.race([
        once(child, 'message', { signal: startup }),
        exited.then(() => {
          throw Error(error || 'Server exited before listen');
        }),
      ]);
      const request = async (url, method = 'GET', body) => {
        const res = await fetch('http://127.0.0.1:' + port + url, {
          method,
          body: body && JSON.stringify(body),
          signal: AbortSignal.timeout(3500),
          headers: { 'Content-Type': 'application/json' },
        });
        const text = await res.text();
        return { status: res.status, body: text ? JSON.parse(text) : null };
      };
      return await action(request);
    } finally {
      if (child.exitCode === null && child.signalCode === null) child.kill();
      await exited;
    }
  }

  async function undo() {
    const file = path.join(store, 'restart.json');
    const camera = { id: 1, title: 'Pack camera', done: true };
    fs.writeFileSync(file, JSON.stringify({ nextId: 2, todos: [camera] }));
    const beforeRestart = await run(file, async (request) => {
      const clear = await request('/api/todos?done=true', 'DELETE');
      const add = await request('/api/todos', 'POST', { title: 'Print tickets' });
      if (clear.status !== 204 || add.status !== 201)
        throw Error('Setup failed: clear ' + clear.status + ', add ' + add.status);
      return JSON.parse(fs.readFileSync(file, 'utf8'));
    });
    const result = await run(file, async (request) => ({
      undo: await request('/api/undo-clear', 'POST'),
      list: await request('/api/todos'),
    }));
    return { ...result, beforeRestart };
  }

  const result = {};
  if (Object.hasOwn(probes, 'undo')) {
    try {
      result.undo = await undo();
    } catch (error) {
      result.undo = { error: error.message };
    }
  }
  for (const [family, probe] of Object.entries(probes)) {
    if (family === 'undo') continue;
    try {
      const file = path.join(store, encodeURIComponent(family) + '.json');
      fs.writeFileSync(file, JSON.stringify(probe.seed));
      result[family] = await run(file, (request) => request(probe.path, probe.method));
    } catch (error) {
      result[family] = { error: error.message };
    }
  }
  process.stdout.write(JSON.stringify(result));
}
