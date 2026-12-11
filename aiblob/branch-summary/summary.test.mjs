import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { summarize } from './analyze.mjs';
import { render } from './render.mjs';

const server = fileURLToPath(new URL('../../test-webapp/server.js', import.meta.url));

test(
  'todo server keeps branch contracts, named types and executable order',
  { skip: !fs.existsSync(server) },
  () => {
    const scopes = summarize(server),
      post = scopes.find((s) => s.hint === 'Create todo');
    assert.equal(scopes.filter((s) => s.kind === 'Function').length, 16);
    assert.equal(scopes.filter((s) => s.kind === 'Route').length, 7);
    assert.equal(scopes.filter((s) => s.kind === 'Catch').length, 5);
    assert.equal(scopes.filter((s) => s.kind === 'Choice').length, 4);
    const vars = Object.fromEntries(post.variables.map((v) => [v.name, v.type]));
    assert.deepEqual(vars, {
      body: '{ title?: string }',
      title: 'string',
      todo: 'Todo = { id: number, title: string, done: boolean }',
      todos: 'Todo[]',
      req: 'IncomingMessage',
      res: 'ServerResponse',
      nextId: 'number',
    });
    const [read, parse, exception, trim, guard, push, save, send] = post.rows;
    assert.equal(read.s, 'await readBody(req) → rawBody: string');
    assert.equal(parse.s, 'JSON.parse(rawBody) → body');
    assert.ok(exception.continuation && exception.s.includes("'invalid JSON'"));
    assert.match(trim.s, /trim\(\) if typeof/);
    assert.match(guard.s, /^if \(!title\) return/);
    assert.equal(push.s, 'todos.push(todo)');
    assert.equal(scopes.find((s) => s.id === save.link).title, 'save()');
    assert.equal(send.s, 'return send(res, 201, todo)');
    assert.match(scopes.find((s) => s.title.includes("'PATCH' | 'DELETE'")).title, /pathname: \/\^/);
    const ids = new Set(scopes.map((s) => s.id));
    assert.equal(ids.size, scopes.length);
    assert.ok(
      scopes.every(
        (s) => (!s.parent || ids.has(s.parent)) && s.rows.every((r) => !r.link || ids.has(r.link)),
      ),
    );
  },
);

test('independent JS file preserves OR pairs, lexical identity, callbacks, and literal HTML', () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'branch-summary-'));
  try {
    const file = path.join(folder, 'other.js');
    fs.writeFileSync(
      file,
      `
      throw new Error("input was executed");
      function dispatch(request, pathname) {
        if ((request.method === "GET" && pathname === "/a") || (request.method === "POST" && pathname === "/b")) {
          const payload = "<img onerror=run()>";
          queueMicrotask(() => use(payload));
        } else if (pathname === "/other") {
          const payload = 7;
          return use(payload);
        }
        try { run(); } finally { clean(); }
      }
    `,
    );
    const scopes = summarize(file);
    const route = scopes.find((s) => s.kind === 'Route');
    assert.equal(route.title, 'route(method: "GET", pathname: "/a") | route(method: "POST", pathname: "/b")');
    assert.equal(route.variables.find((v) => v.name === 'payload').type, 'string');
    const other = scopes.find((s) => s.kind === 'If' && s.title.includes('/other'));
    assert.equal(other.variables.find((v) => v.name === 'payload').type, 'number');
    assert.ok(scopes.some((s) => s.kind === 'Finally'));
    assert.ok(route.rows.every((r) => !r.s.includes('use(payload)')));
    const callback = scopes.find((s) => s.title === 'queueMicrotask callback()');
    assert.equal(callback.rows[0].s, 'use(payload)');
    const html = render('other.js', scopes);
    assert.ok(html.includes('&lt;img onerror=run()&gt;') && !html.includes('<img onerror=run()>'));
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
});
