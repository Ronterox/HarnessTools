-- Headless test of the concept docs' language server (lua/aic/lsp.lua) and the instant hover, through real
-- LSP requests on an attached buffer. Run from aic/nvim:
--   nvim --headless -u NONE -l tests/lsp.lua
-- No model is called: config.options.bin is a stub. The real bin/aic runs only for `touch` (no model).
local plugin_dir = vim.fn.fnamemodify(debug.getinfo(1, 'S').source:sub(2), ':p:h:h')
vim.opt.rtp:prepend(plugin_dir)
vim.o.swapfile = false
vim.o.shadafile = 'NONE'
vim.o.columns, vim.o.lines = 160, 50
vim.cmd('filetype plugin on')
vim.cmd.runtime('plugin/aic.lua')

local api = vim.api
local aic_dir = vim.fn.fnamemodify(plugin_dir, ':h')
local flask_app = vim.fn.fnamemodify(aic_dir, ':h') .. '/docs/aic-concepts/flask/app'

local failures = 0
local function ok(cond, msg)
  if cond then
    io.stdout:write('ok   - ' .. msg .. '\n')
  else
    failures = failures + 1
    io.stdout:write('FAIL - ' .. msg .. '\n')
  end
end
local function eq(got, want, msg)
  local same = vim.deep_equal(got, want)
  ok(same, same and msg
    or (msg .. ' (want ' .. vim.inspect(want, { newline = ' ', indent = '' }) .. ', got '
      .. vim.inspect(got, { newline = ' ', indent = '' }) .. ')'))
end
local function wait(ms, fn)
  return vim.wait(ms, fn, 10)
end
local function write(path, text)
  vim.fn.mkdir(vim.fn.fnamemodify(path, ':h'), 'p')
  local f = assert(io.open(path, 'wb'))
  f:write(text)
  f:close()
end
local function read(path)
  local f = io.open(path, 'rb')
  if not f then
    return nil
  end
  local s = f:read('*a')
  f:close()
  return s
end
local function ms_since(t)
  return (vim.uv.hrtime() - t) / 1e6
end
-- one section failing (an error, not an assertion) must not hide the others
local function section(name, fn)
  io.stdout:write('# ' .. name .. '\n')
  local good, err = xpcall(fn, debug.traceback)
  ok(good, name .. ': ran to the end' .. (good and '' or ('\n' .. tostring(err))))
end

-- no tmux call may reach a live server: not the one we may run in ($TMUX), not the default one
vim.env.TMUX, vim.env.TMUX_PANE = nil, nil
vim.env.TMUX_TMPDIR = vim.fn.tempname()
vim.env.XDG_STATE_HOME = vim.fn.tempname()
vim.env.XDG_CACHE_HOME = vim.fn.tempname()
vim.env.XDG_CONFIG_HOME = vim.fn.tempname()
vim.fn.mkdir(vim.env.TMUX_TMPDIR, 'p', 448)

local notes = {}
vim.notify = function(msg)
  table.insert(notes, msg)
end

---------------------------------------------------------------------------
-- the project: a copy of the flask demo (with its compiled index), plus small docs of known content
local root = vim.fn.resolve(vim.fn.tempname())
assert(vim.uv.fs_stat(flask_app .. '/.aic/concepts/flask.index.json'), 'demo with an index not found: ' .. flask_app)
assert(vim.system({ 'cp', '-r', flask_app, root }):wait().code == 0)
local function git(...)
  return vim.system({ 'git', '-c', 'user.name=t', '-c', 'user.email=t@t', ... }, { cwd = root, text = true }):wait()
end

local src = {}
for i = 1, 40 do
  src[i] = '# line ' .. i
end
write(root .. '/src/auth.py', table.concat(src, '\n') .. '\n')
write(root .. '/src/test_auth.py', table.concat(src, '\n') .. '\n')
write(root .. '/src/zebra_only_in_git.txt', 'z\n')

local SHOP = {
  'shop',                                              -- 1
  '    sign_up // create é😀 account @LIMIT',           -- 2
  '        check_password // at least 8 chars',        -- 3
  '            { username, password }',                -- 4
  '    log_in',                                        -- 5
  '        check_password',                            -- 6
  '        limit_failures // 5 per @WINDOW, then 429', -- 7
  '    not_built @LIMIT',                              -- 8
  '    notes // uses @LIMIT and @LIMIT and @db.path',  -- 9
  '        { id, title }',                             -- 10
  '    exporté😀_all // ünï',                           -- 11
  'settings',                                          -- 12
  '    { LIMIT: 5, $WINDOW: 600 }',                    -- 13
  '    { db.path: /tmp/x.db }',                        -- 14
}
write(root .. '/.aic/docs/shop.aic', table.concat(SHOP, '\n') .. '\n')

local function sym(id, file, name, s, e, test, what)
  return { id = id, file = file, symbol = name, start = s, ['end'] = e, kind = 'def', test = test or false,
    what = what or ('does ' .. name) }
end
local SYMS = {
  sym('src/auth.py:register', 'src/auth.py', 'register', 1, 5),
  sym('src/auth.py:check', 'src/auth.py', 'check', 7, 12),
  sym('src/auth.py:login', 'src/auth.py', 'login', 14, 20),
  sym('src/auth.py:limit', 'src/auth.py', 'limit', 22, 25),
  sym('src/auth.py:orphan', 'src/auth.py', 'orphan', 27, 30, false, 'Unused helper'),
  sym('src/test_auth.py:t1', 'src/test_auth.py', 't1', 3, 4, true),
  sym('src/test_auth.py:t2', 'src/test_auth.py', 't2', 9, 10, true),
  sym('src/test_auth.py:orphan_test', 'src/test_auth.py', 'orphan_test', 15, 16, true),
}
local by_id = {}
for _, s in ipairs(SYMS) do
  by_id[s.id] = s
end
local function entry(key, line, status, code, tests, message)
  local spans = {}
  for _, id in ipairs(code) do
    local s = by_id[id]
    table.insert(spans, { id = id, file = s.file, symbol = s.symbol, start = s.start, ['end'] = s['end'] })
  end
  return { key = key, parent_key = key:match('^(.*)/[^/]+$') or vim.NIL, line = line, text = vim.trim(SHOP[line]),
    note = '', status = status, message = message or '', code = code, tests = tests, spans = spans }
end
local R, C, L, F = 'src/auth.py:register', 'src/auth.py:check', 'src/auth.py:login', 'src/auth.py:limit'
local T1, T2 = 'src/test_auth.py:t1', 'src/test_auth.py:t2'
write(root .. '/.aic/concepts/shop.index.json', vim.json.encode({
  concepts = {
    entry('shop', 1, 'ok', { R, C, L, F }, { T1, T2 }),
    entry('shop/sign_up', 2, 'ok', { R, C }, { T1 }),
    entry('shop/sign_up/check_password', 3, 'ok', { C }, { T1, T2, 'src/test_auth.py:ghost' }),
    entry('shop/log_in', 5, 'mismatch', { L, F, C }, { T2 }, 'the limit is 3, not 5'),
    entry('shop/log_in/check_password', 6, 'ok', { C }, { T2 }),
    entry('shop/log_in/limit_failures', 7, 'ok', { F }, {}),
    entry('shop/notes', 9, 'to-build', {}, {}),
  },
  symbols = SYMS,
}))

-- a doc with no index, and one whose index has fields missing
write(root .. '/.aic/docs/noidx.aic', 'alpha\n    beta @LIM\n    beta_two\nsettings\n    { LIM: 1 }\n')
write(root .. '/.aic/docs/broken.aic', 'a\n    b\n    c\nsettings\n    { LIM: 1 }\n')
write(root .. '/.aic/concepts/broken.index.json', vim.json.encode({
  concepts = { vim.empty_dict(), { key = 'a' }, { text = 'b' }, { key = 'a/c', code = { 'nope', 's' }, tests = { 'x' },
    spans = { vim.empty_dict() } } },
  symbols = { vim.empty_dict(), { id = 's' } },
}))
git('init', '-q')
git('add', '-A')
git('commit', '-qm', 'init')

-- the stub CLI: every call logged; `hover` is slow and answers from a file
local bin_dir = vim.fn.resolve(vim.fn.tempname())
local bin, log = bin_dir .. '/fake-aic', bin_dir .. '/aic.log'
write(bin, ([[#!/bin/sh
echo "$*" >> '%s'
case "$1" in
  status) printf '{"root":"%s","session_id":"S1","dir":".aic/sessions/S1","worker":{"session_id":"S1","state":"idle","pane":null},"hold":false,"compiling":false,"watching":true}\n' ;;
  watch) cat >/dev/null ;;
  hover) sleep 0.6; if [ -f '%s/hover.json' ]; then cat '%s/hover.json'; else echo 'aic: boom' >&2; exit 1; fi ;;
  docs|prompts|sessions) echo '[]' ;;
  *) echo "ok $1" ;;
esac
]]):format(log, root, bin_dir, bin_dir))
vim.fn.setfperm(bin, 'rwxr-xr-x')
vim.fn.mkdir(root .. '/.aic/sessions/S1', 'p')

---------------------------------------------------------------------------
vim.cmd.cd(root)
local aic = require('aic')
aic.setup({ bin = bin, aigource = '/bin/false' })
local explore = require('aic.explore')
local doc_mod = require('aic.doc')

-- subprocesses started from lsp.lua (the only one allowed: `git ... ls-files`)
local spawned = {}
do
  local system, fsystem, flist = vim.system, vim.fn.system, vim.fn.systemlist
  local function note(cmd)
    if debug.traceback():find('aic/lsp%.lua') then
      table.insert(spawned, type(cmd) == 'table' and table.concat(cmd, ' ') or tostring(cmd))
    end
  end
  vim.system = function(cmd, ...)
    note(cmd)
    return system(cmd, ...)
  end
  vim.fn.system = function(cmd, ...)
    note(cmd)
    return fsystem(cmd, ...)
  end
  vim.fn.systemlist = function(cmd, ...)
    note(cmd)
    return flist(cmd, ...)
  end
end

local function aic_client(buf)
  return vim.lsp.get_clients({ bufnr = buf or 0, name = 'aic' })[1]
end
local function open_doc(name)
  vim.cmd.edit(root .. '/.aic/docs/' .. name .. '.aic')
  local buf = api.nvim_get_current_buf()
  wait(3000, function()
    local c = aic_client(buf)
    return c ~= nil and c.initialized
  end)
  return buf, aic_client(buf)
end
local function set_lines(buf, lines)
  api.nvim_buf_set_lines(buf, 0, -1, false, lines)
end

local req_errors, slow = {}, {}
-- request `method` on `buf`; -> result
local function request(buf, method, params)
  local t = vim.uv.hrtime()
  local res, err = vim.lsp.buf_request_sync(buf, method, params, 5000)
  local took = ms_since(t)
  local client = aic_client(buf)
  local r = res and client and res[client.id]
  if not r then
    table.insert(req_errors, method .. ': no response ' .. tostring(err))
    return nil
  end
  local e = r.err or r.error
  if e then
    table.insert(req_errors, method .. ': ' .. vim.inspect(e))
  end
  if took > 200 then
    table.insert(slow, ('%s: %.0f ms'):format(method, took))
  end
  return r.result
end

-- position in the client's encoding of byte column `col` (0-based) of 1-based line `l`
local function pos(buf, l, col)
  local line = api.nvim_buf_get_lines(buf, l - 1, l, false)[1]
  return { line = l - 1, character = vim.str_utfindex(line, aic_client(buf).offset_encoding, col, false) }
end
local function byte_of(buf, p)
  local line = api.nvim_buf_get_lines(buf, p.line, p.line + 1, false)[1]
  return vim.str_byteindex(line, aic_client(buf).offset_encoding, p.character, false)
end
-- byte column just after the first plain `needle` in line `l` (else its end)
local function after(buf, l, needle)
  local line = api.nvim_buf_get_lines(buf, l - 1, l, false)[1]
  if not needle then
    return #line
  end
  local _, e = line:find(needle, 1, true)
  return assert(e, needle .. ' not in line ' .. l)
end
local function tdp(buf, l, col, extra)
  return vim.tbl_extend('force', { textDocument = { uri = vim.uri_from_bufnr(buf) }, position = pos(buf, l, col) },
    extra or {})
end

local function complete(buf, l, col)
  local r = request(buf, 'textDocument/completion', tdp(buf, l, col, { context = { triggerKind = 1 } }))
  return r and (r.items or r) or {}
end
-- the items in the order a client shows them
local function shown(items)
  local out = vim.list_extend({}, items)
  local at = {}
  for i, it in ipairs(out) do
    at[it] = i
  end
  table.sort(out, function(a, b)
    local x, y = a.sortText or a.label, b.sortText or b.label
    if x ~= y then
      return x < y
    end
    return at[a] < at[b]
  end)
  return out
end
local function new_text(it)
  return it.textEdit and it.textEdit.newText or it.insertText or it.label
end
local function find_item(items, fn)
  for _, it in ipairs(items) do
    if fn(it) then
      return it
    end
  end
end
local function docstring(it)
  local d = it.documentation
  return type(d) == 'table' and d.value or d
end
local function texts(items)
  return vim.tbl_map(new_text, items)
end

local function refs(buf, l, col)
  local r = request(buf, 'textDocument/references', tdp(buf, l, col, { context = { includeDeclaration = true } }))
  return vim.tbl_map(function(x)
    return { file = vim.uri_to_fname(x.uri):sub(#root + 2), line = x.range.start.line + 1,
      char = x.range.start.character }
  end, r or {})
end
local function places(list)
  return vim.tbl_map(function(x)
    return x.file .. ':' .. x.line
  end, list)
end
local function unique(list)
  local seen = {}
  for _, x in ipairs(list) do
    local k = x.file .. ':' .. x.line .. ':' .. x.char
    if seen[k] then
      return false
    end
    seen[k] = true
  end
  return true
end

local function actions(buf, l1, l2)
  l2 = l2 or l1
  local r = request(buf, 'textDocument/codeAction', { textDocument = { uri = vim.uri_from_bufnr(buf) },
    range = { start = pos(buf, l1, 0), ['end'] = pos(buf, l2, l1 == l2 and 0 or after(buf, l2)) },
    context = { diagnostics = {} } })
  return vim.tbl_map(function(a)
    return a.title
  end, r or {})
end
local function has(list, plain)
  return find_item(list, function(x)
    return x:find(plain, 1, true) ~= nil
  end) ~= nil
end

local function check_diags(buf)
  return vim.tbl_filter(function(d)
    return d.source == 'aic check'
  end, vim.diagnostic.get(buf))
end

---------------------------------------------------------------------------
local shop, client

section('attach', function()
  vim.cmd.edit(root .. '/.aic/docs/shop.aic')
  shop = api.nvim_get_current_buf()
  eq(#vim.lsp.get_clients({ bufnr = shop, name = 'aic' }), 0, 'opening a doc does not wait for the server (scheduled)')
  wait(3000, function()
    local c = aic_client(shop)
    return c ~= nil and c.initialized
  end)
  client = aic_client(shop)
  ok(client ~= nil, 'the aic server attaches to a concept doc')
  ok(wait(1500, function()
    return require('aic.state').root == root
  end), 'aic is active in the project')
  eq(client.config.root_dir, root, 'its root is the project')
  local caps = client.server_capabilities
  local trig = vim.list_extend({}, (caps.completionProvider or {}).triggerCharacters or {})
  table.sort(trig)
  eq(trig, { '.', '/', '@' }, 'completion triggers: @ / .')
  ok(caps.referencesProvider and caps.codeActionProvider and caps.documentSymbolProvider, 'advertises references, '
    .. 'code actions, document symbols')
  for _, c in ipairs({ 'hoverProvider', 'definitionProvider', 'renameProvider', 'documentFormattingProvider' }) do
    ok(not caps[c], 'does not advertise ' .. c)
  end
  vim.wait(400)
  eq(check_diags(shop), {}, 'a doc with nothing wrong has no check diagnostics')
end)

---------------------------------------------------------------------------
section('completion: @word', function()
  local anchors = require('aic.anchors')
  local lines = vim.list_extend({}, SHOP)
  lines[15] = '    é😀 @'
  lines[16] = '    other // ünï😀 see @src/a'
  lines[17] = '    third @LI'
  set_lines(shop, lines)

  local items = shown(complete(shop, 15, after(shop, 15)))
  local first = {}
  for i = 1, 3 do
    first[i] = items[i] and new_text(items[i])
  end
  table.sort(first)
  eq(first, { '@LIMIT', '@WINDOW', '@db.path' }, '@ in a name line: the settings names come first')
  local limit = find_item(items, function(it)
    return new_text(it) == '@LIMIT'
  end)
  eq(limit and limit.detail, '5', 'a setting: detail is its value')
  local win = find_item(items, function(it)
    return new_text(it) == '@WINDOW'
  end)
  eq(win and win.detail, '600', 'a $NAME setting is offered as @NAME with its value')
  local all, missing = texts(items), {}
  vim.api.nvim_win_set_cursor(0, { 15, after(shop, 15) })
  for _, c in ipairs(anchors.omnifunc(0, '@')) do
    if not vim.tbl_contains(all, c.word) then
      table.insert(missing, c.word)
    end
  end
  eq(missing, {}, 'everything anchors.omnifunc offers is there')
  local bad = {}
  for _, it in ipairs(items) do
    local e = it.textEdit and (it.textEdit.range or it.textEdit.replace)
    if not (e and e.start.line == 14 and e['end'].line == 14 and byte_of(shop, e.start) == after(shop, 15) - 1
        and byte_of(shop, e['end']) == after(shop, 15) and vim.startswith(it.filterText or it.label, '@')
        and vim.startswith(new_text(it), '@')) then
      table.insert(bad, it)
    end
  end
  eq({ #items > 0, bad[1] }, { true }, 'textEdit replaces from the @ (after non-ASCII text); filterText starts with @')

  items = complete(shop, 16, after(shop, 16))
  local path = find_item(items, function(it)
    return new_text(it) == '@src/auth.py'
  end)
  ok(path ~= nil, '@word in a note: project files are offered')
  if path then
    local e = path.textEdit.range or path.textEdit.replace
    eq({ byte_of(shop, e.start), byte_of(shop, e['end']) },
      { after(shop, 16) - #'@src/a', after(shop, 16) }, 'its textEdit covers exactly the @word (non-ASCII note)')
    local before = api.nvim_buf_get_lines(shop, 15, 16, false)[1]
    vim.lsp.util.apply_text_edits({ { range = e, newText = new_text(path) } }, shop, client.offset_encoding)
    eq(api.nvim_buf_get_lines(shop, 15, 16, false)[1], before:sub(1, -(#'@src/a' + 1)) .. '@src/auth.py',
      'applying it gives the line with the path')
  end

  items = complete(shop, 17, after(shop, 17))
  eq(shown(items)[1] and new_text(shown(items)[1]), '@LIMIT', '@LI: the setting first')
  -- the cursor in the middle of a word: only what is before it is replaced or more, never text before the @
  items = complete(shop, 17, after(shop, 17, '@L'))
  local it = find_item(items, function(x)
    return new_text(x) == '@LIMIT'
  end)
  local e = it and (it.textEdit.range or it.textEdit.replace)
  eq(e and byte_of(shop, e.start), after(shop, 17, '@L') - 2, 'mid-word: the edit starts at the @')
  set_lines(shop, SHOP)
end)

---------------------------------------------------------------------------
section('completion does not wait on git', function()
  local real = vim.fn.exepath('git')
  local slow_dir = vim.fn.resolve(vim.fn.tempname())
  write(slow_dir .. '/git', ('#!/bin/sh\nfor a in "$@"; do [ "$a" = ls-files ] && { echo x >> %s/calls; sleep 1; break; }; '
    .. 'done\nexec %s "$@"\n'):format(slow_dir, real))
  vim.fn.setfperm(slow_dir .. '/git', 'rwxr-xr-x')
  local path = vim.env.PATH
  vim.env.PATH = slow_dir .. ':' .. path
  set_lines(shop, { 'shop', '    a @zebra' })
  require('aic.anchors').forget_paths()
  local got, ticks = nil, 0
  local timer = assert(vim.uv.new_timer())
  timer:start(50, 50, function()
    ticks = ticks + 1
  end)
  local t = vim.uv.hrtime()
  client:request('textDocument/completion', tdp(shop, 2, after(shop, 2), { context = { triggerKind = 1 } }),
    function(err, result)
      got = { err = err, result = result, at = ms_since(t) }
    end, shop)
  local returned = ms_since(t)
  wait(4000, function()
    return got ~= nil
  end)
  timer:stop()
  timer:close()
  vim.env.PATH = path
  ok(returned < 200, ('the request returns at once while git takes 1 s (%.0f ms)'):format(returned))
  ok(got ~= nil and got.err == nil, 'it is answered')
  ok(got and got.at >= 800, ('the reply waits for git (%.0f ms)'):format(got and got.at or -1))
  ok(ticks >= 10, 'the event loop runs meanwhile (' .. ticks .. ' ticks)')
  local items = got and got.result and (got.result.items or got.result) or {}
  ok(find_item(items, function(it)
    return new_text(it) == '@src/zebra_only_in_git.txt'
  end) ~= nil, 'and it has the files')
  ok(read(slow_dir .. '/calls') ~= nil, '(the slow git was the one used)')
  require('aic.anchors').forget_paths()
  set_lines(shop, SHOP)
end)

---------------------------------------------------------------------------
section('completion: { } fields', function()
  local lines = vim.list_extend({}, SHOP)
  table.insert(lines, 11, '        { zz_current, ')
  set_lines(shop, lines)
  local items = complete(shop, 11, after(shop, 11))
  local got = texts(items)
  table.sort(got)
  for _, f in ipairs({ 'username', 'password', 'id', 'title' }) do
    ok(vim.tbl_contains(got, f), 'field offered: ' .. f)
  end
  local odd = vim.tbl_filter(function(w)
    return w:find('[:@{}]') ~= nil or w == '5' or w == '600' or w == '/tmp/x.db' or w == 'sign_up' or w == 'orphan'
      or w == 'zz_current'
  end, got)
  eq(odd, {}, 'names only: no values, no concept or symbol names, nothing only this line has')
  set_lines(shop, SHOP)
end)

---------------------------------------------------------------------------
section('completion: a name', function()
  local lines = vim.list_extend({}, SHOP)
  table.insert(lines, 12, '        ')
  table.insert(lines, 13, '    or')
  set_lines(shop, lines)
  for _, at in ipairs({ { 12, 'an empty indented line' }, { 13, 'a word after the indentation' } }) do
    local items = complete(shop, at[1], after(shop, at[1]))
    local orphan = find_item(items, function(it)
      return it.detail == 'src/auth.py:orphan'
    end)
    ok(orphan ~= nil, at[2] .. ': the uncovered symbol is offered (detail = id)')
    eq(orphan and docstring(orphan), 'Unused helper', at[2] .. ': documentation is what it does')
    local wrong = vim.tbl_filter(function(it)
      return it.detail == C or it.detail == R or it.detail == L or it.detail == F
        or it.detail == 'src/test_auth.py:orphan_test' or vim.startswith(new_text(it), '@')
    end, items)
    eq(wrong, {}, at[2] .. ': no covered symbol, no test, no @ item')
    local cp = vim.tbl_filter(function(it)
      return new_text(it) == 'check_password'
    end, items)
    eq(#cp, 1, at[2] .. ': each concept name once')
    ok(cp[1] and tostring(cp[1].detail):find('check_password', 1, true) ~= nil, at[2] .. ': its detail is a path')
    ok(has(texts(items), 'limit_failures'), at[2] .. ': the doc\'s other concept names are there')
  end
  set_lines(shop, SHOP)
end)

---------------------------------------------------------------------------
section('completion: nothing elsewhere', function()
  local lines = vim.list_extend({}, SHOP)
  vim.list_extend(lines, {
    '    a_name // some no',     -- 15
    '    a_name ',               -- 16
    '    a_name aft',            -- 17
    '        // a note line wo', -- 18
    '    x // é😀 ',              -- 19
    '    mail me@example',       -- 20
  })
  set_lines(shop, lines)
  for l, what in pairs({ [15] = 'a note', [16] = 'after the name (a space)', [17] = 'a second word after the name',
    [18] = 'a // line', [19] = 'a note after non-ASCII text' }) do
    eq(texts(complete(shop, l, after(shop, l))), {}, 'empty in ' .. what)
  end
  local at = texts(complete(shop, 20, after(shop, 20)))
  eq(vim.tbl_filter(function(w)
    return vim.startswith(w, '@')
  end, at), {}, 'me@example is not an @word')
  set_lines(shop, SHOP)
end)

---------------------------------------------------------------------------
section('references', function()
  local r = refs(shop, 3, after(shop, 3, 'check'))
  eq(places(r), { 'src/auth.py:7', 'src/test_auth.py:3', 'src/test_auth.py:9', '.aic/docs/shop.aic:6' },
    'a concept: code spans, then tests, then the other doc lines with its name')
  r = refs(shop, 2, after(shop, 2, 'sign'))
  eq(places(r), { 'src/auth.py:1', 'src/auth.py:7', 'src/test_auth.py:3', 'src/test_auth.py:9' },
    'a parent: two code spans, the tests of its whole branch (as `aic touch`)')

  local want = { '.aic/docs/shop.aic:13', '.aic/docs/shop.aic:2', '.aic/docs/shop.aic:8', '.aic/docs/shop.aic:9' }
  for _, at in ipairs({ { 8, '@LI', '@NAME outside a note' }, { 2, '@LI', '@NAME in a note after non-ASCII' },
    { 13, '{ LI', 'the settings key' } }) do
    r = refs(shop, at[1], after(shop, at[1], at[2]))
    eq(places(r)[1], '.aic/docs/shop.aic:13', at[3] .. ': the settings line first')
    local got = places(r)
    table.sort(got)
    got = vim.fn.uniq(got)
    local sorted = vim.list_extend({}, want)
    table.sort(sorted)
    eq(got, sorted, at[3] .. ': the settings line and every line using it')
    ok(unique(r), at[3] .. ': no location twice')
  end
  r = refs(shop, 9, after(shop, 9, '@db.pa'))
  eq(places(r), { '.aic/docs/shop.aic:14', '.aic/docs/shop.aic:9' }, 'a dotted setting')
  r = refs(shop, 7, after(shop, 7, '@WIN'))
  eq(places(r), { '.aic/docs/shop.aic:13', '.aic/docs/shop.aic:7' }, 'a $NAME setting')
  -- positions come back in the client's encoding
  r = refs(shop, 2, after(shop, 2, '@LI'))
  local own = find_item(r, function(x)
    return x.line == 2
  end)
  if own and own.char > 0 then
    eq(byte_of(shop, { line = 1, character = own.char }), after(shop, 2, 'account '),
      'the column of a use after non-ASCII text is right')
  end
end)

---------------------------------------------------------------------------
section('code actions', function()
  local got = { build = {}, expand = {}, tests = {} }
  local fix, submit = require('aic.fix'), require('aic.submit')
  local saved = { aic.build, aic.expand, fix.expand, explore.tests, submit.build }
  aic.build = function(o)
    table.insert(got.build, vim.deepcopy(o))
  end
  aic.expand = function(args, quick)
    table.insert(got.expand, { args = args, quick = quick })
  end
  fix.expand = function(o)
    table.insert(got.expand, { args = o.args, quick = o.quick })
  end
  explore.tests = function(arg)
    table.insert(got.tests, { arg = arg })
  end

  local n0 = #(read(log) or '')
  local titles = actions(shop, 3)
  ok(has(titles, 'Build check_password (code: 1, tests: 2, shares code with: 2)'),
    'build title with counts: ' .. vim.inspect(titles, { newline = ' ', indent = '' }))
  ok(has(titles, 'Expand check_password from its code (asks the model)'), 'expand title')
  ok(has(titles, 'Show the tests that reach check_password (2)'), 'tests title')
  eq(#titles, 3, 'three actions')
  titles = actions(shop, 2)
  ok(has(titles, 'Build sign_up (code: 2, tests: 2, shares code with: 2)'),
    'a parent: ancestors and descendants are not "shared": ' .. vim.inspect(titles, { newline = ' ', indent = '' }))
  titles = actions(shop, 7)
  eq({ #titles, has(titles, 'Expand limit_failures'), has(titles, 'Show the tests') }, { 2, true, false },
    'no tests: no "show the tests"')
  titles = actions(shop, 9)
  eq({ has(titles, 'Build notes'), has(titles, 'Expand'), has(titles, 'Show the tests') }, { true, false, false },
    'a concept with no code: build only')
  titles = actions(shop, 8)
  ok(has(titles, 'Build not_built') and has(titles, '(not compiled yet)'), 'not in the index: (not compiled yet)')
  eq({ #titles, has(titles, 'Expand') }, { 1, false }, 'and no expand')
  titles = actions(shop, 4)
  ok(has(titles, 'Build check_password (code: 1, tests: 2'), 'a { } line: its parent concept')
  titles = actions(shop, 3, 6)
  ok(has(titles, 'Build'), 'a range of concepts: build')
  ok(not has(titles, 'Expand'), 'a range of concepts: no expand')
  vim.wait(300)
  eq(got, { build = {}, expand = {}, tests = {} }, 'asking for the actions runs nothing')
  eq((read(log) or ''):sub(n0 + 1), '', 'and calls no CLI')

  -- pick through Neovim's own vim.lsp.buf.code_action
  local select = vim.ui.select
  local function pick(l1, l2, plain)
    local picked = false
    vim.ui.select = function(items, opts, cb)
      for i, it in ipairs(items) do
        local title = opts.format_item and opts.format_item(it) or (it.action or it).title
        if title:find(plain, 1, true) then
          picked = true
          return cb(it, i)
        end
      end
      cb(nil)
    end
    api.nvim_set_current_buf(shop)
    api.nvim_win_set_cursor(0, { l1, after(shop, l1) - 1 })
    vim.lsp.buf.code_action(l2 and { range = { start = { l1, 0 }, ['end'] = { l2, after(shop, l2) - 1 } } } or nil)
    wait(2000, function()
      return picked
    end)
    vim.wait(150)
    vim.ui.select = select
    return picked
  end
  local function reset()
    got.build, got.expand, got.tests = {}, {}, {}
  end

  ok(pick(3, nil, 'Build check_password'), 'picking build')
  eq(#got.build, 1, 'build runs once')
  local b = got.build[1] or {}
  eq({ b.range, b.line1, b.line2, not not b.bang, not not b.now }, { 2, 3, 3, false, false },
    'the build gets the concept\'s line range and no bang')
  eq({ #got.expand, #got.tests }, { 0, 0 }, 'and nothing else')
  reset()
  ok(pick(3, 6, 'Build'), 'picking build on a selection')
  b = got.build[1] or {}
  eq({ b.range, b.line1, b.line2, not not b.bang }, { 2, 3, 6, false }, 'it gets the selected lines, no bang')
  reset()
  ok(pick(3, nil, 'Expand check_password'), 'picking expand')
  eq(#got.expand, 1, 'the :Aic expand path runs once')
  local x = got.expand[1] or {}
  ok(not x.quick, 'with its preview (not the quick insert)')
  ok(x.args == nil or x.args == '' or x.args == 'check_password' or x.args == 'shop/sign_up/check_password',
    'for that concept: ' .. tostring(x.args))
  reset()
  ok(pick(3, nil, 'Show the tests'), 'picking the tests')
  eq(#got.tests, 1, 'explore.tests runs once')
  local a = got.tests[1] and got.tests[1].arg
  ok(a == nil or a == '' or a == 'check_password' or a == 'shop/sign_up/check_password', 'for that concept: '
    .. tostring(a))
  eq({ #got.build, #got.expand }, { 0, 0 }, 'and nothing else')
  -- not compiled since a change that gives it another key: by the key it has now
  reset()
  set_lines(shop, vim.list_extend(vim.list_extend(vim.list_slice(SHOP, 1, 2), { '        check_password' }), vim.list_slice(SHOP, 3)))
  ok(pick(4, nil, 'Show the tests'), 'picking the tests, its key changed since the compile')
  eq((got.tests[1] or {}).arg, 'shop/sign_up/check_password#2', 'for the concept on the line')
  set_lines(shop, SHOP)
  vim.bo[shop].modified = false
  aic.build, aic.expand, fix.expand, explore.tests, submit.build = unpack(saved)
end)

---------------------------------------------------------------------------
section('document symbols', function()
  local r = request(shop, 'textDocument/documentSymbol', { textDocument = { uri = vim.uri_from_bufnr(shop) } }) or {}
  local function names(list)
    return vim.tbl_map(function(s)
      return s.name
    end, list or {})
  end
  eq(names(r), { 'shop', 'settings' }, 'top level')
  local kids = (r[1] or {}).children or {}
  eq(names(kids), { 'sign_up', 'log_in', 'not_built', 'notes', 'exporté😀_all' }, 'children')
  local su = kids[1] or {}
  eq(names(su.children), { 'check_password' }, 'grandchildren')
  local cp = (su.children or {})[1] or {}
  local shape = (cp.children or {})[1] or {}
  eq(shape.kind, vim.lsp.protocol.SymbolKind.Struct, 'a { } line is a Struct')
  eq({ su.detail, (kids[2] or {}).detail, (kids[4] or {}).detail }, { 'ok', 'mismatch', 'to-build' },
    'detail is the status')
  local function full(s)
    return s.range and { s.range.start.line + 1, s.range['end'].character == 0 and s.range['end'].line
      or s.range['end'].line + 1 }
  end
  eq(full(su), { 2, 4 }, 'range is the whole branch')
  eq(full(r[1]), { 1, 11 }, 'range of the root')
  local function sel(s)
    local q = s.selectionRange
    local line = api.nvim_buf_get_lines(shop, q.start.line, q.start.line + 1, false)[1]
    return line:sub(byte_of(shop, q.start) + 1, byte_of(shop, q['end']))
  end
  eq(su.selectionRange and sel(su), 'sign_up', 'selectionRange is the name')
  eq(kids[5] and sel(kids[5]), 'exporté😀_all', 'selectionRange of a non-ASCII name')
  local outside = {}
  local function walk(list)
    for _, s in ipairs(list or {}) do
      local a, b, q = s.range.start, s.range['end'], s.selectionRange
      if q.start.line < a.line or q['end'].line > b.line or (q['end'].line == b.line and q['end'].character > b.character)
      then
        table.insert(outside, s.name)
      end
      walk(s.children)
    end
  end
  walk(r)
  eq(outside, {}, 'every selectionRange is inside its range')
end)

---------------------------------------------------------------------------
section('checks', function()
  -- a known diagnostic first, so that "none" afterwards means the new text was checked
  local function checked(lines, want)
    set_lines(shop, { 'poison', '    { open' })
    wait(2000, function()
      local d = check_diags(shop)
      return #d == 1 and d[1].lnum == 1
    end)
    set_lines(shop, lines)
    wait(2000, function()
      local d = check_diags(shop)
      if #want == 0 then
        return #d == 0
      end
      return #d == #want and d[1].lnum ~= 1
    end)
    vim.wait(250)
    return check_diags(shop)
  end
  local function lnums(d)
    local out = vim.tbl_map(function(x)
      return x.lnum + 1
    end, d)
    table.sort(out)
    return out
  end
  local function fires(name, lines, at, mention)
    local d = checked(lines, { at })
    local good = #d == 1 and vim.tbl_contains(type(at) == 'table' and at or { at }, d[1].lnum + 1)
    ok(good, name .. (good and '' or (': diagnostics on lines ' .. vim.inspect(lnums(d), { newline = ' ', indent = '' }))))
    if d[1] then
      eq({ d[1].severity, d[1].source }, { vim.diagnostic.severity.WARN, 'aic check' }, name .. ': WARN, aic check')
      if mention then
        local other = mention[d[1].lnum + 1] or ''
        ok(d[1].message:find(other, 1, true) ~= nil, name .. ': names the other line (' .. d[1].message .. ')')
      end
    end
  end
  local function quiet(name, lines)
    local d = checked(lines, {})
    eq(vim.tbl_map(function(x)
      return (x.lnum + 1) .. ' ' .. x.message
    end, d), {}, name)
  end

  local ok_tail = { 'settings', '    { KNOWN: 1 }' }
  local function doc(...)
    return vim.list_extend({ ... }, ok_tail)
  end
  fires('the same name twice under one parent', doc('app', '    one', '        dup', '        two', '        dup'), { 3, 5 },
    { [3] = '5', [5] = '3' })
  quiet('the same name under two parents', doc('app', '    one', '        dup', '    two', '        dup'))
  quiet('two { } lines alike', doc('app', '    { a }', '    { a }'))
  fires('unknown @NAME', doc('app', '    uses @NOPE'), 2)
  fires('unknown @NAME after non-ASCII', doc('app', '    é😀 @NOPE'), 2)
  fires('unknown @NAME in a { } line', doc('app', '    { a: @NOPE }'), 2)
  quiet('unknown @NAME in a note', doc('app', '    one // ask @NOPE', '        // and @NOPE'))
  quiet('a settings key, an anchor, punctuation, a URL in a note',
    doc('app', '    uses @KNOWN, @KNOWN. @src/auth.py:3 @src/ @diff (@KNOWN)', '    two // http://x/y @NOPE'))
  quiet('a mail address', doc('app', '    mail me@example.org'))
  fires('a dedent to no open level', doc('app', '        deep', '    shallow'), 3)
  quiet('a dedent to an open level', doc('app', '    a', '        b', '    c'))
  fires('tabs and spaces mixed', { 'app', '    a', '\tb' }, { 2, 3 })
  quiet('tabs only', { 'app', '\ta', '\t\tb' })
  fires('{ with no }', doc('app', '    { a, b'), 2)
  fires('{ around a closed { }', doc('app', '    { a, { b }'), 2)
  quiet('{ } inside { }', doc('app', '    { a, { b }, { c } }'))
  quiet('{ with }', doc('app', '    { a, b }', '    x // a { in a note'))

  -- the real doc of the demo: nothing
  local flask, fc = open_doc('flask')
  ok(fc ~= nil, 'attached to the demo\'s doc')
  local first = api.nvim_buf_get_lines(flask, 0, -1, false)
  set_lines(flask, { 'poison', '    { open' })
  ok(wait(2000, function()
    return #check_diags(flask) == 1
  end), 'its checks run')
  set_lines(flask, first)
  wait(2000, function()
    return #check_diags(flask) == 0
  end)
  eq(vim.tbl_map(function(x)
    return (x.lnum + 1) .. ' ' .. x.message
  end, check_diags(flask)), {}, 'no check fires on docs/aic-concepts/flask/app/.aic/docs/flask.aic')
  vim.bo[flask].modified = false

  -- checks on didOpen: a doc that is wrong on disk
  write(root .. '/.aic/docs/onopen.aic', 'app\n    { open\n')
  local b = open_doc('onopen')
  ok(wait(2000, function()
    return #check_diags(b) == 1
  end), 'checks run on didOpen')

  -- compile diagnostics stay
  api.nvim_set_current_buf(shop)
  set_lines(shop, SHOP)
  write(root .. '/.aic/concepts/diagnostics.shop.json', vim.json.encode({ doc = 'shop', compiled_at = 7, summary = 's',
    items = { { kind = 'mismatch', severity = 'error', file = 'doc', line = 5, spec_line = 5, message = 'compile says' } } }))
  require('aic.state').refresh()
  local function compiled()
    return vim.tbl_map(function(d)
      return (d.lnum + 1) .. ' ' .. d.message
    end, vim.diagnostic.get(shop, { namespace = doc_mod.ns }))
  end
  ok(wait(3000, function()
    return #compiled() == 1
  end), 'the compile diagnostic is there')
  local before = compiled()
  local bad = vim.list_extend({}, SHOP)
  bad[9] = '    notes @NOPE'
  set_lines(shop, bad)
  ok(wait(2000, function()
    return #check_diags(shop) == 1
  end), 'a check fires beside it')
  eq(compiled(), before, 'the compile diagnostic is untouched by a failing check')
  set_lines(shop, SHOP)
  wait(2000, function()
    return #check_diags(shop) == 0
  end)
  eq(compiled(), before, 'and by a passing one')
  vim.bo[shop].modified = false
end)

---------------------------------------------------------------------------
local function all_requests(buf)
  for l = 1, api.nvim_buf_line_count(buf) do
    local len = after(buf, l)
    for _, col in ipairs({ 0, math.floor(len / 2), len }) do
      while col > 0 and col < len and api.nvim_buf_get_lines(buf, l - 1, l, false)[1]:byte(col + 1) >= 128 do
        col = col - 1
      end
      complete(buf, l, col)
      refs(buf, l, col)
    end
    actions(buf, l)
  end
  request(buf, 'textDocument/documentSymbol', { textDocument = { uri = vim.uri_from_bufnr(buf) } })
end

section('a doc with no index', function()
  local buf = open_doc('noidx')
  local n = #req_errors
  all_requests(buf)
  eq(vim.list_slice(req_errors, n + 1), {}, 'every request at every line answers without an error')
  eq(new_text(shown(complete(buf, 2, after(buf, 2, '@L')))[1] or {}), '@LIM', '@ completion offers the setting')
  ok(has(texts(complete(buf, 3, 4)), 'beta'), 'name completion offers the doc\'s names')
  local t = actions(buf, 2)
  ok(has(t, 'Build beta') and has(t, '(not compiled yet)'), 'code action: (not compiled yet)')
  eq(places(refs(buf, 2, after(buf, 2, '@L'))), { '.aic/docs/noidx.aic:5', '.aic/docs/noidx.aic:2' },
    'references of a setting')
  local s = request(buf, 'textDocument/documentSymbol', { textDocument = { uri = vim.uri_from_bufnr(buf) } })
  eq(s and #s, 2, 'symbols')
end)

section('an index with fields missing', function()
  local buf = open_doc('broken')
  local n = #req_errors
  all_requests(buf)
  eq(vim.list_slice(req_errors, n + 1), {}, 'every request at every line answers without an error')
  ok(has(actions(buf, 1), 'Build a'), 'still offers build')
  eq(#(request(buf, 'textDocument/documentSymbol', { textDocument = { uri = vim.uri_from_bufnr(buf) } }) or {}), 2,
    'still gives the tree')
end)

---------------------------------------------------------------------------
section('explore.impact and entry', function()
  local idx = assert(explore.index(root, 'shop'), 'explore.index')
  local nodes = explore.tree(SHOP)
  eq(nodes[3].text, vim.trim(SHOP[3]), 'tree nodes carry the trimmed line')
  eq((explore.entry(idx, nodes[3]) or {}).key, 'shop/sign_up/check_password', 'entry: same key')
  eq((explore.entry(idx, { key = 'moved/limit_failures', text = vim.trim(SHOP[7]) }) or {}).key,
    'shop/log_in/limit_failures', 'entry: else the only one with that line')
  local twice = { concepts = { { key = 'a/x', text = 'x' }, { key = 'b/x', text = 'x' } } }
  eq(explore.entry(twice, { key = 'c/x', text = 'x' }), nil, 'entry: two alike: none')

  -- and the CLI finds its tests by that key (another check_password now has the one of the last compile)
  local flask_doc = root .. '/.aic/docs/flask.aic'
  local saved = read(flask_doc)
  local function tests_of(key)
    local r = vim.system({ aic_dir .. '/bin/aic', 'tests', '--json', '--doc', 'flask', key }, { cwd = root, text = true,
      env = { CLAUDECODE = '', AIC_ROLE = '' } }):wait()
    local good, t = pcall(vim.json.decode, r.stdout)
    return good and #(t.tests or {}) or r.stderr
  end
  local n_tests = tests_of('notes_app/sign_up/check_password')
  write(flask_doc, (saved:gsub('\n(        check_password) // at least', '\n%1\n%1 // at least', 1)))
  eq({ n_tests ~= 0, tests_of('notes_app/sign_up/check_password'), tests_of('notes_app/sign_up/check_password#2') },
    { true, 0, n_tests }, '`aic tests` with the key it has now, before a compile')
  write(flask_doc, saved)

  local fidx = assert(explore.index(root, 'flask'))
  local fnodes = explore.tree(vim.split(read(root .. '/.aic/docs/flask.aic'), '\n'))
  local by_key = {}
  for _, n in ipairs(fnodes) do
    by_key[n.key] = n
  end
  for _, key in ipairs({ 'notes_app', 'notes_app/start_up', 'notes_app/sign_up', 'notes_app/sign_up/check_password',
    'notes_app/log_in', 'notes_app/log_in/check_password', 'notes_app/session', 'notes_app/notes',
    'notes_app/notes/check_form', 'notes_app/share/share_note', 'notes_app/api', 'notes_app/api/create_note',
    'notes_app/errors/error_page', 'notes_app/data/note' }) do
    local r = vim.system({ aic_dir .. '/bin/aic', 'touch', '--json', '--doc', 'flask', key }, { cwd = root, text = true,
      env = { CLAUDECODE = '', AIC_ROLE = '' } }):wait()
    local good, touch = pcall(vim.json.decode, r.stdout)
    if not (r.code == 0 and good) then
      ok(false, 'aic touch ' .. key .. ': ' .. (r.stderr or ''))
    else
      local want = vim.tbl_map(function(s)
        return s.key
      end, touch.shared)
      local got = vim.tbl_map(function(s)
        return s.key
      end, explore.impact(fidx, assert(explore.entry(fidx, assert(by_key[key], key)), key)).shared)
      table.sort(want)
      table.sort(got)
      eq(got, want, 'shared as `aic touch --json`: ' .. key .. ' (' .. #want .. ')')
    end
  end
  local imp = explore.impact(idx, explore.entry(idx, nodes[3]))
  eq({ #imp.code, #imp.tests }, { 1, 2 }, 'ids the index lacks are dropped')
  eq((imp.tests[1] or {}).id, T1, 'code and tests are symbols')
end)

---------------------------------------------------------------------------
section('hover (K)', function()
  local buf = open_doc('shop')
  set_lines(buf, SHOP)
  vim.bo[buf].modified = false
  local function floats()
    return vim.tbl_filter(function(w)
      return api.nvim_win_get_config(w).relative ~= ''
    end, api.nvim_list_wins())
  end
  local function close()
    for _, w in ipairs(floats()) do
      api.nvim_win_close(w, true)
    end
    vim.wait(50)
  end
  local function text(w)
    return table.concat(api.nvim_buf_get_lines(api.nvim_win_get_buf(w), 0, -1, false), '\n')
  end
  local graph = {}
  for i = 1, 6 do
    graph[i] = 'CLI-GRAPH-LINE ' .. i
  end
  -- compile messages come from the diagnostics file, as `aic hover` takes them
  write(root .. '/.aic/concepts/diagnostics.shop.json', vim.json.encode({ doc = 'shop', compiled_at = 8, summary = 's',
    items = { { kind = 'mismatch', severity = 'error', file = 'doc', line = 5, message = 'the limit is 3, not 5' } } }))
  -- the CLI's answer: what the index gives, then more (its graph)
  local touch = { 'code:' }
  for i = 1, 12 do
    touch[#touch + 1] = '  CLI-TOUCH ' .. i
  end
  write(bin_dir .. '/hover.json', vim.json.encode({ concept = { key = 'shop/log_in', status = 'mismatch',
    messages = { 'the limit is 3, not 5' } }, touch = table.concat(touch, '\n'), graph = table.concat(graph, '\n') }))

  close()
  api.nvim_set_current_buf(buf)
  api.nvim_win_set_cursor(0, { 5, 6 })
  local t = vim.uv.hrtime()
  explore.hover()
  local took, w = ms_since(t), floats()[1]
  ok(w ~= nil and took < 150, ('the float is there at once (%.0f ms), before the CLI answers'):format(took))
  if not w then
    return
  end
  local first, h = text(w), api.nvim_win_get_height(w)
  for _, part in ipairs({ 'shop/log_in', 'mismatch', 'the limit is 3, not 5', 'code:', 'shares code with:', 'tests:' }) do
    ok(first:find(part, 1, true) ~= nil, 'instant hover has: ' .. part)
  end
  local closed = false
  local au = api.nvim_create_autocmd('WinClosed', { pattern = tostring(w), callback = function()
    closed = true
  end })
  ok(wait(3000, function()
    return api.nvim_win_is_valid(w) and text(w):find('CLI-GRAPH-LINE 6', 1, true) ~= nil
  end), 'the CLI\'s text replaces it')
  eq({ closed, floats() }, { false, { w } }, 'in the same window: not closed, no second one')
  ok(api.nvim_win_is_valid(w) and api.nvim_win_get_height(w) >= h, 'it only grows')
  eq(api.nvim_get_current_buf(), buf, 'the cursor stays in the doc')
  pcall(api.nvim_del_autocmd, au)

  close()
  api.nvim_win_set_cursor(0, { 5, 6 })
  explore.hover()
  explore.hover()
  w = floats()[1]
  eq(api.nvim_get_current_win(), w, 'a second K enters it')
  first = text(w)
  vim.wait(1200)
  ok(api.nvim_win_is_valid(w) and text(w) == first, 'entered: the CLI\'s answer leaves it alone')
  close()

  os.remove(bin_dir .. '/hover.json')
  api.nvim_set_current_buf(buf)
  api.nvim_win_set_cursor(0, { 5, 6 })
  explore.hover()
  w = floats()[1]
  first = w and text(w)
  vim.wait(1200)
  ok(w ~= nil and api.nvim_win_is_valid(w) and text(w) == first, 'the CLI fails: the instant part stays')
  close()

  -- the instant part reads as `aic hover` itself: up to the tests (which need the readers engine), line by line
  local f = open_doc('flask')
  for _, key in ipairs({ 'notes_app/sign_up/check_password', 'notes_app/log_in/limit_failures',
    'notes_app/notes', 'notes_app/api/create_note', 'notes_app/start_up' }) do
    local r = vim.system({ aic_dir .. '/bin/aic', 'hover', '--json', '--color', 'always', '--doc=flask', '--', key },
      { cwd = root, text = true, env = { CLAUDECODE = '', AIC_ROLE = '' } }):wait()
    local good, h = pcall(vim.json.decode, r.stdout, { luanil = { object = true, array = true } })
    local node = find_item(explore.tree(api.nvim_buf_get_lines(f, 0, -1, false)), function(n)
      return n.key == key
    end)
    api.nvim_set_current_buf(f)
    api.nvim_win_set_cursor(0, { node.line, node.indent })
    explore.hover()
    w = floats()[1]
    local function head(lines)
      local out = {}
      for _, l in ipairs(lines) do
        if l == 'tests:' then
          break
        end
        out[#out + 1] = (l == '' or l:find('^─')) and '---' or l
      end
      return out
    end
    if good and r.code == 0 and w then
      eq(head(vim.split(text(w), '\n')), head((explore.hover_lines(h))), 'instant hover reads as the CLI\'s: ' .. key)
    else
      ok(false, 'instant hover against the CLI: ' .. key .. ' ' .. tostring(r.stderr))
    end
    close()
  end
end)

---------------------------------------------------------------------------
-- a second client with lsp-zero's kind of on_attach
local function dummy(buf)
  local id = vim.lsp.start({ name = 'other', root_dir = root, cmd = function()
    local closing = false
    return {
      request = function(method, _, cb)
        cb(nil, method == 'initialize' and { capabilities = {} } or vim.NIL)
        return true, 1
      end,
      notify = function()
        return true
      end,
      is_closing = function()
        return closing
      end,
      terminate = function()
        closing = true
      end,
    }
  end }, { bufnr = buf })
  wait(2000, function()
    local c = vim.lsp.get_client_by_id(id)
    return c ~= nil and c.initialized
  end)
  vim.wait(150)
end
local function map(buf, lhs)
  return api.nvim_buf_call(buf, function()
    local m = vim.fn.maparg(lhs, 'n', false, true)
    return m.buffer == 1 and m or {}
  end)
end

section('keys', function()
  local zero = api.nvim_create_augroup('fake_lsp_zero', { clear = true })
  local ran = 0
  api.nvim_create_autocmd('LspAttach', { group = zero, callback = function(a)
    ran = ran + 1
    for _, lhs in ipairs({ 'gd', 'K', 'gr', 'gl', 'gt' }) do
      vim.keymap.set('n', lhs, '<Nop>', { buffer = a.buf, desc = 'zero ' .. lhs })
    end
  end })
  local function ours(buf, when)
    ok(tostring(map(buf, 'gd').desc):find('aic', 1, true) == 1, when .. ': gd is aic\'s')
    ok(tostring(map(buf, 'K').desc):find('aic', 1, true) == 1, when .. ': K is aic\'s')
    ok(tostring(map(buf, 'gt').desc):find('aic', 1, true) == 1, when .. ': gt is aic\'s')
    local gr = map(buf, 'gr')
    ok(gr.callback ~= nil and tostring(gr.desc):find('zero', 1, true) == nil and gr.nowait == 1,
      when .. ': gr is aic\'s, nowait')
    eq(map(buf, '<F4>'), {}, when .. ': <F4> is not mapped by aic')
  end
  -- aic's client attaching while the other on_attach is registered
  write(root .. '/.aic/docs/keys.aic', 'app\n    a\n')
  local k = open_doc('keys')
  vim.wait(150)
  ok(ran > 0, '(the other on_attach ran)')
  ours(k, 'aic attaches under it')
  -- another client attaching later
  local buf = open_doc('shop')
  local before = ran
  dummy(buf)
  ok(ran > before, '(another client attached)')
  ours(buf, 'another client attaches later')

  -- a buffer that is not a concept doc: left to the other one
  vim.cmd.edit(root .. '/src/auth.py')
  local code = api.nvim_get_current_buf()
  dummy(code)
  eq(map(code, 'gr').desc, 'zero gr', 'gr is only mapped in concept docs')
  eq(map(code, 'gd').desc, 'zero gd', 'gd too')

  -- the server comes back after the buffer is read again, and the keys stay aic's
  api.nvim_set_current_buf(buf)
  set_lines(buf, SHOP)
  vim.cmd('silent! noautocmd write!') -- (no compile, not even the stub's)
  for _, cmd in ipairs({ 'edit', 'edit!', 'bdelete | edit ' .. vim.fn.fnameescape(api.nvim_buf_get_name(buf)) }) do
    vim.cmd(cmd)
    buf = api.nvim_get_current_buf()
    wait(2000, function()
      local c = aic_client(buf)
      return c ~= nil and c.initialized
    end)
    vim.wait(200)
    local how = ':' .. cmd:match('^%S+')
    ok(aic_client(buf) ~= nil, 'the server is attached after ' .. how)
    ours(buf, 'after ' .. how)
    eq(#actions(buf, 3), 3, 'and answers after ' .. how)
    set_lines(buf, { 'poison', '    { open' })
    ok(wait(2000, function()
      return #check_diags(buf) == 1
    end), 'and checks after ' .. how)
    set_lines(buf, SHOP)
    wait(2000, function()
      return #check_diags(buf) == 0
    end)
    vim.bo[buf].modified = false
  end

  -- gr: a picker, a jump in this window
  api.nvim_set_current_buf(buf)
  set_lines(buf, SHOP)
  vim.bo[buf].modified = false
  vim.cmd('silent! only | silent! tabonly')
  api.nvim_win_set_cursor(0, { 3, 12 })
  vim.fn.setqflist({}, 'f')
  local select, offered = vim.ui.select, nil
  vim.ui.select = function(items, opts, cb)
    offered = {}
    for i, it in ipairs(items) do
      offered[i] = opts.format_item and opts.format_item(it) or tostring(it)
    end
    for i, s in ipairs(offered) do
      if s:find('auth.py', 1, true) and not s:find('test_auth', 1, true) then
        return cb(items[i], i)
      end
    end
    cb(nil)
  end
  api.nvim_feedkeys('gr', 'xt', false)
  wait(2000, function()
    return api.nvim_buf_get_name(0):match('src/auth%.py$') ~= nil
  end)
  vim.ui.select = select
  eq(offered and #offered, 4, 'gr offers the four references in a picker')
  eq({ api.nvim_buf_get_name(0):sub(#root + 2), api.nvim_win_get_cursor(0)[1] }, { 'src/auth.py', 7 },
    'and jumps to the pick')
  local normal = vim.tbl_filter(function(w)
    return api.nvim_win_get_config(w).relative == ''
  end, api.nvim_list_wins())
  eq({ #api.nvim_list_tabpages(), #normal }, { 1, 1 }, 'one tab, one non-floating window')
  eq({ #vim.fn.getqflist(), #vim.fn.getloclist(0) }, { 0, 0 }, 'no quickfix or location list')
  api.nvim_feedkeys(vim.keycode('<C-o>'), 'xt', false)
  eq({ api.nvim_get_current_buf(), api.nvim_win_get_cursor(0)[1] }, { buf, 3 }, '<C-o> comes back (jumplist)')

  -- keymaps = false
  aic.setup({ bin = bin, aigource = '/bin/false', keymaps = false })
  api.nvim_del_augroup_by_id(zero)
  write(root .. '/.aic/docs/nokeys.aic', 'app\n')
  local nk = open_doc('nokeys')
  dummy(nk)
  eq(map(nk, 'gr'), {}, 'keymaps = false: no gr')
  aic.setup({ bin = bin, aigource = '/bin/false' })
end)

---------------------------------------------------------------------------
section('lsp = false', function()
  aic.setup({ bin = bin, aigource = '/bin/false', lsp = false })
  write(root .. '/.aic/docs/off.aic', 'app\n    { open\n')
  vim.cmd.edit(root .. '/.aic/docs/off.aic')
  local buf = api.nvim_get_current_buf()
  vim.wait(600)
  eq(#vim.lsp.get_clients({ bufnr = buf, name = 'aic' }), 0, 'no server attaches')
  eq(vim.diagnostic.get(buf), {}, 'and nothing is checked')
  ok(vim.b[buf].aic_doc and map(buf, 'gd').desc ~= nil, 'the rest of the doc setup is there')
  aic.setup({ bin = bin, aigource = '/bin/false' })
end)

---------------------------------------------------------------------------
section('overall', function()
  eq(req_errors, {}, 'no LSP request returned an error')
  eq(slow, {}, 'no LSP request took over 200 ms')
  eq(vim.tbl_filter(function(c)
    return not (c:find('^git ') and c:find(' ls%-files '))
  end, spawned), {}, 'lsp.lua started no subprocess but git ls-files')
  local calls = read(log) or ''
  local model = vim.tbl_filter(function(l)
    return l:match('^compile') or l:match('^expand') or l:match('^find') or l:match('^ask') or l:match('^fix')
      or l:match('^concepts') or l:match('^init') or l:match('^submit') or l:match('^render')
  end, vim.split(calls, '\n'))
  eq(model, {}, 'no model-calling or sending command ran')
  eq(vim.tbl_filter(function(m)
    return tostring(m):find('lsp', 1, true) ~= nil or tostring(m):find('Error', 1, true) ~= nil
  end, notes), {}, 'no error was notified')
  eq(vim.v.errmsg, '', 'v:errmsg is empty')
end)

vim.cmd('silent! %bwipeout!')
for _, c in ipairs(vim.lsp.get_clients()) do
  c:stop(true)
end
for _, d in ipairs({ root, bin_dir, vim.env.TMUX_TMPDIR }) do
  vim.fn.delete(d, 'rf')
end
io.stdout:write(failures == 0 and 'all passed\n' or (failures .. ' failed\n'))
os.exit(failures == 0 and 0 or 1)
