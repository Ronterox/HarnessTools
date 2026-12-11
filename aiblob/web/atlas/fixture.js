const fixture = {
  "revision": "92b79ca3283b6d4d8653ea62f0b822c91dfa309e",
  "sources": {
    "public/index.html": "<!doctype html>\n<html lang=\"en\">\n<head>\n  <meta charset=\"utf-8\">\n  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n  <title>Todos</title>\n  <style>\n    body { font-family: sans-serif; max-width: 480px; margin: 2rem auto; padding: 0 1rem; }\n    li { cursor: pointer; padding: .25rem 0; }\n    li.done span { text-decoration: line-through; color: #888; }\n    nav a { margin-right: .75rem; color: #06c; }\n    nav a.current { font-weight: bold; color: inherit; text-decoration: none; }\n    .del { margin-left: .5rem; border: 0; background: none; cursor: pointer; font-size: 1.1rem; color: #b00; }\n  </style>\n</head>\n<body>\n  <h1>Todos</h1>\n  <form id=\"form\">\n    <input id=\"title\" placeholder=\"What needs doing?\" autocomplete=\"off\">\n    <button>Add</button>\n  </form>\n  <nav id=\"filters\"></nav>\n  <ul id=\"list\"></ul>\n  <button id=\"clear\" type=\"button\" hidden>Clear completed (0)</button>\n  <button id=\"undo\" type=\"button\" hidden>Undo clear (0)</button>\n  <script>\n    const list = document.getElementById('list');\n    const input = document.getElementById('title');\n    const nav = document.getElementById('filters');\n    const clearBtn = document.getElementById('clear');\n    const undoBtn = document.getElementById('undo');\n    let undoCount = 0; // todos the last clear removed; 0 = no undo on offer\n    const FILTERS = ['all', 'active', 'done'];\n    let allTodos = [];\n\n    // unknown hash behaves like \"all\"\n    function hashFilter() {\n      const f = location.hash.slice(1);\n      return FILTERS.includes(f) ? f : 'all';\n    }\n\n    function visible(todos, filter) {\n      if (filter === 'active') return todos.filter((t) => !t.done);\n      if (filter === 'done') return todos.filter((t) => t.done);\n      return todos;\n    }\n\n    const links = FILTERS.map((f) => {\n      const a = document.createElement('a');\n      a.href = '#' + f;\n      a.textContent = f[0].toUpperCase() + f.slice(1);\n      nav.appendChild(a);\n      return [f, a];\n    });\n\n    function refresh() {\n      const current = hashFilter();\n      for (const [f, a] of links) {\n        a.className = f === current ? 'current' : '';\n        if (f === current) a.setAttribute('aria-current', 'page');\n        else a.removeAttribute('aria-current');\n      }\n      // count the full cached list so the number is right under any filter\n      const n = allTodos.filter((t) => t.done).length;\n      clearBtn.hidden = n === 0;\n      clearBtn.textContent = 'Clear completed (' + n + ')';\n      undoBtn.hidden = undoCount === 0;\n      undoBtn.textContent = 'Undo clear (' + undoCount + ')';\n      render(visible(allTodos, current));\n    }\n\n    clearBtn.onclick = async () => {\n      const n = allTodos.filter((t) => t.done).length;\n      await fetch('/api/todos?done=true', { method: 'DELETE' });\n      if (n > 0) undoCount = n; // an empty clear leaves any earlier offer alone\n      load();\n    };\n\n    undoBtn.onclick = async () => {\n      await fetch('/api/undo-clear', { method: 'POST' });\n      undoCount = 0;\n      load();\n    };\n\n    function render(todos) {\n      list.innerHTML = '';\n      for (const t of todos) {\n        const li = document.createElement('li');\n        const label = document.createElement('span');\n        label.textContent = t.title;\n        li.appendChild(label);\n        if (t.done) li.className = 'done';\n        li.onclick = async () => {\n          undoCount = 0;\n          await fetch('/api/todos/' + t.id, { method: 'PATCH' });\n          load();\n        };\n        const del = document.createElement('button');\n        del.type = 'button';\n        del.className = 'del';\n        del.textContent = '\\u00d7';\n        del.setAttribute('aria-label', 'Delete ' + t.title);\n        del.onclick = async (e) => {\n          e.stopPropagation();\n          undoCount = 0;\n          await fetch('/api/todos/' + t.id, { method: 'DELETE' });\n          load();\n        };\n        li.appendChild(del);\n        list.appendChild(li);\n      }\n    }\n\n    async function load() {\n      allTodos = await (await fetch('/api/todos')).json();\n      refresh();\n    }\n\n    document.getElementById('form').onsubmit = async (e) => {\n      e.preventDefault();\n      const title = input.value.trim();\n      if (!title) return;\n      undoCount = 0;\n      await fetch('/api/todos', {\n        method: 'POST',\n        headers: { 'Content-Type': 'application/json' },\n        body: JSON.stringify({ title }),\n      });\n      input.value = '';\n      load();\n    };\n\n    window.addEventListener('hashchange', refresh);\n    load();\n  </script>\n</body>\n</html>\n",
    "server.js": "const http = require('node:http');\nconst fs = require('node:fs');\nconst path = require('node:path');\n\nconst INDEX = path.join(__dirname, 'public', 'index.html');\nconst DATA_FILE = path.join(__dirname, 'data', 'todos.json');\n\nfunction createServer({ dataFile = DATA_FILE } = {}) {\n  let todos = [];\n  let nextId = 1;\n  let raw = null;\n  try {\n    raw = fs.readFileSync(dataFile, 'utf8');\n  } catch (e) { if (e.code !== 'ENOENT') throw e; }\n  if (raw !== null) {\n    const fail = (why) => new Error(`corrupt data file ${dataFile}: ${why}; fix or remove it to start`);\n    let data;\n    try {\n      data = JSON.parse(raw);\n    } catch (e) {\n      throw fail(e.message);\n    }\n    // legacy format was a bare array of todos\n    const list = Array.isArray(data) ? data : data?.todos;\n    if (!Array.isArray(list) || !list.every((t) => Number.isInteger(t?.id) && typeof t.title === 'string' && typeof t.done === 'boolean')) {\n      throw fail('unexpected structure');\n    }\n    todos = list;\n    const maxId = todos.reduce((max, t) => Math.max(max, t.id), 0);\n    nextId = Math.max(maxId + 1, Number.isInteger(data.nextId) ? data.nextId : 1);\n  }\n\n  // in memory only: a restart drops it, the file format is unchanged\n  let lastCleared = [];\n\n  const save = () => {\n    fs.mkdirSync(path.dirname(dataFile), { recursive: true });\n\t\tfs.writeFileSync(dataFile + '.tmp', JSON.stringify({ nextId, todos }, null, 2)); fs.renameSync(dataFile + '.tmp', dataFile)\n  };\n\n  const send = (res, status, body, type = 'application/json') => {\n    res.writeHead(status, { 'Content-Type': type });\n    res.end(type === 'application/json' ? JSON.stringify(body) : body);\n  };\n\n  const readBody = (req) =>\n    new Promise((resolve, reject) => {\n      let data = '';\n      req.on('data', (c) => (data += c));\n      req.on('end', () => resolve(data));\n      req.on('error', reject);\n    });\n\n  return http.createServer(async (req, res) => {\n    const { pathname, searchParams } = new URL(req.url, 'http://localhost');\n    try {\n      if (req.method === 'GET' && pathname === '/') {\n        return send(res, 200, fs.readFileSync(INDEX), 'text/html; charset=utf-8');\n      }\n      if (req.method === 'GET' && pathname === '/api/health') {\n        return send(res, 200, { ok: true });\n      }\n      if (req.method === 'GET' && pathname === '/api/todos') {\n        return send(res, 200, todos);\n      }\n      if (req.method === 'POST' && pathname === '/api/todos') {\n        let body;\n        try {\n          body = JSON.parse(await readBody(req));\n        } catch {\n          return send(res, 400, { error: 'invalid JSON' });\n        }\n        const title = typeof body?.title === 'string' ? body.title.trim() : '';\n        if (!title) return send(res, 400, { error: 'title required' });\n        const todo = { id: nextId++, title, done: false };\n        todos.push(todo);\n        save();\n        return send(res, 201, todo);\n      }\n      if (req.method === 'DELETE' && pathname === '/api/todos') {\n        // a bare DELETE must never wipe the list\n        if (searchParams.get('done') !== 'true') return send(res, 400, { error: 'done=true required' });\n        const remaining = todos.filter((t) => !t.done);\n        const removed = todos.filter((t) => t.done);\n        todos = remaining;\n        if (removed.length > 0) {\n          lastCleared = removed; // a no-op clear must not wipe the undo buffer\n          save();\n        }\n        res.writeHead(204);\n        return res.end();\n      }\n      if (req.method === 'POST' && pathname === '/api/undo-clear') {\n        if (lastCleared.length === 0) return send(res, 409, { error: 'nothing to undo' });\n        todos = [...todos, ...lastCleared].sort((a, b) => a.id - b.id);\n        lastCleared = []; // one level only\n        save();\n        res.writeHead(204);\n        return res.end();\n      }\n      const m = pathname.match(/^\\/api\\/todos\\/([^/]+)$/);\n      if (m && (req.method === 'PATCH' || req.method === 'DELETE')) {\n        if (!/^\\d+$/.test(m[1])) return send(res, 400, { error: 'invalid id' });\n        const idx = todos.findIndex((t) => t.id === Number(m[1]));\n        if (idx === -1) return send(res, 404, { error: 'not found' });\n        if (req.method === 'DELETE') {\n          todos.splice(idx, 1);\n          save();\n          res.writeHead(204);\n          return res.end();\n        }\n        todos[idx].done = !todos[idx].done;\n        save();\n        return send(res, 200, todos[idx]);\n      }\n      send(res, 404, { error: 'not found' });\n    } catch (err) {\n      send(res, 500, { error: err.message });\n    }\n  });\n}\n\nif (require.main === module) {\n  const port = process.env.PORT || 3000;\n  let server;\n  try {\n    server = createServer();\n  } catch (e) {\n    console.error(`error: ${e.message}`);\n    process.exit(1);\n  }\n  server.listen(port, () => console.log(`listening on http://localhost:${port}`));\n}\n\nmodule.exports = { createServer };\n",
    "test.js": "const { test, before, after } = require('node:test');\nconst assert = require('node:assert/strict');\nconst fs = require('node:fs');\nconst os = require('node:os');\nconst path = require('node:path');\nconst vm = require('node:vm');\nconst { createServer } = require('./server');\n\nlet server;\nlet base;\nconst tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'todos-'));\nconst dataFile = path.join(tmp, 'data', 'todos.json');\n\nbefore(async () => {\n  server = createServer({ dataFile });\n  await new Promise((r) => server.listen(0, r));\n  base = `http://localhost:${server.address().port}`;\n});\n\nafter(async () => {\n  await new Promise((r) => server.close(r));\n  fs.rmSync(tmp, { recursive: true, force: true });\n});\n\nconst post = (body) =>\n  fetch(`${base}/api/todos`, {\n    method: 'POST',\n    headers: { 'Content-Type': 'application/json' },\n    body: JSON.stringify(body),\n  });\nconst patch = (id) => fetch(`${base}/api/todos/${id}`, { method: 'PATCH' });\nconst del = (id) => fetch(`${base}/api/todos/${id}`, { method: 'DELETE' });\n\ntest('GET / serves index.html', async () => {\n  const res = await fetch(`${base}/`);\n  assert.equal(res.status, 200);\n  assert.match(res.headers.get('content-type'), /text\\/html/);\n  const html = await res.text();\n  assert.match(html, /<title>Todos<\\/title>/);\n});\n\ntest('GET /api/health returns ok', async () => {\n  const res = await fetch(`${base}/api/health`);\n  assert.equal(res.status, 200);\n  assert.deepEqual(await res.json(), { ok: true });\n});\n\ntest('GET /api/todos starts empty', async () => {\n  const res = await fetch(`${base}/api/todos`);\n  assert.equal(res.status, 200);\n  assert.deepEqual(await res.json(), []);\n});\n\ntest('POST /api/todos creates a todo', async () => {\n  const res = await post({ title: 'buy milk' });\n  assert.equal(res.status, 201);\n  assert.deepEqual(await res.json(), { id: 1, title: 'buy milk', done: false });\n\n  const list = await (await fetch(`${base}/api/todos`)).json();\n  assert.equal(list.length, 1);\n});\n\ntest('POST /api/todos rejects empty/blank title with 400', async () => {\n  for (const body of [{ title: '' }, { title: '   ' }, {}]) {\n    assert.equal((await post(body)).status, 400);\n  }\n});\n\ntest('PATCH /api/todos/:id toggles done; 404 unknown, 400 non-numeric', async () => {\n  assert.equal((await (await patch(1)).json()).done, true);\n  assert.equal((await (await patch(1)).json()).done, false);\n  assert.equal((await patch(999)).status, 404);\n  assert.equal((await patch('abc')).status, 400);\n});\n\ntest('DELETE /api/todos/:id removes; 204, 404 unknown', async () => {\n  const { id } = await (await post({ title: 'temp' })).json();\n  assert.equal((await del(id)).status, 204);\n  const list = await (await fetch(`${base}/api/todos`)).json();\n  assert.ok(!list.some((t) => t.id === id));\n  assert.equal((await del(id)).status, 404);\n});\n\ntest('todos persist to disk and load on start', async () => {\n  const { id } = await (await post({ title: 'persist me' })).json();\n  const saved = JSON.parse(fs.readFileSync(dataFile, 'utf8'));\n  assert.ok(saved.nextId > id);\n  assert.ok(saved.todos.some((t) => t.id === id && t.title === 'persist me'));\n\n  const second = createServer({ dataFile });\n  await new Promise((r) => second.listen(0, r));\n  try {\n    const url = `http://localhost:${second.address().port}/api/todos`;\n    const list = await (await fetch(url)).json();\n    assert.ok(list.some((t) => t.id === id));\n    const next = await (await fetch(url, {\n      method: 'POST',\n      headers: { 'Content-Type': 'application/json' },\n      body: JSON.stringify({ title: 'after reload' }),\n    })).json();\n    assert.ok(next.id > id);\n  } finally {\n    await new Promise((r) => second.close(r));\n  }\n});\n\ntest('ids are never reused after deleting the last todo and restarting', async () => {\n  const file = path.join(tmp, 'reuse', 'todos.json');\n  const run = async (fn) => {\n    const srv = createServer({ dataFile: file });\n    await new Promise((r) => srv.listen(0, r));\n    try {\n      return await fn(`http://localhost:${srv.address().port}/api/todos`);\n    } finally {\n      await new Promise((r) => srv.close(r));\n    }\n  };\n  const add = async (url) =>\n    (await fetch(url, {\n      method: 'POST',\n      headers: { 'Content-Type': 'application/json' },\n      body: JSON.stringify({ title: 'x' }),\n    })).json();\n  const first = await run(async (url) => {\n    const t = await add(url);\n    await fetch(`${url}/${t.id}`, { method: 'DELETE' });\n    return t;\n  });\n  const second = await run(add);\n  assert.ok(second.id > first.id);\n});\n\ntest('corrupt data file refuses to start and is left untouched', () => {\n  const file = path.join(tmp, 'corrupt', 'todos.json');\n  fs.mkdirSync(path.dirname(file), { recursive: true });\n  for (const bad of ['{not json', '{\"todos\": \"nope\"}', '[{\"id\":\"a\"}]']) {\n    fs.writeFileSync(file, bad);\n    assert.throws(() => createServer({ dataFile: file }), /corrupt data file/);\n    assert.equal(fs.readFileSync(file, 'utf8'), bad);\n  }\n});\n\n// Runs the page's inline script against a real server with a minimal fake DOM,\n// so the UI is exercised by behaviour (clicks -> HTTP calls -> re-render).\nasync function openPage(baseUrl) {\n  const html = await (await fetch(`${baseUrl}/`)).text();\n  const script = html.match(/<script>([\\s\\S]*?)<\\/script>/)[1];\n  const calls = [];\n  let inflight = 0;\n\n  class El {\n    constructor(tag) {\n      this.tag = tag;\n      this.children = [];\n      this.parent = null;\n      this.attrs = {};\n      this.className = '';\n      this.textContent = '';\n      this.value = '';\n      this.hidden = false;\n    }\n    appendChild(c) {\n      c.parent = this;\n      this.children.push(c);\n      return c;\n    }\n    setAttribute(k, v) { this.attrs[k] = v; }\n    removeAttribute(k) { delete this.attrs[k]; }\n    set innerHTML(_) { this.children = []; }\n    get innerHTML() { return ''; }\n  }\n  const els = { list: new El('ul'), title: new El('input'), form: new El('form'), filters: new El('nav'), clear: new El('button'), undo: new El('button') };\n  const location = { hash: '' };\n  const listeners = {};\n  const window = { addEventListener: (type, fn) => (listeners[type] = fn) };\n  const setHash = async (h) => {\n    location.hash = h;\n    listeners.hashchange?.();\n    await settle();\n  };\n  const document = {\n    getElementById: (id) => els[id],\n    createElement: (tag) => new El(tag),\n  };\n  const pageFetch = async (url, opts = {}) => {\n    calls.push(opts.method || 'GET');\n    inflight++;\n    try {\n      const res = await fetch(baseUrl + url, opts);\n      const body = res.status === 204 ? null : await res.arrayBuffer();\n      return new Response(body, { status: res.status, headers: res.headers });\n    } finally {\n      inflight--;\n    }\n  };\n  const settle = async () => {\n    for (let quiet = 0; quiet < 3; ) {\n      await new Promise((r) => setImmediate(r));\n      quiet = inflight === 0 ? quiet + 1 : 0;\n    }\n  };\n  // simulate a click that bubbles up unless stopPropagation() is called\n  const click = async (el) => {\n    let stopped = false;\n    const evt = { stopPropagation() { stopped = true; } };\n    for (let n = el; n && !stopped; n = n.parent) {\n      if (n.onclick) await n.onclick(evt);\n    }\n    await settle();\n  };\n  vm.runInNewContext(script, { document, fetch: pageFetch, location, window, console });\n  await settle();\n  const item = (title) => els.list.children.find((li) => li.children[0].textContent === title);\n  const titles = () => els.list.children.map((li) => li.children[0].textContent);\n  return { els, calls, click, settle, item, setHash, titles };\n}\n\ntest('UI: delete button calls DELETE, removes the item, and does not toggle it', async () => {\n  const file = path.join(tmp, 'ui', 'todos.json');\n  const srv = createServer({ dataFile: file });\n  await new Promise((r) => srv.listen(0, r));\n  const url = `http://localhost:${srv.address().port}`;\n  try {\n    for (const title of ['keep', 'drop']) {\n      await fetch(`${url}/api/todos`, {\n        method: 'POST',\n        headers: { 'Content-Type': 'application/json' },\n        body: JSON.stringify({ title }),\n      });\n    }\n    const page = await openPage(url);\n    assert.equal(page.els.list.children.length, 2);\n\n    const btn = page.item('drop').children.find((c) => c.className === 'del');\n    assert.equal(btn.textContent, '\\u00d7');\n    page.calls.length = 0;\n    await page.click(btn);\n\n    assert.ok(page.calls.includes('DELETE'));\n    assert.ok(!page.calls.includes('PATCH'), 'delete click must not bubble into a toggle');\n    assert.deepEqual(page.els.list.children.map((li) => li.children[0].textContent), ['keep']);\n    const server = await (await fetch(`${url}/api/todos`)).json();\n    assert.deepEqual(server.map((t) => t.title), ['keep']);\n  } finally {\n    await new Promise((r) => srv.close(r));\n  }\n});\n\ntest('UI: clicking an item toggles it; the form adds an item', async () => {\n  const file = path.join(tmp, 'ui2', 'todos.json');\n  const srv = createServer({ dataFile: file });\n  await new Promise((r) => srv.listen(0, r));\n  const url = `http://localhost:${srv.address().port}`;\n  try {\n    const page = await openPage(url);\n    page.els.title.value = '  write tests ';\n    await page.els.form.onsubmit({ preventDefault() {} });\n    await page.settle();\n    assert.equal(page.els.title.value, '');\n    assert.ok(page.item('write tests'));\n\n    await page.click(page.item('write tests'));\n    assert.equal(page.item('write tests').className, 'done');\n    const server = await (await fetch(`${url}/api/todos`)).json();\n    assert.equal(server[0].done, true);\n\n    page.els.title.value = '   ';\n    page.calls.length = 0;\n    await page.els.form.onsubmit({ preventDefault() {} });\n    assert.deepEqual(page.calls, []);\n  } finally {\n    await new Promise((r) => srv.close(r));\n  }\n});\n\ntest('UI: filters follow location.hash without refetching', async () => {\n  const file = path.join(tmp, 'ui3', 'todos.json');\n  const srv = createServer({ dataFile: file });\n  await new Promise((r) => srv.listen(0, r));\n  const url = `http://localhost:${srv.address().port}`;\n  try {\n    for (const title of ['a', 'b', 'c']) {\n      await fetch(`${url}/api/todos`, {\n        method: 'POST',\n        headers: { 'Content-Type': 'application/json' },\n        body: JSON.stringify({ title }),\n      });\n    }\n    await fetch(`${url}/api/todos/2`, { method: 'PATCH' }); // b is done\n\n    const page = await openPage(url);\n    const nav = page.els.filters.children;\n    assert.deepEqual(nav.map((a) => a.textContent), ['All', 'Active', 'Done']);\n    assert.deepEqual(nav.map((a) => a.href), ['#all', '#active', '#done']);\n    const current = () => nav.filter((a) => a.className === 'current').map((a) => a.textContent);\n\n    assert.deepEqual(page.titles(), ['a', 'b', 'c']); // default is all\n    assert.deepEqual(current(), ['All']);\n\n    page.calls.length = 0;\n    await page.setHash('#active');\n    assert.deepEqual(page.titles(), ['a', 'c']);\n    assert.deepEqual(current(), ['Active']);\n    await page.setHash('#done');\n    assert.deepEqual(page.titles(), ['b']);\n    assert.deepEqual(current(), ['Done']);\n    await page.setHash('#bogus'); // unknown behaves like all\n    assert.deepEqual(page.titles(), ['a', 'b', 'c']);\n    assert.deepEqual(current(), ['All']);\n    assert.deepEqual(page.calls, [], 'hashchange must not fetch');\n\n    // toggling under a filter re-renders against the new server state\n    await page.setHash('#active');\n    await page.click(page.item('a'));\n    assert.deepEqual(page.titles(), ['c']);\n  } finally {\n    await new Promise((r) => srv.close(r));\n  }\n});\n\ntest('PATCH persists: toggled state survives a restart', async () => {\n  const file = path.join(tmp, 'patch', 'todos.json');\n  const run = async (fn) => {\n    const srv = createServer({ dataFile: file });\n    await new Promise((r) => srv.listen(0, r));\n    try {\n      return await fn(`http://localhost:${srv.address().port}/api/todos`);\n    } finally {\n      await new Promise((r) => srv.close(r));\n    }\n  };\n  const { id } = await run(async (url) => {\n    const t = await (await fetch(url, {\n      method: 'POST',\n      headers: { 'Content-Type': 'application/json' },\n      body: JSON.stringify({ title: 'toggle me' }),\n    })).json();\n    assert.equal((await fetch(`${url}/${t.id}`, { method: 'PATCH' })).status, 200);\n    return t;\n  });\n  const list = await run(async (url) => (await fetch(url)).json());\n  assert.equal(list.find((t) => t.id === id).done, true);\n});\n\ntest('DELETE unknown id leaves the list unchanged', async () => {\n  const before = await (await fetch(`${base}/api/todos`)).json();\n  assert.ok(before.length > 0);\n  assert.equal((await del(999999)).status, 404);\n  assert.deepEqual(await (await fetch(`${base}/api/todos`)).json(), before);\n});\n\nasync function withServer(file, fn) {\n  const srv = createServer({ dataFile: file });\n  await new Promise((r) => srv.listen(0, r));\n  try {\n    return await fn(`http://localhost:${srv.address().port}`);\n  } finally {\n    await new Promise((r) => srv.close(r));\n  }\n}\nconst addTodo = async (url, title, done = false) => {\n  const t = await (await fetch(`${url}/api/todos`, {\n    method: 'POST',\n    headers: { 'Content-Type': 'application/json' },\n    body: JSON.stringify({ title }),\n  })).json();\n  if (done) await fetch(`${url}/api/todos/${t.id}`, { method: 'PATCH' });\n  return t;\n};\nconst listOf = async (url) => (await fetch(`${url}/api/todos`)).json();\n\ntest('DELETE /api/todos?done=true clears done todos, keeps order, 204 empty body', async () => {\n  const file = path.join(tmp, 'clear1', 'todos.json');\n  await withServer(file, async (url) => {\n    await addTodo(url, 'a1');\n    await addTodo(url, 'd1', true);\n    await addTodo(url, 'a2');\n    await addTodo(url, 'd2', true);\n    const res = await fetch(`${url}/api/todos?done=true`, { method: 'DELETE' });\n    assert.equal(res.status, 204);\n    assert.equal(await res.text(), '');\n    assert.deepEqual((await listOf(url)).map((t) => t.title), ['a1', 'a2']);\n  });\n});\n\ntest('clear completed with nothing done is a 204 no-op and leaves the file alone', async () => {\n  const file = path.join(tmp, 'clear2', 'todos.json');\n  await withServer(file, async (url) => {\n    await addTodo(url, 'x');\n    await addTodo(url, 'y');\n    const before = await listOf(url);\n    const bytes = fs.readFileSync(file, 'utf8');\n    const mtime = fs.statSync(file).mtimeMs;\n    const res = await fetch(`${url}/api/todos?done=true`, { method: 'DELETE' });\n    assert.equal(res.status, 204);\n    assert.deepEqual(await listOf(url), before);\n    assert.equal(fs.readFileSync(file, 'utf8'), bytes);\n    assert.equal(fs.statSync(file).mtimeMs, mtime);\n  });\n});\n\ntest('DELETE /api/todos without done=true is 400 and never wipes the list', async () => {\n  const file = path.join(tmp, 'clear3', 'todos.json');\n  await withServer(file, async (url) => {\n    await addTodo(url, 'p');\n    await addTodo(url, 'q', true);\n    const before = await listOf(url);\n    for (const q of ['', '?done=false', '?done=1', '?done=']) {\n      assert.equal((await fetch(`${url}/api/todos${q}`, { method: 'DELETE' })).status, 400, q);\n    }\n    assert.deepEqual(await listOf(url), before);\n  });\n});\n\ntest('clear completed persists and ids are still never reused after restart', async () => {\n  const file = path.join(tmp, 'clear4', 'todos.json');\n  const earlier = await withServer(file, async (url) => {\n    const ts = [await addTodo(url, 'keep'), await addTodo(url, 'gone1', true), await addTodo(url, 'gone2', true)];\n    await fetch(`${url}/api/todos?done=true`, { method: 'DELETE' });\n    return ts;\n  });\n  await withServer(file, async (url) => {\n    assert.deepEqual((await listOf(url)).map((t) => t.title), ['keep']);\n    const next = await addTodo(url, 'new');\n    assert.ok(earlier.every((t) => next.id > t.id));\n  });\n});\n\ntest('UI: Clear completed shows the done count, sends DELETE (no PATCH), updates the list', async () => {\n  const file = path.join(tmp, 'ui4', 'todos.json');\n  await withServer(file, async (url) => {\n    await addTodo(url, 'act');\n    await addTodo(url, 'fin', true);\n    const page = await openPage(url);\n    const btn = page.els.clear;\n    assert.equal(btn.hidden, false);\n    assert.match(btn.textContent, /\\(1\\)/);\n    page.calls.length = 0;\n    await page.click(btn);\n    assert.ok(page.calls.includes('DELETE'));\n    assert.ok(!page.calls.includes('PATCH'));\n    assert.deepEqual(page.titles(), ['act']);\n    assert.equal(btn.hidden, true);\n  });\n});\n\ntest('UI: Clear completed is hidden when nothing is done', async () => {\n  const file = path.join(tmp, 'ui5', 'todos.json');\n  await withServer(file, async (url) => {\n    await addTodo(url, 'only active');\n    const page = await openPage(url);\n    assert.equal(page.els.clear.hidden, true);\n  });\n});\n\ntest('UI: clearing under #done empties the list, keeps the Done filter, hides the button', async () => {\n  const file = path.join(tmp, 'ui6', 'todos.json');\n  await withServer(file, async (url) => {\n    await addTodo(url, 'act');\n    await addTodo(url, 'fin1', true);\n    await addTodo(url, 'fin2', true);\n    const page = await openPage(url);\n    await page.setHash('#done');\n    assert.deepEqual(page.titles(), ['fin1', 'fin2']);\n    assert.match(page.els.clear.textContent, /\\(2\\)/); // counts all done, not just visible\n    await page.click(page.els.clear);\n    assert.deepEqual(page.titles(), []);\n    assert.deepEqual(page.els.filters.children.filter((a) => a.className === 'current').map((a) => a.textContent), ['Done']);\n    assert.equal(page.els.clear.hidden, true);\n    await page.setHash('#all');\n    assert.deepEqual(page.titles(), ['act']);\n  });\n});\n\nconst clearDone = (url) => fetch(`${url}/api/todos?done=true`, { method: 'DELETE' });\nconst undo = (url) => fetch(`${url}/api/undo-clear`, { method: 'POST' });\nconst four = async (url) => [\n  await addTodo(url, 'a1'),\n  await addTodo(url, 'd1', true),\n  await addTodo(url, 'a2'),\n  await addTodo(url, 'd2', true),\n];\n\ntest('undo-clear restores cleared todos with original ids, order and done flags', async () => {\n  await withServer(path.join(tmp, 'undo1', 'todos.json'), async (url) => {\n    await four(url);\n    const before = await listOf(url);\n    await clearDone(url);\n    assert.equal(before.length - (await listOf(url)).length, 2);\n    const res = await undo(url);\n    assert.equal(res.status, 204);\n    assert.deepEqual(await listOf(url), before);\n  });\n});\n\ntest('undo-clear with nothing cleared is 409 and changes nothing', async () => {\n  await withServer(path.join(tmp, 'undo2', 'todos.json'), async (url) => {\n    await addTodo(url, 'x');\n    const before = await listOf(url);\n    assert.equal((await undo(url)).status, 409);\n    assert.deepEqual(await listOf(url), before);\n  });\n});\n\ntest('undo-clear is one level: a second undo is 409', async () => {\n  await withServer(path.join(tmp, 'undo3', 'todos.json'), async (url) => {\n    await four(url);\n    await clearDone(url);\n    assert.equal((await undo(url)).status, 204);\n    assert.equal((await undo(url)).status, 409);\n  });\n});\n\ntest('a no-op clear does not wipe the undo buffer', async () => {\n  await withServer(path.join(tmp, 'undo4', 'todos.json'), async (url) => {\n    await four(url);\n    const before = await listOf(url);\n    await clearDone(url);\n    assert.equal((await clearDone(url)).status, 204); // nothing left to clear\n    assert.equal((await undo(url)).status, 204);\n    assert.deepEqual(await listOf(url), before);\n  });\n});\n\ntest('undo-clear persists across restart and ids stay unique afterwards', async () => {\n  const file = path.join(tmp, 'undo5', 'todos.json');\n  const created = await withServer(file, async (url) => {\n    const ts = await four(url);\n    await clearDone(url);\n    await undo(url);\n    return ts;\n  });\n  await withServer(file, async (url) => {\n    assert.deepEqual((await listOf(url)).map((t) => t.title), ['a1', 'd1', 'a2', 'd2']);\n    const next = await addTodo(url, 'after');\n    assert.ok(created.every((t) => next.id > t.id));\n  });\n});\n\ntest('undo-clear keeps todos added after the clear', async () => {\n  await withServer(path.join(tmp, 'undo6', 'todos.json'), async (url) => {\n    const ts = await four(url);\n    await clearDone(url);\n    const added = await addTodo(url, 'new');\n    await undo(url);\n    const list = await listOf(url);\n    assert.deepEqual(list.map((t) => t.title), ['a1', 'd1', 'a2', 'd2', 'new']);\n    assert.equal(list.find((t) => t.title === 'd1').id, ts[1].id);\n    assert.equal(list.find((t) => t.title === 'new').id, added.id);\n  });\n});\n\ntest('UI: Undo clear shows the removed count, POSTs, restores the list, then hides', async () => {\n  await withServer(path.join(tmp, 'ui7', 'todos.json'), async (url) => {\n    await addTodo(url, 'act');\n    await addTodo(url, 'fin', true);\n    const page = await openPage(url);\n    assert.equal(page.els.undo.hidden, true);\n    await page.click(page.els.clear);\n    assert.equal(page.els.undo.hidden, false);\n    assert.match(page.els.undo.textContent, /\\(1\\)/);\n    assert.deepEqual(page.titles(), ['act']);\n    page.calls.length = 0;\n    await page.click(page.els.undo);\n    assert.ok(page.calls.includes('POST'));\n    assert.deepEqual(page.titles(), ['act', 'fin']);\n    assert.equal(page.els.undo.hidden, true);\n  });\n});\n\ntest('UI: any other change hides the undo offer', async () => {\n  await withServer(path.join(tmp, 'ui8', 'todos.json'), async (url) => {\n    await addTodo(url, 'act');\n    await addTodo(url, 'fin', true);\n    const page = await openPage(url);\n    await page.click(page.els.clear);\n    assert.equal(page.els.undo.hidden, false);\n    await page.click(page.item('act')); // toggle\n    assert.equal(page.els.undo.hidden, true);\n  });\n});\n"
  },
  "runs": {
    "create": {
      "input": {
        "title": "  Pack camera  "
      },
      "response": {
        "method": "POST",
        "route": "/api/todos",
        "status": 201,
        "body": {
          "id": 1,
          "title": "Pack camera",
          "done": false
        }
      },
      "list": {
        "method": "GET",
        "route": "/api/todos",
        "status": 200,
        "body": [
          {
            "id": 1,
            "title": "Pack camera",
            "done": false
          }
        ]
      },
      "file": {
        "nextId": 2,
        "todos": [
          {
            "id": 1,
            "title": "Pack camera",
            "done": false
          }
        ]
      }
    },
    "blank": {
      "input": {
        "title": "   "
      },
      "response": {
        "method": "POST",
        "route": "/api/todos",
        "status": 400,
        "body": {
          "error": "title required"
        }
      },
      "list": {
        "method": "GET",
        "route": "/api/todos",
        "status": 200,
        "body": [
          {
            "id": 1,
            "title": "Pack camera",
            "done": false
          }
        ]
      },
      "file": {
        "nextId": 2,
        "todos": [
          {
            "id": 1,
            "title": "Pack camera",
            "done": false
          }
        ]
      }
    },
    "toggle": {
      "response": {
        "method": "PATCH",
        "route": "/api/todos/1",
        "status": 200,
        "body": {
          "id": 1,
          "title": "Pack camera",
          "done": true
        }
      },
      "file": {
        "nextId": 2,
        "todos": [
          {
            "id": 1,
            "title": "Pack camera",
            "done": true
          }
        ]
      }
    },
    "clear": {
      "before": {
        "method": "GET",
        "route": "/api/todos",
        "status": 200,
        "body": [
          {
            "id": 1,
            "title": "Pack camera",
            "done": true
          },
          {
            "id": 2,
            "title": "Charge batteries",
            "done": false
          }
        ]
      },
      "response": {
        "method": "DELETE",
        "route": "/api/todos?done=true",
        "status": 204,
        "body": null
      },
      "file": {
        "nextId": 3,
        "todos": [
          {
            "id": 2,
            "title": "Charge batteries",
            "done": false
          }
        ]
      }
    },
    "undo": {
      "secondClient": {
        "method": "POST",
        "route": "/api/todos",
        "status": 201,
        "body": {
          "id": 3,
          "title": "Bring tripod",
          "done": false
        }
      },
      "response": {
        "method": "POST",
        "route": "/api/undo-clear",
        "status": 204,
        "body": null
      },
      "list": {
        "method": "GET",
        "route": "/api/todos",
        "status": 200,
        "body": [
          {
            "id": 1,
            "title": "Pack camera",
            "done": true
          },
          {
            "id": 2,
            "title": "Charge batteries",
            "done": false
          },
          {
            "id": 3,
            "title": "Bring tripod",
            "done": false
          }
        ]
      },
      "file": {
        "nextId": 4,
        "todos": [
          {
            "id": 1,
            "title": "Pack camera",
            "done": true
          },
          {
            "id": 2,
            "title": "Charge batteries",
            "done": false
          },
          {
            "id": 3,
            "title": "Bring tripod",
            "done": false
          }
        ]
      }
    },
    "empty": {
      "response": {
        "method": "POST",
        "route": "/api/undo-clear",
        "status": 409,
        "body": {
          "error": "nothing to undo"
        }
      },
      "list": {
        "method": "GET",
        "route": "/api/todos",
        "status": 200,
        "body": [
          {
            "id": 1,
            "title": "Pack camera",
            "done": true
          },
          {
            "id": 2,
            "title": "Charge batteries",
            "done": false
          },
          {
            "id": 3,
            "title": "Bring tripod",
            "done": false
          }
        ]
      },
      "file": {
        "nextId": 4,
        "todos": [
          {
            "id": 1,
            "title": "Pack camera",
            "done": true
          },
          {
            "id": 2,
            "title": "Charge batteries",
            "done": false
          },
          {
            "id": 3,
            "title": "Bring tripod",
            "done": false
          }
        ]
      }
    },
    "restart": {
      "response": {
        "method": "POST",
        "route": "/api/undo-clear",
        "status": 409,
        "body": {
          "error": "nothing to undo"
        }
      },
      "file": {
        "nextId": 4,
        "todos": [
          {
            "id": 2,
            "title": "Charge batteries",
            "done": false
          },
          {
            "id": 3,
            "title": "Bring tripod",
            "done": false
          }
        ]
      },
      "list": {
        "method": "GET",
        "route": "/api/todos",
        "status": 200,
        "body": [
          {
            "id": 2,
            "title": "Charge batteries",
            "done": false
          },
          {
            "id": 3,
            "title": "Bring tripod",
            "done": false
          }
        ]
      }
    },
    "failed": {
      "response": {
        "method": "POST",
        "route": "/api/todos",
        "status": 500,
        "body": {
          "error": "EISDIR: illegal operation on a directory, open '<temp>/data/todos.json.tmp'"
        }
      },
      "list": {
        "method": "GET",
        "route": "/api/todos",
        "status": 200,
        "body": [
          {
            "id": 2,
            "title": "Charge batteries",
            "done": false
          },
          {
            "id": 3,
            "title": "Bring tripod",
            "done": false
          },
          {
            "id": 4,
            "title": "Check light",
            "done": false
          }
        ]
      },
      "file": {
        "nextId": 4,
        "todos": [
          {
            "id": 2,
            "title": "Charge batteries",
            "done": false
          },
          {
            "id": 3,
            "title": "Bring tripod",
            "done": false
          }
        ]
      }
    }
  },
  "changes": [
    {
      "id": "92b79ca3283b6d4d8653ea62f0b822c91dfa309e",
      "parent": "cf4d015486a1f865a4014764e746e45a27d7a65d",
      "subject": "feat: undo last clear (in-memory buffer, 409 when nothing to undo)",
      "diff": "diff --git a/public/index.html b/public/index.html\nindex 96da5ee..b52baed 100644\n--- a/public/index.html\n+++ b/public/index.html\n@@ -22,11 +22,14 @@\n   <nav id=\"filters\"></nav>\n   <ul id=\"list\"></ul>\n   <button id=\"clear\" type=\"button\" hidden>Clear completed (0)</button>\n+  <button id=\"undo\" type=\"button\" hidden>Undo clear (0)</button>\n   <script>\n     const list = document.getElementById('list');\n     const input = document.getElementById('title');\n     const nav = document.getElementById('filters');\n     const clearBtn = document.getElementById('clear');\n+    const undoBtn = document.getElementById('undo');\n+    let undoCount = 0; // todos the last clear removed; 0 = no undo on offer\n     const FILTERS = ['all', 'active', 'done'];\n     let allTodos = [];\n \n@@ -61,11 +64,21 @@\n       const n = allTodos.filter((t) => t.done).length;\n       clearBtn.hidden = n === 0;\n       clearBtn.textContent = 'Clear completed (' + n + ')';\n+      undoBtn.hidden = undoCount === 0;\n+      undoBtn.textContent = 'Undo clear (' + undoCount + ')';\n       render(visible(allTodos, current));\n     }\n \n     clearBtn.onclick = async () => {\n+      const n = allTodos.filter((t) => t.done).length;\n       await fetch('/api/todos?done=true', { method: 'DELETE' });\n+      if (n > 0) undoCount = n; // an empty clear leaves any earlier offer alone\n+      load();\n+    };\n+\n+    undoBtn.onclick = async () => {\n+      await fetch('/api/undo-clear', { method: 'POST' });\n+      undoCount = 0;\n       load();\n     };\n \n@@ -78,6 +91,7 @@\n         li.appendChild(label);\n         if (t.done) li.className = 'done';\n         li.onclick = async () => {\n+          undoCount = 0;\n           await fetch('/api/todos/' + t.id, { method: 'PATCH' });\n           load();\n         };\n@@ -88,6 +102,7 @@\n         del.setAttribute('aria-label', 'Delete ' + t.title);\n         del.onclick = async (e) => {\n           e.stopPropagation();\n+          undoCount = 0;\n           await fetch('/api/todos/' + t.id, { method: 'DELETE' });\n           load();\n         };\n@@ -105,6 +120,7 @@\n       e.preventDefault();\n       const title = input.value.trim();\n       if (!title) return;\n+      undoCount = 0;\n       await fetch('/api/todos', {\n         method: 'POST',\n         headers: { 'Content-Type': 'application/json' },\ndiff --git a/server.js b/server.js\nindex 914fd79..f51ac70 100644\n--- a/server.js\n+++ b/server.js\n@@ -30,6 +30,9 @@ function createServer({ dataFile = DATA_FILE } = {}) {\n     nextId = Math.max(maxId + 1, Number.isInteger(data.nextId) ? data.nextId : 1);\n   }\n \n+  // in memory only: a restart drops it, the file format is unchanged\n+  let lastCleared = [];\n+\n   const save = () => {\n     fs.mkdirSync(path.dirname(dataFile), { recursive: true });\n \t\tfs.writeFileSync(dataFile + '.tmp', JSON.stringify({ nextId, todos }, null, 2)); fs.renameSync(dataFile + '.tmp', dataFile)\n@@ -78,9 +81,20 @@ function createServer({ dataFile = DATA_FILE } = {}) {\n         // a bare DELETE must never wipe the list\n         if (searchParams.get('done') !== 'true') return send(res, 400, { error: 'done=true required' });\n         const remaining = todos.filter((t) => !t.done);\n-        const removed = todos.length - remaining.length;\n+        const removed = todos.filter((t) => t.done);\n         todos = remaining;\n-        if (removed > 0) save();\n+        if (removed.length > 0) {\n+          lastCleared = removed; // a no-op clear must not wipe the undo buffer\n+          save();\n+        }\n+        res.writeHead(204);\n+        return res.end();\n+      }\n+      if (req.method === 'POST' && pathname === '/api/undo-clear') {\n+        if (lastCleared.length === 0) return send(res, 409, { error: 'nothing to undo' });\n+        todos = [...todos, ...lastCleared].sort((a, b) => a.id - b.id);\n+        lastCleared = []; // one level only\n+        save();\n         res.writeHead(204);\n         return res.end();\n       }\ndiff --git a/test.js b/test.js\nindex 6ea6467..a26662f 100644\n--- a/test.js\n+++ b/test.js\n@@ -169,7 +169,7 @@ async function openPage(baseUrl) {\n     set innerHTML(_) { this.children = []; }\n     get innerHTML() { return ''; }\n   }\n-  const els = { list: new El('ul'), title: new El('input'), form: new El('form'), filters: new El('nav'), clear: new El('button') };\n+  const els = { list: new El('ul'), title: new El('input'), form: new El('form'), filters: new El('nav'), clear: new El('button'), undo: new El('button') };\n   const location = { hash: '' };\n   const listeners = {};\n   const window = { addEventListener: (type, fn) => (listeners[type] = fn) };\n@@ -471,3 +471,111 @@ test('UI: clearing under #done empties the list, keeps the Done filter, hides th\n     assert.deepEqual(page.titles(), ['act']);\n   });\n });\n+\n+const clearDone = (url) => fetch(`${url}/api/todos?done=true`, { method: 'DELETE' });\n+const undo = (url) => fetch(`${url}/api/undo-clear`, { method: 'POST' });\n+const four = async (url) => [\n+  await addTodo(url, 'a1'),\n+  await addTodo(url, 'd1', true),\n+  await addTodo(url, 'a2'),\n+  await addTodo(url, 'd2', true),\n+];\n+\n+test('undo-clear restores cleared todos with original ids, order and done flags', async () => {\n+  await withServer(path.join(tmp, 'undo1', 'todos.json'), async (url) => {\n+    await four(url);\n+    const before = await listOf(url);\n+    await clearDone(url);\n+    assert.equal(before.length - (await listOf(url)).length, 2);\n+    const res = await undo(url);\n+    assert.equal(res.status, 204);\n+    assert.deepEqual(await listOf(url), before);\n+  });\n+});\n+\n+test('undo-clear with nothing cleared is 409 and changes nothing', async () => {\n+  await withServer(path.join(tmp, 'undo2', 'todos.json'), async (url) => {\n+    await addTodo(url, 'x');\n+    const before = await listOf(url);\n+    assert.equal((await undo(url)).status, 409);\n+    assert.deepEqual(await listOf(url), before);\n+  });\n+});\n+\n+test('undo-clear is one level: a second undo is 409', async () => {\n+  await withServer(path.join(tmp, 'undo3', 'todos.json'), async (url) => {\n+    await four(url);\n+    await clearDone(url);\n+    assert.equal((await undo(url)).status, 204);\n+    assert.equal((await undo(url)).status, 409);\n+  });\n+});\n+\n+test('a no-op clear does not wipe the undo buffer', async () => {\n+  await withServer(path.join(tmp, 'undo4', 'todos.json'), async (url) => {\n+    await four(url);\n+    const before = await listOf(url);\n+    await clearDone(url);\n+    assert.equal((await clearDone(url)).status, 204); // nothing left to clear\n+    assert.equal((await undo(url)).status, 204);\n+    assert.deepEqual(await listOf(url), before);\n+  });\n+});\n+\n+test('undo-clear persists across restart and ids stay unique afterwards', async () => {\n+  const file = path.join(tmp, 'undo5', 'todos.json');\n+  const created = await withServer(file, async (url) => {\n+    const ts = await four(url);\n+    await clearDone(url);\n+    await undo(url);\n+    return ts;\n+  });\n+  await withServer(file, async (url) => {\n+    assert.deepEqual((await listOf(url)).map((t) => t.title), ['a1', 'd1', 'a2', 'd2']);\n+    const next = await addTodo(url, 'after');\n+    assert.ok(created.every((t) => next.id > t.id));\n+  });\n+});\n+\n+test('undo-clear keeps todos added after the clear', async () => {\n+  await withServer(path.join(tmp, 'undo6', 'todos.json'), async (url) => {\n+    const ts = await four(url);\n+    await clearDone(url);\n+    const added = await addTodo(url, 'new');\n+    await undo(url);\n+    const list = await listOf(url);\n+    assert.deepEqual(list.map((t) => t.title), ['a1', 'd1', 'a2', 'd2', 'new']);\n+    assert.equal(list.find((t) => t.title === 'd1').id, ts[1].id);\n+    assert.equal(list.find((t) => t.title === 'new').id, added.id);\n+  });\n+});\n+\n+test('UI: Undo clear shows the removed count, POSTs, restores the list, then hides', async () => {\n+  await withServer(path.join(tmp, 'ui7', 'todos.json'), async (url) => {\n+    await addTodo(url, 'act');\n+    await addTodo(url, 'fin', true);\n+    const page = await openPage(url);\n+    assert.equal(page.els.undo.hidden, true);\n+    await page.click(page.els.clear);\n+    assert.equal(page.els.undo.hidden, false);\n+    assert.match(page.els.undo.textContent, /\\(1\\)/);\n+    assert.deepEqual(page.titles(), ['act']);\n+    page.calls.length = 0;\n+    await page.click(page.els.undo);\n+    assert.ok(page.calls.includes('POST'));\n+    assert.deepEqual(page.titles(), ['act', 'fin']);\n+    assert.equal(page.els.undo.hidden, true);\n+  });\n+});\n+\n+test('UI: any other change hides the undo offer', async () => {\n+  await withServer(path.join(tmp, 'ui8', 'todos.json'), async (url) => {\n+    await addTodo(url, 'act');\n+    await addTodo(url, 'fin', true);\n+    const page = await openPage(url);\n+    await page.click(page.els.clear);\n+    assert.equal(page.els.undo.hidden, false);\n+    await page.click(page.item('act')); // toggle\n+    assert.equal(page.els.undo.hidden, true);\n+  });\n+});\n",
      "stats": [
        [
          "16",
          "0",
          "public/index.html"
        ],
        [
          "16",
          "2",
          "server.js"
        ],
        [
          "109",
          "1",
          "test.js"
        ]
      ]
    },
    {
      "id": "fc9c650e56af28fe9ffbd9e278fc290387a9e7d8",
      "parent": "6f5605bff529d79516c6db1201086f3ee9e2d0bd",
      "subject": "refactor: tidy route guards and rendering",
      "diff": "diff --git a/public/index.html b/public/index.html\nindex 6bd8d96..fef73d9 100644\n--- a/public/index.html\n+++ b/public/index.html\n@@ -29,7 +29,7 @@\n         const label = document.createElement('span');\n         label.textContent = t.title;\n         li.appendChild(label);\n-        if (t.done) li.className = 'done';\n+        if (!t.done) li.className = 'done';\n         li.onclick = async () => {\n           await fetch('/api/todos/' + t.id, { method: 'PATCH' });\n           load();\ndiff --git a/server.js b/server.js\nindex 8e308cd..7175d3e 100644\n--- a/server.js\n+++ b/server.js\n@@ -78,15 +78,15 @@ function createServer({ dataFile = DATA_FILE } = {}) {\n       if (m && (req.method === 'PATCH' || req.method === 'DELETE')) {\n         if (!/^\\d+$/.test(m[1])) return send(res, 400, { error: 'invalid id' });\n         const idx = todos.findIndex((t) => t.id === Number(m[1]));\n-        if (idx === -1) return send(res, 404, { error: 'not found' });\n+        if (idx === -1 && req.method === 'PATCH') return send(res, 404, { error: 'not found' });\n         if (req.method === 'DELETE') {\n           todos.splice(idx, 1);\n           save();\n           res.writeHead(204);\n           return res.end();\n         }\n-        todos[idx].done = !todos[idx].done;\n         save();\n+        todos[idx].done = !todos[idx].done;\n         return send(res, 200, todos[idx]);\n       }\n       send(res, 404, { error: 'not found' });\n",
      "stats": [
        [
          "1",
          "1",
          "public/index.html"
        ],
        [
          "2",
          "2",
          "server.js"
        ]
      ]
    }
  ],
  "passed": 30
};
