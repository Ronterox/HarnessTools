-- Headless test of what the AI did in a turn (lua/aic/turn.lua): marks, diagnostics, decisions, the picker.
-- Run from aic/nvim:
--   nvim --headless -u NONE -l tests/turn.lua
-- No model is called and nothing is sent: config.options.bin is a stub. The last section runs the real bin/aic for
-- `turn` and `review` (no model) on a trace written here.
local plugin_dir = vim.fn.fnamemodify(debug.getinfo(1, 'S').source:sub(2), ':p:h:h')
vim.opt.rtp:prepend(plugin_dir)
vim.o.swapfile = false
vim.o.shadafile = 'NONE'
vim.o.columns, vim.o.lines = 160, 50
vim.cmd('filetype plugin on')
vim.cmd.runtime('plugin/aic.lua')

local api = vim.api
local failures = 0
local function ok(cond, msg)
  if not cond then
    failures = failures + 1
  end
  io.stdout:write((cond and 'ok   - ' or 'FAIL - ') .. msg .. '\n')
end
local function flat(v)
  return vim.inspect(v, { newline = ' ', indent = '' })
end
local function eq(got, want, msg)
  local same = vim.deep_equal(got, want)
  ok(same, same and msg or (msg .. ' (want ' .. flat(want) .. ', got ' .. flat(got) .. ')'))
end
local function wait(fn, ms)
  return vim.wait(ms or 4000, fn, 10)
end
local function write(path, text, mode)
  vim.fn.mkdir(vim.fn.fnamemodify(path, ':h'), 'p')
  local f = assert(io.open(path, mode or 'wb'))
  f:write(text)
  f:close()
end
local function read(path)
  local f = io.open(path, 'rb')
  local s = f and f:read('*a') or ''
  if f then
    f:close()
  end
  return s
end
local function section(name, fn)
  io.stdout:write('# ' .. name .. '\n')
  local good, err = xpcall(fn, debug.traceback)
  ok(good, name .. ': ran to the end' .. (good and '' or ('\n' .. tostring(err))))
end

-- no tmux call may reach a live server, no state of the user's is touched
vim.env.TMUX, vim.env.TMUX_PANE = nil, nil
for _, v in ipairs({ 'TMUX_TMPDIR', 'XDG_STATE_HOME', 'XDG_CACHE_HOME', 'XDG_CONFIG_HOME' }) do
  vim.env[v] = vim.fn.tempname()
end
vim.fn.mkdir(vim.env.TMUX_TMPDIR, 'p', 448)

local notes = {}
vim.notify = function(msg)
  table.insert(notes, msg)
end
-- what the user types and picks: `typed` answers vim.ui.input, `picks` (functions item -> bool) vim.ui.select
local typed, asked, picks, shown = nil, {}, {}, {}
vim.ui.input = function(o, cb)
  table.insert(asked, o.prompt)
  cb(typed)
end
vim.ui.select = function(items, o, cb)
  local rows = vim.tbl_map(o.format_item or tostring, items)
  table.insert(shown, { prompt = o.prompt, rows = rows })
  local want = table.remove(picks, 1)
  for i, row in ipairs(rows) do
    if want and row:find(want, 1, true) then
      return cb(items[i], i)
    end
  end
  cb(nil)
end

---------------------------------------------------------------------------
local root = vim.fn.resolve(vim.fn.tempname())
local dir = root .. '/.aic/sessions/S1'
local DOC = { 'app', '    log_in // lock after 5', '        count_failures', '    notes', '        share', '    export' }
local function code_file(n)
  local out = {}
  for i = 1, n do
    out[i] = 'line_' .. i
  end
  return table.concat(out, '\n') .. '\n'
end
write(root .. '/.aic/docs/app.aic', table.concat(DOC, '\n') .. '\n')
write(root .. '/auth.js', code_file(40))
write(root .. '/util.js', code_file(20))
write(root .. '/plain.js', code_file(5))
local function trace(ev, file)
  write(dir .. '/' .. (file or 'trace.jsonl'), vim.json.encode(ev) .. '\n', 'ab')
end
local ts = os.time() - 100
local function edit(id, file, start, lines, more)
  ts = ts + 1
  return vim.tbl_extend('force', { id = id, seq = ts, ts = ts, done = ts, kind = 'tool', turn = 1, tool = 'Edit', file = file,
    hunks = { { start = start, count = #lines, lines = lines } } }, more or {})
end
trace({ id = 'p1', seq = 1, ts = ts, kind = 'prompt', turn = 1, text = 'Lock the login' })
trace(edit('t-1', 'auth.js', 3, { '-old', '+line_3', '+line_4' }))

local bin_dir = vim.fn.resolve(vim.fn.tempname())
local bin, log = bin_dir .. '/fake-aic', bin_dir .. '/aic.log'
local real = vim.fn.fnamemodify(plugin_dir, ':h') .. '/bin/aic'
write(bin, ([[#!/bin/sh
cd '%s'
echo "$*" >> '%s'
D='%s'
# --wait: while $D/ask.<session> (or ask.start) is there, its JSON line once per text, then on; SIGTERM: 143, but
# with $D/typing.<session> it was typing already and finishes
waits() {
  last=
  trap 'if [ ! -f "$D/typing.$1" ]; then exit 143; fi' TERM
  while [ -f "$D/ask.$1" ]; do
    now=$(cat "$D/ask.$1" 2>/dev/null)
    if [ -n "$now" ] && [ "$now" != "$last" ]; then echo "$now"; last=$now; fi
    if [ -f "$D/end.$1" ]; then rm -f "$D/end.$1"; echo "aic: written for session $1, which is not running: nothing was sent" >&2; exit 1; fi
    sleep 0.05
  done
}
if [ -f "$D/real" ]; then case "$1" in turn|review) cd '%s'; exec '%s' "$@" ;; esac; fi
case "$1" in
  status) cat "$D/status.json" ;;
  watch) cat >/dev/null ;;
  turn) if [ -f "$D/busy" ]; then touch "$D/overlap"; fi; touch "$D/busy"; f="$D/turns.json"; if [ "$3" != --all ]; then f="$D/turn.$3.json"; fi
    cp "$f" "$D/answer.$$"; if [ -f "$D/slow" ]; then sleep 0.5; fi; rm -f "$D/busy"; cat "$D/answer.$$" ;;
  review) if [ "$2" = back ]; then cat "$D/back.json"; elif [ "$3" = --in-scope ]; then cat "$D/bulk.$5.json"; else echo 'accepted app/log_in of turn 7'; fi ;;
  ask) case "$*" in
      *--dry-run*) if [ -f "$D/slowdry" ]; then sleep 0.5; fi; if [ -f "$D/dryfail" ]; then echo 'aic: turn 7 did not touch it' >&2; exit 1; fi; cat "$D/dry.json" ;;
      *) echo '{"new":false,"turn":7,"session_id":"F","model":"m","context_tokens":9,"answer":"Because **5** is safe."}' ;;
    esac ;;
  submit) try="$D/try.$$.json"; cat > "$try"; cp "$try" "$D/try.json"; to=$(sed 's/.*"receipt".*"sid": *"\([^"]*\)".*/\1/' "$try")
    if [ -f "$D/dead.$to" ]; then echo "aic: written for session $to, which is not running: nothing was sent" >&2; exit 1; fi
    if [ -f "$D/diff" ] && [ "$to" != S1 ]; then echo 'aic: this goes by what another session was last sent of app: attach the session it is for and render it again' >&2; exit 1; fi
    if [ -f "$D/refuse" ]; then echo 'aic: the worker is typing' >&2; exit 1; fi
    waits "$to"
    body=$(sed 's/.*"body": *"\([^"]*\)".*/\1/' "$try"); mv "$try" "$D/sent.json"; echo "$body" >> "$D/bodies"
    if [ -f "$D/warn" ]; then w=$(cat "$D/warn"); fi; echo "{$w\"message\":\"submitted to %%9: queued\",\"session_id\":\"$to\",\"title\":\"title of $to\"}" ;;
  show) if [ -f "$D/show" ]; then cat "$D/show"; fi ;;
  start) waits start; if [ -f "$D/start.json" ]; then cat "$D/start.json"; else echo 'aic: tmux not found on PATH' >&2; exit 1; fi ;;
  sessions) cat "$D/sessions.json" ;;
  *) echo "ok $1" ;;
esac
]]):format(root, log, bin_dir, root, real))
vim.fn.setfperm(bin, 'rwxr-xr-x')
local function status(sid)
  write(bin_dir .. '/status.json', vim.json.encode({ root = root, session_id = sid, dir = '.aic/sessions/' .. sid,
    worker = { session_id = sid, state = 'busy', pane = '%9' }, hold = false, compiling = false, watching = true }))
end
status('S1')

local function e(event, file, a, b, unit, scope, more)
  return vim.tbl_extend('force', { event = event, file = file, start = a, ['end'] = b, unit = unit, added = b - a + 1,
    removed = 1, scope = scope or vim.NIL, agent = vim.NIL }, more or {})
end
local function entry(what, scope, edits, more)
  return vim.tbl_extend('force', { added = 12, removed = 3, scope = scope or vim.NIL, review = 'pending', by = { 'worker' },
    edits = edits }, what, more or {})
end
local function concept(key, line)
  return { doc = 'app', key = key, line = line }
end
local function turn(concepts, uncovered, more)
  return vim.tbl_extend('force', { turn = 7, running = true, prompt = 'Lock the login',
    scope = { keys = { 'app/log_in' }, units = 2 }, concepts = concepts, uncovered = uncovered, notes = {} }, more or {})
end
-- what `aic turn` says: of turn `n`, else (--all) of S1 and the sessions `more` ({ session_id, title, ... }: their turns)
local function answer(t, n, more)
  if n then
    return write(bin_dir .. '/turn.' .. n .. '.json', vim.json.encode(t))
  end
  t = vim.tbl_extend('force', { session_id = 'S1', title = 'Lock the login', attached = true }, t)
  write(bin_dir .. '/turns.json', vim.json.encode({ turns = vim.list_extend({ t }, more or {}) }))
end
local LOGIN = entry(concept('app/log_in', 2), 'in', { e('t-1', 'auth.js', 3, 4, 'auth.js:login', 'in'),
  e('t-2', 'auth.js', 8, 9, 'auth.js:login', 'in') })
local HELPER = entry({ unit = 'util.js:helper', new = true, test = false }, 'outside',
  { e('t-3', 'util.js', 5, 7, 'util.js:helper', 'outside') }, { added = 3, removed = 1, by = { 'executor: Fix rate limit' } })
local FULL = turn({ LOGIN,
  entry(concept('app/log_in/count_failures', 3), 'near', { e('t-1', 'auth.js', 12, 12, 'auth.js:count', 'near') }),
  entry(concept('app/notes', 4), 'outside', { e('t-4', 'auth.js', 20, 22, 'auth.js:notes', 'outside') }),
  entry(concept('app/notes/share', 5), nil, { e('t-5', 'auth.js', 30, 30, 'auth.js:share') }),
  entry(concept('app/export', 6), 'in', { e('t-6', 'auth.js', 35, 35, 'auth.js:export', 'in') }, { review = 'accepted' }) },
  { HELPER }, { notes = { 'some edits were only seen after a Bash call', 'app changed since its last compile' } })
answer(FULL)

local function calls(pat)
  return vim.tbl_filter(function(l) return l:find(pat) ~= nil end, vim.split(read(log), '\n'))
end
local ns
-- { line = 'the mark', ... } and { line = highlight }
local function marks(buf)
  local text, hl = {}, {}
  for _, m in ipairs(api.nvim_buf_get_extmarks(buf, ns, 0, -1, { details = true })) do
    local v = m[4].virt_text
    if v then
      text[m[2] + 1] = vim.trim(table.concat(vim.tbl_map(function(c) return c[1] end, v)))
      hl[m[2] + 1] = v[1][2]
    end
  end
  return text, hl
end
local function diags(buf)
  return vim.diagnostic.get(buf, { namespace = ns })
end
local function single(when)
  local n = vim.tbl_filter(function(w) return api.nvim_win_get_config(w).relative == '' end, api.nvim_list_wins())
  ok(#n == 1 and #api.nvim_list_tabpages() == 1, when .. ': one tab, one window')
end
-- code actions of line `l1`..`l2`, through the clients attached to `buf`: { title, run }
local function actions(buf, l1, l2)
  local res = vim.lsp.buf_request_sync(buf, 'textDocument/codeAction', { textDocument = { uri = vim.uri_from_bufnr(buf) },
    range = { start = { line = l1 - 1, character = 0 }, ['end'] = { line = (l2 or l1) - 1, character = 1 } },
    context = { diagnostics = {} } }, 3000) or {}
  local out = {}
  for id, r in pairs(res) do
    for _, a in ipairs(r.result or {}) do
      table.insert(out, { title = a.title, run = function()
        vim.lsp.get_client_by_id(id):exec_cmd(a.command, { bufnr = buf })
      end })
    end
  end
  return out
end
local function titles(list)
  return vim.tbl_map(function(a) return a.title end, list)
end
local function do_action(buf, line, title)
  for _, a in ipairs(actions(buf, line)) do
    if a.title:find(title, 1, true) then
      return a.run()
    end
  end
  error('no action ' .. title)
end

local attached = {} -- LspAttach events: buffer -> client names
api.nvim_create_autocmd('LspAttach', { callback = function(a)
  attached[a.buf] = attached[a.buf] or {}
  table.insert(attached[a.buf], vim.lsp.get_client_by_id(a.data.client_id).name)
end })

local aic = require('aic')
aic.setup({ bin = bin, aigource = '/bin/false' })
local state, mod, st = require('aic.state'), require('aic.turn'), require('aic.status')
ns = api.nvim_create_namespace('aic_turn')
local docbuf, authbuf, utilbuf

---------------------------------------------------------------------------
section('only when something shows it', function()
  vim.cmd.edit(root .. '/plain.js')
  ok(wait(function() return state.dir ~= nil end), 'the session is found')
  vim.wait(700)
  eq(calls('^turn'), {}, 'a project file the AI did not edit: `aic turn` is not run')
  eq(mod.words, '', 'and the statusline says nothing of it')
end)

section('marks on the concept doc', function()
  vim.cmd.edit(root .. '/.aic/docs/app.aic')
  docbuf = api.nvim_get_current_buf()
  local tick = api.nvim_buf_get_changedtick(docbuf)
  ok(wait(function() return next((marks(docbuf))) ~= nil end), 'opening the doc shows the last turn')
  local text, hl = marks(docbuf)
  eq(text, { [2] = '+12 -3', [3] = '+12 -3 near', [4] = '+12 -3 outside', [5] = "+12 -3 ? can't tell", [6] = '+12 -3 ✓' },
    'each touched concept, its scope in words, a tick when accepted')
  eq(hl, { [2] = 'AicTurnIn', [3] = 'AicTurnNear', [4] = 'AicTurnOutside', [5] = 'AicTurnUnsure', [6] = 'AicTurnIn' },
    'and in colour')
  eq(#vim.tbl_filter(function(m) return m[4].virt_text_pos ~= 'eol' end,
    api.nvim_buf_get_extmarks(docbuf, ns, 0, -1, { details = true })), 0, 'at the end of the line')
  ok(api.nvim_buf_get_changedtick(docbuf) == tick and not vim.bo[docbuf].modified
    and vim.deep_equal(api.nvim_buf_get_lines(docbuf, 0, -1, false), DOC), 'the doc itself is not touched')
  ok(st.get():find('5 concepts · 2 outside · 1 unsure', 1, true) ~= nil, 'statusline: ' .. st.get())
  io.stdout:write('--- the doc as shown\n')
  vim.cmd('redraw')
  for i, l in ipairs(DOC) do
    io.stdout:write('    ' .. l .. (text[i] and ' ' .. text[i] or '') .. '\n')
  end
  -- the doc moved on since: by key, not by line
  api.nvim_buf_set_lines(docbuf, 0, 0, false, { '// a new first line', '' })
  mod.draw(docbuf)
  eq(vim.tbl_keys((marks(docbuf))), { 4, 5, 6, 7, 8 }, 'lines added above: the marks follow their concepts')
  api.nvim_buf_set_lines(docbuf, 0, 2, false, {})
  vim.bo[docbuf].modified = false
  mod.draw(docbuf)
end)

section('live', function()
  local before = #calls('^turn')
  trace({ id = 't-r', seq = 5, ts = ts, kind = 'tool', turn = 1, tool = 'Read', file = 'auth.js' })
  vim.wait(900)
  eq(#calls('^turn'), before, 'the worker reads a file: nothing to ask')
  local more = vim.deepcopy(FULL)
  more.concepts[1].added = 20
  answer(more)
  trace(edit('t-2', 'auth.js', 8, { '+line_8', '+line_9' }))
  ok(wait(function() return marks(docbuf)[2] == '+20 -3' end), 'it edits: the mark changes, with nothing pressed')
  -- a burst, with a slow `aic turn`
  write(bin_dir .. '/slow', '')
  before = #calls('^turn')
  for i = 1, 8 do
    trace(edit('t-b' .. i, 'auth.js', 8, { '+x' }))
    if i == 7 then
      answer(FULL)
    end
    vim.wait(180)
  end
  ok(wait(function() return marks(docbuf)[2] == '+12 -3' end), 'after a burst the last state shows')
  vim.wait(900)
  ok(#calls('^turn') - before <= 5 and vim.fn.filereadable(bin_dir .. '/overlap') == 0,
    'never two at a time, fewer than the edits: ' .. #calls('^turn') - before)
  os.remove(bin_dir .. '/slow')
end)

section('no scope, and only a subagent\'s edits', function()
  local t = turn({ entry(concept('app/log_in', 2), nil, { e('s-1', 'auth.js', 3, 4, 'auth.js:login', nil, { agent = 'a1' }) },
    { by = { 'executor: Fix rate limit' } }) }, {}, { scope = vim.NIL })
  answer(t)
  write(dir .. '/agents.json', vim.json.encode({ ['t-a'] = { agent = 'a1', type = 'executor',
    description = 'Fix rate limit', state = 'running' } }))
  trace(edit('s-1', 'auth.js', 3, { '-old', '+line_3' }), 'agents/a1.jsonl')
  write(dir .. '/agents.json', vim.json.encode({ ['t-a'] = { agent = 'a1', type = 'executor',
    description = 'Fix rate limit', state = 'running', n = 1 } }))
  ok(wait(function() return vim.tbl_count((marks(docbuf))) == 1 end), 'a subagent\'s edit alone brings it up to date')
  local text, hl = marks(docbuf)
  eq({ text[2], hl[2] }, { '+12 -3', 'AicTurnNone' }, 'nothing to judge by: neither in nor "can\'t tell"')
  ok(st.get():find('1 concept', 1, true) and not st.get():find('outside', 1, true) and not st.get():find('unsure', 1, true),
    'statusline: ' .. st.get())
  do_action(docbuf, 2, 'Show the diff')
  local lines = api.nvim_buf_get_lines(0, 0, -1, false)
  eq(lines, { 'app/log_in, turn 7: +12 -3', '', '--- auth.js, now at line 3, by executor: Fix rate limit', '@@ line 3 @@',
    '-old', '+line_3' }, 'its diff says who made it')
  eq(vim.bo.filetype, 'diff', 'as a diff')
  single('the diff')
  api.nvim_set_current_buf(docbuf)
  answer(FULL)
  mod.refresh(true)
  ok(wait(function() return vim.tbl_count((marks(docbuf))) == 5 end), '(back to the full turn)')
end)

section('code buffers', function()
  vim.cmd.edit(root .. '/auth.js')
  authbuf = api.nvim_get_current_buf()
  ok(wait(function() return #diags(authbuf) == 1 end), 'only the outside edit is a diagnostic')
  local d = diags(authbuf)[1]
  eq({ d.severity, d.lnum, d.end_lnum, d.source }, { vim.diagnostic.severity.INFO, 19, 21, 'aic turn' }, 'INFO, on its lines')
  eq(d.message, 'outside what was asked: auth.js:notes +3 -1, by worker', 'it says what and who')
  ok(wait(function() return vim.lsp.get_clients({ bufnr = authbuf, name = 'aic review' })[1] ~= nil end), 'the server is attached')
  local c = vim.lsp.get_clients({ bufnr = authbuf })
  ok(#c == 1 and not c[1]:supports_method('textDocument/completion') and not c[1]:supports_method('textDocument/hover')
    and not c[1]:supports_method('textDocument/references'), 'with code actions only')
  ok(attached[authbuf] == nil and not vim.bo[authbuf].omnifunc:find('lsp') and vim.bo[authbuf].tagfunc == '',
    'no LspAttach (nothing maps keys for it), no completion')
  eq(titles(actions(authbuf, 8)), { 'Accept log_in (+12 -3)', 'Put back log_in... (asks the reason, then the preview)',
    'Ask about this change to log_in (separate AI)', 'Show the diff of log_in' }, 'the decisions on an edited line')
  eq(actions(authbuf, 15), {}, 'none on another line')
  -- beside a real language server
  vim.lsp.start({ name = 'real', root_dir = root, cmd = function(disp)
    return require('aic.lsp').server(disp, { initialize = function(_, reply)
      reply(nil, { capabilities = { codeActionProvider = true, hoverProvider = true } })
    end, ['textDocument/codeAction'] = function(_, reply)
      reply(nil, { { title = 'Organize imports' } })
    end })
  end })
  ok(wait(function() return attached[authbuf] ~= nil end), 'the real server attaches as always')
  eq(attached[authbuf], { 'real' }, 'and only it is announced')
  vim.wait(100)
  local real_too = titles(actions(authbuf, 8))
  ok(#real_too == 5 and vim.tbl_contains(real_too, 'Organize imports'), 'both answer: ' .. flat(real_too))
  -- <F4> itself
  picks = { 'Show the diff of log_in' }
  api.nvim_win_set_cursor(0, { 8, 0 })
  vim.lsp.buf.code_action()
  ok(wait(function() return vim.bo.filetype == 'diff' end), 'vim.lsp.buf.code_action() runs one')
  api.nvim_set_current_buf(authbuf)
  -- unsaved lines above: the diagnostic and the actions are where the code is in the buffer
  api.nvim_buf_set_lines(authbuf, 0, 0, false, { 'new_a', 'new_b' })
  mod.draw(authbuf)
  eq(diags(authbuf)[1].lnum, 21, 'unsaved lines above: the diagnostic is on the buffer\'s line')
  eq({ #actions(authbuf, 10) > 1, #actions(authbuf, 7) }, { true, 1 }, 'and so are the decisions')
  vim.cmd('silent edit!')
  -- the file changed on disk, not read yet
  vim.cmd.edit(root .. '/util.js')
  utilbuf = api.nvim_get_current_buf()
  ok(wait(function() return #diags(utilbuf) == 1 end), 'uncovered code outside is a diagnostic too')
  eq(diags(utilbuf)[1].message, 'outside what was asked: util.js:helper +3 -1, by executor: Fix rate limit', 'by a subagent')
  write(root .. '/util.js', 'added_1\nadded_2\n' .. code_file(20))
  local moved = vim.deepcopy(FULL)
  moved.uncovered[1].edits[1].start, moved.uncovered[1].edits[1]['end'] = 7, 9
  answer(moved)
  mod.refresh(true)
  vim.wait(900)
  eq(diags(utilbuf)[1].lnum, 4, 'the file changed on disk and is not read again yet: still on the right line')
  vim.cmd('silent edit!')
  ok(wait(function() return (diags(utilbuf)[1] or {}).lnum == 6 end), 'read again: on its new line')
  write(root .. '/util.js', code_file(20))
  vim.cmd('silent edit!')
  answer(FULL)
  mod.refresh(true)
  vim.cmd.edit(root .. '/plain.js')
  vim.wait(500)
  eq({ #vim.lsp.get_clients({ bufnr = 0 }), #diags(0) }, { 0, 0 }, 'a file the turn did not touch gets nothing')
  single('code buffers')
end)

section('accept', function()
  api.nvim_set_current_buf(docbuf)
  local t = titles(actions(docbuf, 2))
  ok(t[1]:find('^Build log_in') ~= nil and vim.tbl_contains(t, 'Accept log_in (+12 -3)'),
    'in the doc: after the concept\'s own actions: ' .. flat(t))
  ok(vim.tbl_contains(titles(actions(docbuf, 4)), 'Accept notes (+12 -3 outside)'), 'the title says it is outside')
  eq(#vim.tbl_filter(function(x) return x:find('^Accept') ~= nil end, titles(actions(docbuf, 2, 4))), 3, 'a selection: each of its concepts')
  eq(calls('^review'), {}, 'nothing has been decided so far')
  local done = vim.deepcopy(FULL)
  done.concepts[1].review = 'accepted'
  answer(done)
  do_action(docbuf, 2, 'Accept log_in')
  ok(wait(function() return marks(docbuf)[2] == '+12 -3 ✓' end), 'accepted: the tick shows')
  eq(calls('^review'), { 'review accept --session S1 --turn 7 --concept=app/log_in --doc app --seen=t-2' }, 'with the last edit that was shown')
  answer(FULL)
  do_action(docbuf, 2, 'Undo accepting log_in')
  ok(wait(function() return marks(docbuf)[2] == '+12 -3' end), 'undone: pending again')
  eq(calls('^review')[2], 'review accept --session S1 --turn 7 --concept=app/log_in --doc app --undo', 'with --undo')
  local out = vim.deepcopy(FULL)
  out.uncovered[1].scope, out.uncovered[1].edits[1].scope = 'in', 'in'
  answer(out)
  do_action(utilbuf, 6, 'Accept util.js:helper')
  ok(wait(function() return #diags(utilbuf) == 0 end), 'an outside edit accepted: its diagnostic goes')
  eq(calls('^review')[3], 'review accept --session S1 --turn 7 --unit=util.js:helper --seen=t-3', 'code no concept has: by its unit')
  -- decided elsewhere (`aic review` in a terminal): reviews.json changes
  answer(done)
  write(dir .. '/reviews.json', '{}')
  ok(wait(function() return marks(docbuf)[2] == '+12 -3 ✓' end), 'a decision made in a terminal shows too')
  answer(FULL)
  mod.refresh(true)
  ok(wait(function() return marks(docbuf)[2] == '+12 -3' end), '(back)')
end)

section('put back', function()
  write(bin_dir .. '/back.json', vim.json.encode({ header = '[aic] Please put one change back.', body = 'The concept: app/log_in',
    receipt = { prompt = 'putback', doc = 'app', sid = 'S1', marks_sent = false, seq = 0,
      back = { turn = 7, id = 'concept:app:app/log_in', events = { 't-1', 't-2' } } } }))
  local n = #calls('^review')
  local function nothing(msg)
    vim.wait(300)
    ok(#calls('^submit') == 0, msg .. ': nothing sent')
  end
  for _, why in ipairs({ false, '', '  ' }) do
    typed = why or nil
    do_action(docbuf, 2, 'Put back log_in')
    vim.wait(200)
    eq(#calls('^review'), n, 'no reason (' .. flat(typed) .. '): not even rendered')
  end
  nothing('no reason')
  typed = '-- five is too strict'
  do_action(docbuf, 2, 'Put back log_in')
  ok(wait(function() return api.nvim_buf_get_name(0) == 'aic://preview' end), 'a reason: the preview')
  eq(asked[#asked], 'aic: put back log_in: why? ', 'asked for')
  eq(calls('^review')[n + 1], 'review back --session S1 --turn 7 --concept=app/log_in --doc app --seen=t-2 --reason=-- five is too strict --json',
    'rendered by aic, with the reason')
  single('the preview')
  api.nvim_set_current_buf(docbuf)
  nothing('leaving the preview')
  do_action(docbuf, 2, 'Put back log_in')
  ok(wait(function() return api.nvim_buf_get_name(0) == 'aic://preview' end), 'again')
  api.nvim_buf_set_lines(0, 1, 2, false, { 'edited by hand' })
  vim.cmd('write')
  ok(wait(function() return api.nvim_get_current_buf() == docbuf end), ':w sends it, back in the doc')
  eq(calls('^submit'), { 'submit --rendered - --json --wait' }, 'queued (no --now)')
  local sent = vim.json.decode(read(bin_dir .. '/sent.json'))
  eq({ sent.body, sent.receipt.back.turn }, { 'edited by hand', 7 }, 'what was in the preview, with its receipt')
  eq(require('aic.submit').last_prompt.app, nil, 'putback is not remembered as the doc\'s template')
end)

section('a message goes to the session it was written for, or nowhere', function()
  local submit = require('aic.submit')
  local function file(name, v)
    write(bin_dir .. '/' .. name, type(v) == 'table' and vim.json.encode(v) or v or '')
  end
  -- sessions: id -> its worker's process (this one: alive)
  local function sessions(list)
    vim.fn.delete(root .. '/.aic/workers', 'rf')
    local out = {}
    for _, x in ipairs(list) do
      write(root .. '/.aic/workers/' .. x[1] .. '.json', vim.json.encode({ session_id = x[1], state = 'idle', pid = x[2] }))
      table.insert(out, { session_id = x[1], state = 'idle', pane = '%1', title = 'title of ' .. x[1] })
    end
    file('sessions.json', out)
  end
  local me, gone = vim.uv.os_getpid(), 2 ^ 22 + 1 -- (above any pid)
  local function preview(sid, more)
    os.remove(bin_dir .. '/sent.json')
    notes = {}
    submit.preview({ header = 'Please build', body = 'the text', receipt = vim.tbl_extend('force', { prompt = 'build', doc = 'app',
      sid = sid, seq_of = sid, seq = 40, marks_sent = false }, more or {}) }, {})
  end
  local function sent()
    local d = vim.fn.filereadable(bin_dir .. '/sent.json') == 1 and vim.json.decode(read(bin_dir .. '/sent.json'))
    return d and { d.receipt.sid, d.receipt.seq, d.body }
  end
  local function banner()
    local out = {}
    for _, m in ipairs(api.nvim_buf_get_extmarks(0, api.nvim_create_namespace('aic_preview'), 0, -1, { details = true })) do
      for _, l in ipairs(m[4].virt_lines or {}) do
        table.insert(out, l[1][1])
      end
    end
    return table.concat(out, ' ')
  end
  -- :w, until something was said that has `want` in it
  local function w(want, msg)
    local n = #notes
    vim.cmd('write')
    ok(wait(function()
      return vim.iter(vim.list_slice(notes, n + 1)):any(function(x) return x:find(want, 1, true) ~= nil end)
    end), msg .. ': ' .. flat(vim.list_slice(notes, n + 1)))
  end
  local function stays(msg)
    vim.wait(150)
    eq({ sent() or false, api.nvim_buf_get_name(0), api.nvim_buf_get_lines(0, 1, 2, false)[1] }, { false, 'aic://preview', 'the text' },
      msg .. ': nothing sent, the text stays')
  end
  local function done(want, msg)
    ok(wait(function() return sent() ~= nil and api.nvim_buf_get_name(0) ~= 'aic://preview' end), msg)
    eq(sent(), want, 'to that one')
    vim.wait(150)
  end
  os.remove(bin_dir .. '/start.json')
  api.nvim_set_current_buf(docbuf)
  local starts = #calls('^start')

  -- alive: straight there
  preview('S1')
  vim.cmd('write')
  done({ 'S1', 40, 'the text' }, 'its session runs: sent')
  eq({ #calls('^start') - starts, notes }, { 0, { 'submitted to %9: queued' } }, 'nothing is started or asked')
  -- alive but not the attached one
  preview('S7')
  vim.cmd('write')
  done({ 'S7', 40, 'the text' }, 'written for another live session: sent to it')
  vim.wait(300)
  eq(notes, { 'submitted to %9: queued' }, 'no other notice: the preview named it')

  -- none when it was written
  preview(nil)
  w('not sent: tmux not found on PATH', 'none, and none can be started')
  stays('that')
  file('start.json', { session_id = 'N1', started = true, pane = '%1', where = 'tmux window @5', notice = 'worker_cmd is ignored' })
  w('aic: started claude: tmux window @5', 'none, one is started')
  done({ 'N1', 40, 'the text' }, 'and gets it')
  ok(vim.tbl_contains(notes, 'aic: worker_cmd is ignored'), 'what `aic start` has to say is shown')
  eq(vim.json.decode(read(bin_dir .. '/sent.json')).receipt.seq_of, vim.NIL, 'no session then: still null')
  sessions({ { 'S2', me } })
  file('start.json', { session_id = 'S2', started = false, pane = '%1' })
  preview(nil)
  w(':w again sends to "title of S2" (S2)', 'none then, one runs now: it is named')
  stays('not on the first :w')
  ok(banner():find('not sent: :w again sends to "title of S2" (S2)', 1, true) ~= nil, 'in the preview too: ' .. banner())
  vim.cmd('write')
  done({ 'S2', 40, 'the text' }, 'the second :w sends it')

  -- its session died, another one runs
  file('dead.S1')
  sessions({ { 'S1', gone }, { 'S4', gone }, { 'S2', me }, { 'S3', me } })
  starts = #calls('^start')
  preview('S1')
  w(':w again sends to "title of S2" (S2) (session S1, which it was written for, is not running)', 'its session died: the live one is named')
  stays('its session died')
  -- that one dies too, before the second :w
  file('dead.S2')
  sessions({ { 'S1', gone }, { 'S2', gone }, { 'S3', me } })
  w(':w again sends to "title of S3" (S3)', 'the one confirmed died as well: asks again')
  stays('the confirmation was for the other')
  -- a header it refuses does not use up the confirmation; nor does an edit
  api.nvim_buf_set_lines(0, 0, 1, false, { 'Please build 5' })
  vim.cmd('write')
  stays('a bad header')
  api.nvim_buf_set_lines(0, 0, 1, false, { 'Please build' })
  vim.wait(50)
  ok(banner():find('title of S3', 1, true) ~= nil, 'the name is still there after an edit')
  -- a refusal of another kind: the same target next time
  file('refuse')
  w('the worker is typing', 'refused by the session it was confirmed for')
  stays('refused')
  os.remove(bin_dir .. '/refuse')
  vim.cmd('write')
  done({ 'S3', 40, 'the text' }, 'then sent')
  eq(#calls('^start'), starts, 'nothing was started for it')

  -- its session died, none runs
  sessions({ { 'S1', gone } })
  file('start.json', { session_id = 'N2', started = true, pane = '%1', where = 'tmux window @6' })
  preview('S1')
  w(':w again starts a new claude and sends to it', 'its session died and none runs: says a new one would be started')
  stays('that')
  eq(#calls('^start'), starts, 'none is yet')
  vim.cmd('write')
  done({ 'N2', 40, 'the text' }, 'the second :w starts it and sends')
  -- confirmed a new one, but one turned up
  preview('S1')
  w('starts a new claude', '(asked)')
  file('start.json', { session_id = 'S3', started = false, pane = '%1' })
  sessions({ { 'S1', gone }, { 'S3', me } })
  w(':w again sends to "title of S3" (S3)', 'one is running by then: that is another target, so it asks')
  stays('that')
  vim.cmd('write')
  done({ 'S3', 40, 'the text' }, 'and then sends')
  eq(vim.json.decode(read(bin_dir .. '/sent.json')).receipt.seq_of, 'S1', 'whose trace `seq` counts is not changed')
  -- a diff of what S1 was last sent: no other session will do
  file('diff')
  starts = #calls('^start')
  preview('S1')
  w(':w again sends to "title of S3" (S3)', 'a diff prompt (asked)')
  for i = 1, 2 do
    w('this goes by what another session was last sent of app', 'refused, :w number ' .. i)
    stays('a diff prompt')
    ok(banner():find('attach the session it is for and render it again ──', 1, true) and not banner():find(':w again', 1, true),
      'the preview says what to do, and offers nothing: ' .. banner())
  end
  file('dead.S3')
  w('written for session S3', 'nor when that one dies')
  eq({ notes[#notes]:find(':w again', 1, true) or false, #calls('^start') }, { false, starts }, 'nothing offered or started')
  os.remove(bin_dir .. '/dead.S3')
  os.remove(bin_dir .. '/diff')
  -- left meanwhile
  api.nvim_set_current_buf(docbuf)
  submit.kept = {}
  preview('S1')
  vim.cmd('write')
  api.nvim_set_current_buf(docbuf)
  ok(wait(function() return (notes[#notes] or ''):find('aic: not sent (:Aic preview has it): :w again sends to "title of S3"', 1, true) ~= nil end),
    'preview left meanwhile: says it was not sent, and where it is: ' .. flat(notes))
  submit.reopen()
  ok(wait(function() return api.nvim_buf_get_name(0) == 'aic://preview' end) and banner():find('to "title of S3" (S3)', 1, true)
    and banner():find(':w again sends to "title of S3" (S3)', 1, true), 'reopened: it says why, and where :w sends it now')

  -- a put-back
  starts = #calls('^start')
  for _, r in ipairs({ { prompt = 'putback', back = { turn = 7, id = 'x', events = {} } }, { prompt = 'mine', back = { turn = 7 } } }) do
    preview('S1', r)
    for i = 1, 3 do
      w('only session S1, which made this edit, can put it back, and it is not running', 'put back, :w number ' .. i)
      stays('put back')
    end
    eq(vim.json.decode(read(bin_dir .. '/try.json')).receipt.back.turn, 7, 'its record is kept')
    ok(banner():find('can put it back, and it is not running ──', 1, true) and not banner():find(':w again', 1, true),
      'the preview says why; no other session is offered')
  end
  os.remove(bin_dir .. '/dead.S1')
  vim.cmd('write')
  done({ 'S1', 40, 'the text' }, 'its session runs again: sent')
  preview(nil, { prompt = 'putback' })
  w('not sent', 'a put-back of no session')
  stays('that')
  eq(#calls('^start'), starts, 'a put-back never starts one')
  os.remove(bin_dir .. '/dead.S2')
  api.nvim_set_current_buf(docbuf)
  single('sending')
  vim.fn.delete(log)
end)

section('waiting, drafts, targets', function()
  local submit = require('aic.submit')
  local me = vim.uv.os_getpid()
  local function file(name, v)
    write(bin_dir .. '/' .. name, type(v) == 'table' and vim.json.encode(v) or v or '')
  end
  local function rm(name)
    os.remove(bin_dir .. '/' .. name)
  end
  local function sessions(sids)
    vim.fn.delete(root .. '/.aic/workers', 'rf')
    file('sessions.json', vim.tbl_map(function(sid)
      write(root .. '/.aic/workers/' .. sid .. '.json', vim.json.encode({ session_id = sid, state = 'idle', pid = me }))
      return { session_id = sid, state = 'idle', pane = '%1', title = 'title of ' .. sid }
    end, sids))
  end
  local function lines(b)
    return api.nvim_buf_get_lines(b or 0, 0, -1, false)
  end
  local function is_open()
    return api.nvim_buf_get_name(0) == 'aic://preview'
  end
  local function preview(text, sid, more)
    submit.preview({ header = 'Please build', body = text, receipt = vim.tbl_extend('force', { prompt = 'build', doc = 'app',
      sid = sid, seq_of = sid, seq = 1, marks_sent = false }, more or {}) }, {})
  end
  local function banner()
    local out = {}
    for _, m in ipairs(api.nvim_buf_get_extmarks(0, api.nvim_create_namespace('aic_preview'), 0, -1, { details = true })) do
      for _, l in ipairs(m[4].virt_lines or {}) do
        table.insert(out, l[1][1])
      end
    end
    return table.concat(out, ' ')
  end
  local function said(want)
    return vim.iter(notes):any(function(n) return n:find(want, 1, true) ~= nil end)
  end
  -- what reached the worker, in order: every body the stub kept
  local function sent()
    return vim.split(vim.trim(read(bin_dir .. '/bodies')), '\n', { trimempty = true })
  end
  local function clean()
    wait(function() return submit.waiting() == 0 end)
    rm('bodies')
    rm('sent.json')
    notes, shown, picks = {}, {}, {}
    submit.kept = {}
    api.nvim_set_current_buf(docbuf)
    submit.kept = {}
    notes = {}
    vim.fn.delete(log)
  end
  sessions({ 'S1' })
  os.remove(bin_dir .. '/refuse')

  -- the worker asks something
  clean()
  file('ask.S1', { waiting = 'Do you want to run make test?', pane = '%1', session_id = 'S1' })
  preview('one', 'S1')
  eq(vim.fn.maparg('<C-g>', 'n', false, true).buffer, 1, '<C-g> is mapped in the preview only')
  vim.cmd('write')
  ok(wait(function() return api.nvim_get_current_buf() == docbuf end), 'the worker asks something: the preview closes, back in the doc')
  eq(vim.fn.bufexists('aic://preview'), 0, 'and is gone')
  vim.wait(300)
  eq(notes, { 'aic: waits: Do you want to run make test? · sent after that (:Aic worker)' }, 'one notice: what is asked, and where')
  ok(st.get():find('1 waiting', 1, true) ~= nil, 'statusline: ' .. st.get())
  file('ask.S1', { waiting = 'Another question?', pane = '%1', session_id = 'S1' })
  vim.wait(300)
  eq(#notes, 1, 'its next question is not another notice')
  vim.cmd('Aic worker')
  ok(wait(function() return calls('^show')[1] ~= nil end), '(shown)')
  eq({ calls('^show'), #notes }, { { 'show --session S1' }, 1 }, ':Aic worker: the window of the session that asks')
  -- two more for it: in the order they were sent
  preview('two', 'S1')
  vim.cmd('write')
  ok(wait(function() return not is_open() end), 'the next one waits as well')
  preview('three', 'S1')
  vim.cmd('write')
  ok(wait(function() return not is_open() end) and st.get():find('3 waiting', 1, true), 'and the third: ' .. st.get())
  eq(#calls('^submit'), 1, 'one process, not three that would race')
  -- one for another session does not wait behind them
  sessions({ 'S1', 'S2' })
  preview('for another', 'S2')
  vim.cmd('write')
  ok(wait(function() return #sent() == 1 end), 'another session is not held up')
  wait(function() return not is_open() end)
  rm('ask.S1')
  ok(wait(function() return #sent() == 4 end), 'answered: all go out, with nothing pressed')
  eq(sent(), { 'for another', 'one', 'two', 'three' }, 'in the order they were sent')
  ok(wait(function() return not st.get():find('waiting', 1, true) end), 'statusline: ' .. st.get())
  eq({ api.nvim_get_current_buf(), #submit.kept }, { docbuf, 0 }, 'the cursor stayed in the doc; nothing is left over')
  single('waiting')

  -- leaving a preview
  clean()
  preview('left', 'S1')
  api.nvim_buf_set_lines(0, 1, 2, false, { 'left, edited', 'and more' })
  vim.wait(20)
  api.nvim_set_current_buf(docbuf)
  eq(notes, { 'aic: not sent, kept: :Aic preview' }, 'left: kept')
  vim.cmd('Aic preview')
  ok(wait(is_open), ':Aic preview reopens it')
  eq(lines(), { 'Please build', 'left, edited', 'and more' }, 'with its edits')
  vim.cmd('Aic preview')
  vim.wait(50)
  eq({ is_open(), notes[#notes] }, { true, 'aic: no unsent prompt but the one in the preview' }, 'nothing else to open')
  preview('second', 'S1')
  eq(lines()[2], 'second', 'a new preview over an open one')
  picks = { 'left, edited' }
  shown = {}
  vim.cmd('Aic preview')
  ok(wait(function() return lines()[2] == 'left, edited' end), 'keeps the one before it, too')
  picks = { 'second' }
  preview('third', 'S1')
  shown = {}
  api.nvim_buf_set_lines(0, 0, 1, false, { 'Another header' })
  vim.wait(20)
  api.nvim_set_current_buf(docbuf)
  picks = { 'Another header' }
  vim.cmd('Aic preview')
  ok(wait(is_open), 'several: a picker')
  eq(shown[1], { prompt = 'aic: unsent prompts', rows = { 'build app to "title of S1" (S1): Another header / third',
    'build app to "title of S1" (S1): Please build / left, edited', 'build app to "title of S1" (S1): Please build / second' } }, 'latest first, each with where it goes')
  eq(lines(), { 'Another header', 'third' }, 'the one picked')
  -- ten at most, and never silently
  clean()
  for i = 1, 11 do
    preview('n' .. i, 'S1')
    api.nvim_buf_set_lines(0, 0, 1, false, { 'Header ' .. i })
    vim.wait(20)
    api.nvim_set_current_buf(docbuf)
  end
  eq({ #submit.kept, submit.kept[1].lines[1] }, { 10, 'Header 2' }, 'ten are kept')
  eq({ notes[10], notes[11] }, { 'aic: not sent, kept: :Aic preview', 'aic: not sent, kept: :Aic preview (10 at most: dropped "Header 1")' },
    'the one dropped is named')

  -- taking back one that waits drops none of the ten
  file('ask.S1', { waiting = 'Run it?', pane = '%1', session_id = 'S1' })
  submit.kept = {}
  preview('it waits', 'S1')
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 1 end), '(waits)')
  for i = 1, 10 do
    preview('n' .. i, 'S1')
    api.nvim_set_current_buf(docbuf)
  end
  notes, picks = {}, { '[waits' }
  vim.cmd('Aic preview')
  ok(wait(is_open) and lines()[2] == 'it waits', 'with ten drafts, one that waits is taken back')
  eq({ #submit.kept, submit.kept[1].lines[2], notes }, { 10, 'n1', {} }, 'and all ten are still there')
  rm('ask.S1')

  -- sent, with a warning
  clean()
  file('warn', '"warning": "sent, but not confirmed: look at the worker",')
  preview('unsure', 'S1')
  vim.cmd('write')
  ok(wait(function() return said('aic: sent, but not confirmed: look at the worker') end), 'a warning is shown: ' .. flat(notes))
  ok(wait(function() return not is_open() end) and #submit.kept == 0, 'and the prompt counts as sent')
  rm('warn')

  -- opening one that waits stops its wait first
  clean()
  file('ask.S1', { waiting = 'Run it?', pane = '%1', session_id = 'S1' })
  preview('stopped', 'S1')
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 1 end), '(waits)')
  preview('behind it', 'S1')
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 2 end), '(and one behind it)')
  picks = { 'Please build' } -- (the first row: the one behind)
  vim.cmd('Aic preview')
  ok(wait(is_open) and lines()[2] == 'behind it' and shown[#shown].rows[1]:find('[waits: Run it?]', 1, true), 'one behind another: open at once: '
    .. flat(shown[#shown].rows))
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 2 and not is_open() end), '(sent again: behind again)')
  submit.kept = { submit.kept[2], submit.kept[1] }
  picks = { 'Please build' }
  notes = {}
  vim.cmd('Aic preview')
  ok(wait(is_open), 'the first one: open once its process has ended')
  eq({ lines()[2], vim.bo.modifiable, submit.waiting(), sent() }, { 'stopped', true, 1, {} }, 'as it was, not sent, to edit; the other waits on')
  rm('ask.S1')
  ok(wait(function() return #sent() == 1 end), 'then the other goes out')
  vim.cmd('write')
  ok(wait(function() return #sent() == 2 end), 'and :w sends this one')
  eq(sent(), { 'behind it', 'stopped' }, 'each once')
  ok(not said('not sent'), 'no false alarm: ' .. flat(notes))
  wait(function() return not is_open() end)
  -- too late: it was being typed
  clean()
  file('ask.S1', { waiting = 'Run it?', pane = '%1', session_id = 'S1' })
  file('typing.S1')
  preview('too late', 'S1')
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 1 end), '(waits)')
  vim.cmd('Aic preview')
  vim.wait(200)
  eq({ is_open(), #sent() }, { false, 0 }, 'its process goes on: not a draft yet')
  rm('ask.S1')
  ok(wait(function() return said('aic: too late, it went out: submitted to %9: queued') end), 'it went out: says so: ' .. flat(notes))
  eq({ is_open(), #submit.kept, sent() }, { false, 0, { 'too late' } }, 'and it is no draft')
  rm('typing.S1')
  -- its session ends while it waits
  clean()
  file('ask.S1', { waiting = 'Run it?', pane = '%1', session_id = 'S1' })
  preview('orphan', 'S1')
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 1 end), '(waits)')
  sessions({ 'S2' })
  file('end.S1')
  ok(wait(function() return said('aic: not sent (:Aic preview has it): :w again sends to "title of S2" (S2)') end), 'its session ends: ' .. flat(notes))
  rm('ask.S1')
  vim.cmd('Aic preview')
  ok(wait(is_open) and lines()[2] == 'orphan', 'the text is there')
  vim.cmd('write')
  ok(wait(function() return #sent() == 1 end) and vim.json.decode(read(bin_dir .. '/sent.json')).receipt.sid == 'S2', ':w sends it where the preview said')
  wait(function() return not is_open() end)

  -- no worker: one :w, also when the new claude asks for trust
  clean()
  sessions({})
  file('start.json', { session_id = 'N1', started = true, pane = '%1', where = 'tmux window @5' })
  file('ask.start', { waiting = 'the new claude asks whether you trust this folder', where = 'tmux window @5', pane = '%1',
    session_id = 'N1' })
  preview('to a new one', nil)
  ok(banner():find('── to a new claude, queued', 1, true) == 1, 'no worker: the preview says it goes to a new claude: ' .. banner())
  vim.cmd('write')
  ok(wait(function() return not is_open() end), 'it asks whether the folder is trusted: the preview closes')
  ok(said('the new claude asks whether you trust this folder (tmux window @5)'), 'what is asked, and where: ' .. flat(notes))
  vim.cmd('Aic worker')
  ok(wait(function() return calls('^show')[1] ~= nil end), '(shown)')
  eq(calls('^show'), { 'show --session N1' }, ':Aic worker: the window of the claude that asks')
  preview('and another', nil)
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 2 end), 'a second prompt waits for the same claude')
  file('typing.start')
  sessions({ 'N1' })
  rm('ask.start')
  ok(wait(function() return #sent() == 2 end), 'trusted: both go out, on their one :w')
  eq({ sent(), calls('^start') }, { { 'to a new one', 'and another' }, { 'start --json --wait' } }, 'in order, one claude started')
  rm('typing.start')
  vim.wait(200)
  -- stopped while it starts
  clean()
  sessions({})
  file('ask.start', { waiting = 'the new claude asks whether you trust this folder', pane = '%1' })
  preview('changed my mind', nil)
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 1 end), '(waits)')
  vim.cmd('Aic preview')
  ok(wait(is_open) and lines()[2] == 'changed my mind' and banner():find('to a new claude', 1, true), 'taken back: the preview, as it was')
  eq({ sent(), notes[#notes]:find('not sent', 1, true) or false }, { {}, false }, 'nothing sent, no error')
  rm('ask.start')

  -- <C-g>
  clean()
  sessions({ 'S1', 'S2' })
  preview('elsewhere', 'S1')
  ok(wait(function() return banner():find('── to "title of S1" (S1), queued', 1, true) == 1 end), 'the banner names the target: ' .. banner())
  picks = { 'title of S2' }
  api.nvim_feedkeys(vim.keycode('<C-g>'), 'x', false)
  ok(wait(function() return banner():find('── to "title of S2" (S2)', 1, true) == 1 end), '<C-g>: another one')
  eq(shown[1].rows, { '"title of S1" (S1), as now  [idle]', '"title of S2" (S2)  [idle]', '+ a new claude' }, 'of those that run, or a new one')
  api.nvim_set_current_buf(docbuf)
  vim.cmd('Aic preview')
  ok(wait(is_open) and banner():find('── to "title of S2" (S2)', 1, true) == 1, 'a draft keeps its target')
  vim.cmd('write')
  ok(wait(function() return #sent() == 1 end) and vim.json.decode(read(bin_dir .. '/sent.json')).receipt.sid == 'S2', 'and :w sends it there')
  wait(function() return not is_open() end)
  file('start.json', { session_id = 'N3', started = true, pane = '%1', where = 'tmux window @7' })
  preview('one more', 'S1')
  picks = { '+ a new claude' }
  api.nvim_feedkeys(vim.keycode('<C-g>'), 'x', false)
  ok(wait(function() return banner():find('── to a new claude', 1, true) == 1 end), '<C-g>: + a new claude')
  vim.cmd('write')
  ok(wait(function() return #sent() == 2 end), 'started and sent, with a worker running')
  eq({ calls('^start'), vim.json.decode(read(bin_dir .. '/sent.json')).receipt.sid }, { { 'start --json --wait --new' }, 'N3' }, 'one more, not the running one')
  wait(function() return not is_open() end)
  -- sessions with no window (`reachable` false) are not offered; :Aic attach says which they are
  clean()
  sessions({ 'BG', 'S1', 'S2' })
  local list = vim.json.decode(read(bin_dir .. '/sessions.json'))
  list[1].reachable, list[2].reachable = false, true -- (S2: an older aic's, without the field)
  table.insert(list, { session_id = 'MOVED', state = 'idle', title = 'title of MOVED', reachable = true })
  write(root .. '/.aic/workers/MOVED.json', vim.json.encode({ session_id = 'MOVED', state = 'idle', pid = 2 ^ 22 + 1 }))
  table.insert(list, { session_id = 'OVER', state = 'ended', title = 'title of OVER', reachable = true })
  file('sessions.json', list)
  preview('to whom', 'S1')
  api.nvim_feedkeys(vim.keycode('<C-g>'), 'x', false)
  ok(wait(function() return #shown == 1 end), '(the picker)')
  eq(shown[1].rows, { '"title of S1" (S1), as now  [idle]', '"title of S2" (S2)  [idle]',
    '"title of MOVED" (MOVED)  [idle]', '+ a new claude' }, '<C-g>: only those that can be sent to')
  file('dead.S1')
  vim.cmd('write')
  ok(wait(function() return said(':w again sends to "title of S2" (S2)') end), 'nor is one offered when the session is gone: ' .. flat(notes))
  sessions({ 'BG' })
  list = vim.json.decode(read(bin_dir .. '/sessions.json'))
  list[1].reachable = false
  file('sessions.json', list)
  file('dead.S2')
  vim.cmd('write')
  ok(wait(function() return said(':w again starts a new claude and sends to it') end), 'only such a one runs: a new claude: ' .. flat(notes))
  rm('dead.S1')
  rm('dead.S2')
  shown = {}
  vim.cmd('Aic attach')
  ok(wait(function() return #shown == 1 end), '(:Aic attach)')
  ok(shown[1].rows[2]:find("title of BG .*%(no window: aic can't send to it%)$") ~= nil, ':Aic attach marks it: ' .. flat(shown[1].rows))
  sessions({ 'S1' })
  shown = {}
  vim.cmd('Aic attach')
  ok(wait(function() return #shown == 1 end) and not shown[1].rows[2]:find('no window', 1, true), 'and only it: ' .. flat(shown[1].rows))
  clean()
  shown = {}
  preview('undo it', 'S1', { prompt = 'putback', back = { turn = 7, sid = 'S1', id = 'x', events = {} } })
  api.nvim_feedkeys(vim.keycode('<C-g>'), 'x', false)
  vim.wait(150)
  ok(#shown == 0 and said('aic: only "title of S1" (S1), which made this edit, can put it back'), 'a put back keeps its session')

  -- sending: what the preview shows is what goes out
  clean()
  preview('fixed', 'S1')
  vim.cmd('write')
  eq({ vim.bo.modifiable, (pcall(api.nvim_buf_set_lines, 0, 1, 2, false, { 'x' })) }, { false, false }, 'while it is sent it can not be changed')
  ok(wait(function() return #sent() == 1 end), '(sent)')
  wait(function() return not is_open() end)
  clean()
  single('drafts')
  vim.fn.delete(root .. '/.aic/workers', 'rf')
  vim.fn.delete(log)
end)

section('quitting', function()
  -- each in a Neovim of its own, over RPC, as a human would type it
  local ask_file = bin_dir .. '/ask.S1'
  local function waiter()
    return vim.trim(vim.system({ 'pgrep', '-f', bin .. ' submit' }, { text = true }):wait().stdout)
  end
  -- what is open: 'edited' (the preview, with words typed in it), 'draft' (those, left), 'untouched', 'left' (untouched,
  -- left), 'waits', 'answer' (rendered with words the human gave); file: a changed file is in the window
  local function start(what, file)
    os.remove(ask_file)
    if what == 'waits' then
      write(ask_file, vim.json.encode({ waiting = 'Run it?', pane = '%1', session_id = 'S1' }))
    end
    local c = { ch = vim.fn.jobstart({ vim.v.progpath, '--headless', '--embed', '-u', 'NONE', '-n', '--cmd', 'set rtp^=' .. plugin_dir }, { rpc = true }) }
    function c.lua(lua, ...)
      return vim.fn.rpcrequest(c.ch, 'nvim_exec_lua', lua, { ... })
    end
    function c.keys(k)
      vim.fn.rpcrequest(c.ch, 'nvim_input', k)
      vim.wait(150)
    end
    function c.text()
      return table.concat(c.lua('return vim.api.nvim_buf_get_lines(0, 0, -1, false)'), '\n')
    end
    function c.name()
      return c.lua('return vim.api.nvim_buf_get_name(0)')
    end
    function c.quit(ms)
      return vim.fn.jobwait({ c.ch }, ms or 3000)[1] ~= -1 -- (-3: it is gone already)
    end
    c.lua([[local bin, root, what = ...
      _G.N = {}
      vim.notify = function(m) table.insert(_G.N, m) end
      vim.cmd.runtime('plugin/aic.lua')
      require('aic').setup({ bin = bin, aigource = '/bin/false' })
      require('aic.state').root = root
      vim.cmd.edit(vim.fn.tempname() .. '.txt')
      require('aic.submit').preview({ header = 'Please build', body = 'precious', receipt = { prompt = 'build', doc = 'app',
        sid = 'S1' } }, { theirs = what == 'answer' })]], bin, root, what)
    if what == 'edited' or what == 'draft' then
      c.keys('Gomy own words<Esc>')
    elseif what == 'waits' then
      c.keys(':w<CR>')
      ok(wait(function() return c.lua("return require('aic.submit').waiting()") == 1 end), '(waits)')
    end
    if what == 'draft' or what == 'left' then
      c.keys(':buffer #<CR>')
    end
    if file then
      if what ~= 'draft' and what ~= 'left' and what ~= 'waits' then
        c.keys(':buffer #<CR>')
      end
      c.keys('ichanged<Esc>')
    end
    return c
  end
  for _, what in ipairs({ 'edited', 'draft', 'waits', 'answer' }) do
    local mine = (what == 'edited' or what == 'draft') and 'my own words' or 'precious'
    local c = start(what)
    for _, k in ipairs({ ':q<CR>', ':x<CR>', 'ZZ', ':wqa<CR>', ':xa<CR>', ':qa<CR>' }) do
      c.keys(k)
      c.keys('<CR>')
      local open = not c.quit(100)
      ok(open and c.name() == 'aic://unsent' and c.text():find(mine, 1, true) ~= nil, what .. ': ' .. k .. ' does not quit, and shows it')
      if not open then
        break
      end
    end
    ok(c.text():find(':q! quits and drops it', 1, true) ~= nil, 'with what to do')
    if what ~= 'waits' then
      c.keys(':Aic preview<CR>')
      ok(c.name() == 'aic://preview' and c.text():find(mine, 1, true) ~= nil, ':Aic preview reopens it from there: ' .. c.name())
      c.keys(':w<CR>')
      ok(wait(function() return c.lua("return #require('aic.submit').kept") == 0 and c.name() ~= 'aic://preview' end), '(sent)')
      c.keys(':q<CR>')
      ok(c.quit(), 'sent: :q quits')
    else
      os.remove(ask_file)
      ok(wait(function() return c.lua("return vim.fn.bufexists('aic://unsent')") == 0 end), 'sent: that buffer goes')
      c.keys(':q<CR>')
      ok(c.quit(), 'and :q quits')
    end
  end
  for _, k in ipairs({ ':q!<CR>', ':qa!<CR>', 'ZQ' }) do
    for _, what in ipairs({ 'edited', 'draft', 'waits' }) do
      local c = start(what)
      c.keys(k)
      ok(c.quit(), what .. ': ' .. k .. ' quits at once')
    end
    local c = start('draft', true)
    c.keys(k)
    ok(c.quit(), 'a draft, and a changed file: ' .. k .. ' quits at once')
  end
  ok(wait(function() return waiter() == '' end), 'and stops what waits: nothing is sent behind their back')
  for _, what in ipairs({ 'untouched', 'left' }) do
    local c = start(what)
    c.keys(':q<CR>')
    ok(c.quit(), what .. ': nothing of the human\'s in it: :q quits')
  end
  for _, k in ipairs({ ':wqa<CR>', ':xa<CR>', ':wq<CR>', ':x<CR>' }) do
    local c = start('draft', true)
    c.keys(k)
    c.keys('<CR>')
    ok(not c.quit(100) and wait(function() return c.lua('return vim.fn.bufexists("aic://unsent")') == 1 end)
      and #c.lua("return require('aic.submit').kept") == 1, 'a draft, and a changed file: ' .. k .. ' does not quit')
    ok(not c.lua([[return vim.bo[vim.fn.bufnr('%')].modified and vim.bo.buftype == '']]), 'the file is written')
    vim.fn.jobstop(c.ch)
  end
  -- `:wq` in the preview, before it is sent
  local c = start('untouched')
  write(ask_file, '')
  c.keys(':wq<CR>')
  c.keys('<CR>')
  ok(wait(function() return c.text():find('── being sent', 1, true) ~= nil end), ':wq in the preview does not quit before it is sent: ' .. c.text())
  os.remove(ask_file)
  ok(wait(function() return c.name() ~= 'aic://unsent' end), 'sent: back')
  c.keys(':q<CR>')
  ok(c.quit(), 'then :q quits')
  vim.fn.delete(bin_dir .. '/bodies')
  vim.fn.delete(log)
end)

section('ask', function()
  local function dry(d)
    write(bin_dir .. '/dry.json', vim.json.encode(vim.tbl_extend('force', { turn = 9, session_id = vim.NIL, model = 'm' }, d)))
  end
  local function prompt_for(d)
    dry(d)
    local n = #asked
    do_action(docbuf, 2, 'Ask about this change to log_in')
    wait(function() return #asked > n end)
    return asked[#asked]
  end
  typed = nil
  local ask = "aic: ask a separate AI with the worker's context about log_in"
  eq(prompt_for({ new = true, context_tokens = 32917 }), ask .. ': ', 'the question line, at once')
  -- as with a real one: it is open, then the size comes
  local input, pending = vim.ui.input, nil
  vim.ui.input = function(o, cb)
    table.insert(asked, o.prompt)
    pending = cb
  end
  local function hint()
    for _, w in ipairs(api.nvim_list_wins()) do
      if api.nvim_win_get_config(w).relative ~= '' then
        return vim.trim(api.nvim_buf_get_lines(api.nvim_win_get_buf(w), 0, 1, false)[1])
      end
    end
  end
  write(bin_dir .. '/slowdry', '')
  for _, c in ipairs({ { { new = true, context_tokens = 32917 }, 'loads ~33k tokens' },
    { { new = false, context_tokens = 32917, session_id = 'F' }, 'reuses the copy made in this turn' },
    { { new = true, context_tokens = vim.NIL }, 'loads its context' } }) do
    dry(c[1])
    local n = #asked
    do_action(docbuf, 2, 'Ask about this change to log_in')
    eq({ #asked, hint() or false }, { n + 1, false }, 'open before the size is known')
    ok(wait(function() return hint() == c[2] end), 'then it shows: ' .. tostring(hint()))
    eq(api.nvim_get_current_buf(), docbuf, 'the cursor stays')
    pending(nil)
    eq(hint() or false, false, 'dropped: it goes')
  end
  -- answered before the size is known
  notes = {}
  dry({ new = true, context_tokens = 32917 })
  do_action(docbuf, 2, 'Ask about this change to log_in')
  pending('quick?')
  ok(wait(function() return vim.tbl_contains(notes, 'aic: the question about log_in: loads ~33k tokens') end), 'asked before that: a notice says it')
  ok(wait(function() return (calls('^ask')[#calls('^ask')] or ''):find('-- quick?', 1, true) ~= nil end), 'and it is asked')
  api.nvim_win_close(0, true)
  -- it can't be asked
  write(bin_dir .. '/dryfail', '')
  local before = #calls('^ask')
  do_action(docbuf, 2, 'Ask about this change to log_in')
  ok(wait(function() return hint() == 'not possible: turn 7 did not touch it' end), 'it can not be asked: that shows there')
  pending('why?')
  eq({ notes[#notes], hint() or false }, { 'aic: not asked: turn 7 did not touch it', false }, 'and is said')
  vim.wait(150)
  eq(#calls('^ask'), before + 1, 'nothing was asked')
  os.remove(bin_dir .. '/dryfail')
  os.remove(bin_dir .. '/slowdry')
  vim.ui.input = input
  vim.fn.delete(log)
  typed = '  '
  prompt_for({ new = true })
  vim.wait(200)
  eq(#vim.tbl_filter(function(l) return not l:find('--dry-run', 1, true) end, calls('^ask')), 0, 'no question: no model call')
  local n = #asked
  require('aic.ask').template = 'explain'
  typed = 'why 5?'
  prompt_for({ new = true, context_tokens = 1 })
  ok(wait(function() return table.concat(api.nvim_buf_get_lines(0, 0, -1, false), '\n'):find('Because **5** is safe.', 1, true) ~= nil end),
    'the answer, in the usual float')
  eq(calls('^ask')[#calls('^ask')], 'ask --doc app --fork --json --session S1 --turn 7 --concept=app/log_in --doc app -- why 5?',
    'the call (the review template, not the one chosen for other questions)')
  require('aic.ask').template = nil
  single('the answer float')
  -- its keys: ask more, accept, put back
  typed = nil
  n = #asked
  api.nvim_feedkeys('F', 'x', false)
  ok(wait(function() return #asked == n + 1 end) and api.nvim_win_get_config(0).relative == '', 'F: asks again')
  local r = #calls('^review')
  require('aic.ask').reopen()
  api.nvim_feedkeys('A', 'x', false)
  ok(wait(function() return #calls('^review') == r + 1 end) and calls('^review')[r + 1]:find('review accept', 1, true) == 1, 'A: accepts')
  require('aic.ask').reopen()
  api.nvim_feedkeys('B', 'x', false)
  eq(asked[#asked], 'aic: put back log_in: why? ', 'B: put back asks why')
  eq(#calls('^submit'), 0, 'and nothing was sent by asking')
end)

section(':Aic turn', function()
  api.nvim_set_current_buf(docbuf)
  vim.wait(300)
  shown, picks, notes = {}, { 'util.js:helper' }, {}
  vim.cmd('Aic turn')
  ok(wait(function() return #shown == 2 end), 'a picker, then the decisions on the one picked')
  eq(shown[1].prompt, 'aic: turn 7 (running): Lock the login', 'the turn, and what was asked')
  eq(shown[1].rows, { '+12 -3 outside  app/notes, by worker',
    '+3 -1 outside  util.js:helper (new, no concept yet), by executor: Fix rate limit',
    "+12 -3 ? can't tell  app/notes/share, by worker", '+12 -3 near  app/log_in/count_failures, by worker',
    '+12 -3  app/log_in, by worker', '+12 -3  app/export, by worker  [accepted]' }, 'outside first')
  eq({ api.nvim_buf_get_name(0), api.nvim_win_get_cursor(0)[1] }, { root .. '/util.js', 5 }, 'code no concept has: opened at its line')
  eq(#shown[2].rows, 4, 'the same decisions: ' .. flat(shown[2].rows))
  eq(notes, { 'aic: (1 of 2 notes, `aic turn` has them all) some edits were only seen after a Bash call' }, 'what aic can\'t know is said')
  -- a concept, in a doc with unsaved lines above it
  api.nvim_buf_set_lines(docbuf, 0, 0, false, { '// new' })
  for _, from in ipairs({ utilbuf, docbuf }) do
    api.nvim_set_current_buf(from)
    api.nvim_win_set_cursor(0, { 1, 0 })
    shown, picks = {}, { 'app/log_in,', 'Accept' }
    local r = #calls('^review')
    vim.cmd('Aic turn')
    ok(wait(function() return #calls('^review') == r + 1 end), 'a concept picked, then Accept: decided')
    eq({ api.nvim_get_current_buf(), api.nvim_win_get_cursor(0)[1] }, { docbuf, 3 }, 'on its line, unsaved changes kept')
  end
  api.nvim_buf_set_lines(docbuf, 0, 1, false, {})
  vim.bo[docbuf].modified = false
  -- another turn, none, an error
  answer(turn({}, {}, { turn = 3, running = false, prompt = 'Just a question' }), '3')
  vim.wait(300)
  notes, shown = {}, {}
  vim.cmd('Aic turn 3')
  ok(wait(function() return notes[1] == 'aic: turn 3: Just a question: no edits to the code' end) and #shown == 0,
    'a turn with no edits says so: ' .. flat(notes))
  eq(#calls('^turn %-%-json 3$'), 1, 'turn 3 was asked for')
  picks, shown = {}, {}
  vim.cmd('Aic turn')
  ok(wait(function() return #shown == 1 end), 'dismissed: nothing more')
  single(':Aic turn')
end)

section('lsp = false', function()
  aic.setup({ bin = bin, aigource = '/bin/false', lsp = false })
  vim.cmd('silent bwipeout! ' .. authbuf)
  vim.cmd.edit(root .. '/auth.js')
  authbuf = api.nvim_get_current_buf()
  ok(wait(function() return #diags(authbuf) == 1 end), 'the diagnostics are there')
  vim.wait(200)
  eq(#vim.lsp.get_clients({ bufnr = authbuf }), 0, 'no server')
  shown, picks = {}, { 'app/log_in,', 'Show the diff' }
  vim.cmd('Aic turn')
  ok(wait(function() return vim.bo.filetype == 'diff' end), ':Aic turn still offers the decisions')
  aic.setup({ bin = bin, aigource = '/bin/false' })
end)

section('another session', function()
  api.nvim_set_current_buf(docbuf)
  local run = vim.tbl_filter(function(a) return a.title:find('^Accept') end, mod.actions(docbuf, 2, 2))[1].run
  write(bin_dir .. '/slow', '')
  mod.refresh(true)
  local n = #calls('^turn')
  wait(function() return #calls('^turn') > n end)
  vim.fn.mkdir(root .. '/.aic/sessions/S2', 'p')
  write(bin_dir .. '/turns.json', '{"turns": []}')
  status('S2')
  state.resolve()
  ok(wait(function() return state.sid == 'S2' end), '(attached to a worker with no turn yet)')
  vim.wait(1200)
  eq({ (marks(docbuf)), diags(authbuf), mod.words }, { {}, {}, '' }, 'the old session\'s answer is dropped, its marks are gone')
  local r = #calls('^review')
  run()
  vim.wait(200)
  ok(wait(function() return #calls('^review') == r + 1 end), '(decided)')
  eq(calls('^review')[r + 1], 'review accept --session S1 --turn 7 --concept=app/log_in --doc app --seen=t-2',
    'a decision on it still goes to the session that made the change')
  os.remove(bin_dir .. '/slow')
end)

---------------------------------------------------------------------------
section('several sessions', function()
  status('S1')
  state.resolve()
  ok(wait(function() return state.sid == 'S1' end), '(attached to S1)')
  api.nvim_set_current_buf(docbuf)
  local me = vim.uv.os_getpid()
  for _, sid in ipairs({ 'S1', 'T2' }) do
    write(root .. '/.aic/workers/' .. sid .. '.json', vim.json.encode({ session_id = sid, state = 'busy', pid = me }))
  end
  local t2 = root .. '/.aic/sessions/T2/trace.jsonl'
  local function put(ev)
    write(t2, vim.json.encode(ev) .. '\n', 'ab')
  end
  put({ id = 'p1', seq = 1, ts = ts, kind = 'prompt', turn = 1, text = 'Export as CSV' })
  put(edit('u-1', 'auth.js', 35, { '-before', '+after' }))
  local other = turn({ entry(concept('app/log_in', 2), 'outside', { e('u-9', 'auth.js', 5, 5, 'auth.js:login', 'outside') }),
    entry(concept('app/export', 6), 'in', { e('u-1', 'auth.js', 35, 35, 'auth.js:export', 'in') }) }, {},
    { turn = 2, session_id = 'T2', title = 'Export everything as CSV files', prompt = 'Export as CSV', attached = false })
  answer(FULL, nil, { other })
  ok(wait(function() return (marks(docbuf)[2] or ''):find('Export', 1, true) ~= nil end), 'another session edits: its marks come, with nothing pressed')
  eq((marks(docbuf)), { [2] = '+12 -3 outside [Export] +12 -3 [Lock the]', [3] = '+12 -3 near [Lock the]',
    [4] = '+12 -3 outside [Lock the]', [5] = "+12 -3 ? can't tell [Lock the]",
    [6] = '+12 -3 [Lock the] ✓ +12 -3 [Export]' }, 'each mark names its session; two on one concept: two marks')
  ok(st.get():find('5 concepts · 3 outside · 1 unsure', 1, true) ~= nil, 'statusline: a concept counts once: ' .. st.get())
  -- its next edit, and its decisions: seen without the attached one doing anything
  local moved = vim.deepcopy(other)
  moved.concepts[1].added = 40
  answer(FULL, nil, { moved })
  put(edit('u-9', 'auth.js', 5, { '+x' }))
  ok(wait(function() return marks(docbuf)[2]:find('+40', 1, true) ~= nil end), 'live')
  moved.concepts[1].review = 'accepted'
  answer(FULL, nil, { moved })
  write(root .. '/.aic/sessions/T2/reviews.json', '{"2": {}}')
  ok(wait(function() return marks(docbuf)[2]:find('Export] ✓', 1, true) ~= nil end), 'a decision on it made in a terminal shows')
  answer(FULL, nil, { other })
  mod.refresh(true)
  ok(wait(function() return not marks(docbuf)[2]:find('Export] ✓', 1, true) end), '(back)')
  -- decisions go to the session that made the change
  vim.fn.delete(log)
  local t = titles(actions(docbuf, 2))
  ok(vim.tbl_contains(t, 'Accept log_in [Export everything as CSV files] (+12 -3 outside)') and vim.tbl_contains(t, 'Accept log_in [Lock the login] (+12 -3)'),
    'the decisions name the session: ' .. flat(t))
  do_action(docbuf, 2, 'Accept log_in [Export')
  ok(wait(function() return #calls('^review') == 1 end), '(accepted)')
  typed = 'no'
  do_action(docbuf, 2, 'Put back log_in [Export')
  ok(wait(function() return #calls('^review') == 2 end), '(put back)')
  ok(wait(function() return api.nvim_buf_get_name(0) == 'aic://preview' end), '(its preview)')
  api.nvim_set_current_buf(docbuf)
  typed = nil
  do_action(docbuf, 2, 'Ask about this change to log_in [Export')
  ok(wait(function() return #calls('^ask') == 1 end), '(asked)')
  eq(calls('^[ra][es]'), { 'review accept --session T2 --turn 2 --concept=app/log_in --doc app --seen=u-9',
    'review back --session T2 --turn 2 --concept=app/log_in --doc app --seen=u-9 --reason=no --json',
    'ask --fork --json --session T2 --turn 2 --concept=app/log_in --doc app --dry-run -- ?' }, 'accept, put back and ask: all to T2')
  do_action(docbuf, 6, 'Show the diff of export [Export')
  eq(api.nvim_buf_get_lines(0, 0, -1, false), { 'app/export [Export everything as CSV files], turn 2: +12 -3', '',
    '--- auth.js, now at line 35, by the worker', '@@ line 35 @@', '-before', '+after' }, 'its diff, from its own trace')
  api.nvim_set_current_buf(docbuf)
  api.nvim_win_set_cursor(0, { 2, 0 })
  vim.cmd('Aic worker')
  ok(wait(function() return #calls('^show') == 1 end), '(shown)')
  eq(calls('^show'), { 'show --session T2' }, ':Aic worker on a change: the window of the session that made it')
  vim.cmd.edit(root .. '/auth.js')
  authbuf = api.nvim_get_current_buf()
  ok(wait(function() return #diags(authbuf) == 2 end), 'both sessions\' outside edits are diagnostics')
  ok(vim.iter(diags(authbuf)):any(function(d) return d.message:find('by worker [Export]', 1, true) ~= nil end),
    'which say whose they are: ' .. flat(vim.tbl_map(function(d) return d.message end, diags(authbuf))))
  api.nvim_set_current_buf(docbuf)

  -- all in scope at once
  vim.fn.delete(log)
  write(bin_dir .. '/bulk.S1.json', '{"accepted": ["app/log_in"], "skipped": []}')
  write(bin_dir .. '/bulk.T2.json', '{"accepted": [], "skipped": ["app/export"]}')
  shown, picks, notes = {}, { 'Accept all' }, {}
  vim.cmd('Aic turn')
  ok(wait(function() return #calls('^review') == 2 end), ':Aic turn, its first entry: a call for each session')
  eq(shown[1].prompt, 'aic: turn 7 (running) of [Lock the], turn 2 (running) of [Export]', 'the picker names them')
  eq({ shown[1].rows[1], #shown }, { 'Accept all 2 in scope', 1 }, 'the first entry')
  eq(#shown[1].rows, 9, 'then every change')
  local want = { ['review accept --in-scope --session S1 --turn 7 --seen={"concept:app:app/log_in":"t-2"} --json'] = true,
    ['review accept --in-scope --session T2 --turn 2 --seen={"concept:app:app/export":"u-1"} --json'] = true }
  local got = {}
  for _, c in ipairs(calls('^review')) do
    got[c] = true
  end
  eq(got, want, 'only what is in scope and pending, up to the edit that was shown')
  ok(wait(function() return notes[#notes] == 'aic: accepted 1, skipped 1 (changed since you saw them): app/export · accepted: app/log_in' end),
    'one notice says what was accepted, and what was not: ' .. flat(notes))
  vim.fn.delete(log)
  vim.cmd('Aic accept')
  ok(wait(function() return #calls('^review') == 2 end), ':Aic accept: the same')
  -- earlier turns: what is still to be decided of them does not go when another turn starts
  local early = turn({ entry(concept('app/log_in', 2), 'outside', { e('t-1', 'auth.js', 3, 4, 'auth.js:login', 'outside') }, { added = 4 }),
    entry(concept('app/export', 6), 'in', { e('t-6', 'auth.js', 35, 35, 'auth.js:export', 'in') }, { added = 5 }) }, {},
    { turn = 4, last = false, running = false, session_id = 'S1', title = 'Lock the login', prompt = 'Before that' })
  local now_empty = turn({ LOGIN }, {}, { last = true })
  local t2_next = turn({}, {}, { turn = 3, last = true, running = false, session_id = 'T2', title = other.title, prompt = 'a task ended' })
  local t2_early = vim.tbl_extend('force', other, { last = false })
  answer(now_empty, nil, { early, t2_next, t2_early })
  mod.refresh(true)
  ok(wait(function() return (marks(docbuf)[6] or ''):find('+5', 1, true) ~= nil end), 'the marks of earlier turns stay')
  eq((marks(docbuf)), { [2] = '+4 -3 outside [Lock the] t4 +12 -3 outside [Export] +12 -3 [Lock the] t7',
    [6] = '+5 -3 [Lock the] +12 -3 [Export]' }, 'the turn is named only where one session has two marks on a concept')
  ok(st.get():find('2 concepts · 2 outside', 1, true) ~= nil, 'they count in the statusline: ' .. st.get())
  t = titles(actions(docbuf, 2))
  ok(vim.tbl_contains(t, 'Accept log_in [Lock the login] t4 (+4 -3 outside)') and vim.tbl_contains(t, 'Accept log_in [Lock the login] t7 (+12 -3)'),
    'and have their decisions: ' .. flat(t))
  vim.fn.delete(log)
  do_action(docbuf, 2, 'Accept log_in [Lock the login] t4')
  ok(wait(function() return #calls('^review') == 1 end), '(accepted)')
  eq(calls('^review'), { 'review accept --session S1 --turn 4 --concept=app/log_in --doc app --seen=t-1' }, 'on the turn they are of')
  vim.fn.delete(log)
  write(bin_dir .. '/bulk.S1.json', '{"accepted": ["a"], "skipped": []}')
  write(bin_dir .. '/bulk.T2.json', '{"accepted": ["b"], "skipped": []}')
  shown, picks, notes = {}, { 'Accept all' }, {}
  vim.cmd('Aic turn')
  ok(wait(function() return #calls('^review') == 3 end), ':Aic turn, accept all: a call for each turn that has some')
  eq(shown[1], { prompt = 'aic: turn 7 (running) of [Lock the], turn 3 of [Export], and 4 from before', rows = { 'Accept all 3 in scope',
    '+4 -3 outside  app/log_in, by worker [Lock the login], turn 4', '+12 -3 outside  app/log_in, by worker [Export everything as CSV files], turn 2',
    '+12 -3  app/log_in, by worker [Lock the login]', '+5 -3  app/export, by worker [Lock the login], turn 4',
    '+12 -3  app/export, by worker [Export everything as CSV files], turn 2' } }, 'the picker: the last turns, and what is left of those before')
  local by_turn = calls('^review')
  table.sort(by_turn)
  eq(by_turn, { 'review accept --in-scope --session S1 --turn 4 --seen={"concept:app:app/export":"t-6"} --json',
    'review accept --in-scope --session S1 --turn 7 --seen={"concept:app:app/log_in":"t-2"} --json',
    'review accept --in-scope --session T2 --turn 2 --seen={"concept:app:app/export":"u-1"} --json' }, 'each its own session and turn')
  ok(wait(function() return (notes[#notes] or ''):find('aic: accepted 3', 1, true) ~= nil end), 'one notice: ' .. flat(notes))
  -- a file only an earlier turn edited, with nothing else open
  local early_only = turn({ entry(concept('app/log_in', 2), 'outside', { e('t-1', 'auth.js', 3, 4, 'auth.js:login', 'outside') }) }, {},
    { turn = 4, last = false, running = false, session_id = 'S1', title = 'Lock the login' })
  answer(turn({}, {}, { last = true }), nil, { early_only })
  trace({ id = 'p-next', seq = 900, ts = ts, kind = 'prompt', turn = 8, text = 'And now something else' })
  ok(wait(function() return marks(docbuf)[2] == '+12 -3 outside' end), 'a new turn began: the mark is there, with no name or turn (one session, one mark)')
  vim.cmd('silent bwipeout! ' .. docbuf)
  mod.refresh(true)
  vim.cmd.edit(root .. '/auth.js')
  authbuf = api.nvim_get_current_buf()
  ok(wait(function() return #diags(authbuf) == 1 end), 'without the doc open, its file still shows it')
  vim.cmd.edit(root .. '/.aic/docs/app.aic')
  docbuf = api.nvim_get_current_buf()
  ok(wait(function() return marks(docbuf)[2] ~= nil end), '(the doc again)')

  -- where there is nothing to decide, the menu says so (what is typed next goes to it, not to the doc)
  local function menu(buf, line)
    api.nvim_set_current_buf(buf)
    api.nvim_win_set_cursor(0, { line, 0 })
    shown, picks = {}, {}
    vim.lsp.buf.code_action()
    wait(function() return #shown > 0 end)
    return shown[1] and flat(shown[1].rows) or ''
  end
  local nothing = 'No AI change to decide on here (1 elsewhere: :Aic turn)'
  ok(menu(docbuf, 4):find(nothing, 1, true) ~= nil, 'on another concept: ' .. menu(docbuf, 4))
  ok(menu(authbuf, 15):find(nothing, 1, true) ~= nil, 'on another line of a code file')
  ok(not menu(docbuf, 2):find('No AI change', 1, true), 'not where there is one: ' .. menu(docbuf, 2))
  picks = { nothing }
  shown = {}
  api.nvim_set_current_buf(docbuf)
  api.nvim_win_set_cursor(0, { 4, 0 })
  picks = { nothing }
  vim.lsp.buf.code_action()
  ok(wait(function() return #shown >= 2 and shown[2].prompt:find('aic: turn 7', 1, true) ~= nil end), 'picking it lists the changes: ' .. flat(shown[2]))

  -- a session that ended, and a put back the worker did not do
  local past = turn({ entry(concept('app/log_in', 2), 'in', { e('t-9', 'plain.js', 2, 2, 'plain.js:p', 'in') }, { added = 6 }),
    entry(concept('app/export', 6), 'in', { e('t-6', 'auth.js', 35, 35, 'auth.js:export', 'in') }, { added = 7, declined = true }) }, {},
    { turn = 2, last = true, running = false, ended = true, session_id = 'OLD', title = 'Yesterday' })
  answer(turn({}, {}, { last = true }), nil, { past })
  mod.refresh(true)
  ok(wait(function() return vim.deep_equal((marks(docbuf)), { [2] = '+6 -3 [Yesterday]', [6] = '+7 -3, put back declined [Yesterday]' }) end),
    'both are marked: ' .. flat((marks(docbuf))))
  eq(titles(mod.actions(docbuf, 6, 6)), { 'Accept export [Yesterday, ended] (+7 -3, put back declined)',
    'No put back of export [Yesterday, ended]: its session has ended', 'Ask about this change to export [Yesterday, ended] (separate AI)',
    'Show the diff of export [Yesterday, ended]' }, 'the decisions: no put back, and why')
  vim.fn.delete(log)
  notes = {}
  do_action(docbuf, 6, 'No put back of export')
  eq({ notes, #calls('^review') }, { { "aic: export can't be put back: [Yesterday, ended] made it, and that session has ended. Undo it yourself, or ask another worker" }, 0 },
    'picking that says it')
  do_action(docbuf, 6, 'Accept export')
  ok(wait(function() return #calls('^review') == 1 end), '(accepted)')
  eq(calls('^review'), { 'review accept --session OLD --turn 2 --concept=app/export --doc app --seen=t-6' }, 'it can be accepted')
  vim.fn.delete(log)
  notes = {}
  write(bin_dir .. '/bulk.OLD.json', '{"accepted": ["app/log_in"], "skipped": ["app/export"]}')
  vim.cmd('Aic accept')
  ok(wait(function() return #calls('^review') == 1 end), '(all accepted)')
  eq(calls('^review'), { 'review accept --in-scope --session OLD --turn 2 --seen={"concept:app:app/log_in":"t-9"} --json' },
    'accepting all leaves out what they asked to put back')
  ok(wait(function() return notes[#notes] == 'aic: accepted 1 · accepted: app/log_in' end), 'and does not call it changed: ' .. flat(notes))
  -- what the list leaves out is said before any other note
  local cut = turn({}, {}, { last = true, notes = { 'a note', 'another', '2 more earlier turns have undecided changes: only the 10 newest are listed' } })
  answer(cut, nil, { past })
  notes, picks = {}, {}
  vim.cmd('Aic turn')
  ok(wait(function() return vim.tbl_contains(notes, 'aic: (1 of 3 notes, `aic turn` has them all) 2 more earlier turns have undecided changes: only the 10 newest are listed') end),
    'the turns left out: ' .. flat(notes))
  -- its files show it, with no doc open and nothing done by the attached session
  vim.cmd('silent bwipeout! ' .. docbuf)
  write(root .. '/.aic/sessions/OLD/trace.jsonl', '{"id":"o","kind":"prompt","turn":2,"text":"x","seq":1,"ts":1}\n')
  local seen_as = vim.deepcopy(past)
  seen_as.concepts[1].scope, seen_as.concepts[1].edits[1].scope = 'outside', 'outside'
  answer(turn({}, {}, { last = true }), nil, { seen_as })
  vim.cmd.edit(root .. '/plain.js')
  local plain = api.nvim_get_current_buf()
  mod.refresh() -- (as when that session's record changes)
  ok(wait(function() return #diags(plain) == 1 end), 'a file only the ended session changed shows it')
  vim.cmd.edit(root .. '/.aic/docs/app.aic')
  docbuf = api.nvim_get_current_buf()
  ok(wait(function() return marks(docbuf)[2] ~= nil end), '(the doc again)')
  vim.fn.delete(root .. '/.aic/sessions/OLD', 'rf')

  -- a long trace of another session: read a bit at a time
  local big = {}
  for i = 1, 6000 do
    big[i] = vim.json.encode({ id = 'b' .. i, seq = i, ts = ts, kind = 'tool', turn = 1, tool = 'Read', title = ('x'):rep(300) })
  end
  table.insert(big, vim.json.encode({ id = 'long', seq = 7000, ts = ts, kind = 'text', turn = 1, text = ('y'):rep(200000) }))
  write(root .. '/.aic/sessions/BIG/trace.jsonl', table.concat(big, '\n') .. '\n')
  local worst, last = 0, vim.uv.hrtime()
  local beat = vim.uv.new_timer()
  beat:start(0, 1, vim.schedule_wrap(function()
    local at = vim.uv.hrtime()
    worst, last = math.max(worst, (at - last) / 1e6), at
  end))
  local t0 = vim.uv.hrtime()
  local other_big = state.other('BIG')
  local first = (vim.uv.hrtime() - t0) / 1e6
  ok(other_big.reading and #other_big.events < 6001, ('the first read returns after %.1f ms, with %d events'):format(first, #other_big.events))
  ok(wait(function() return not other_big.reading end), 'the rest follows')
  beat:close()
  eq({ #other_big.events, other_big.by_id.long and #other_big.by_id.long.text }, { 6001, 200000 }, 'all of it, lines longer than a bit too')
  ok(first < 60 and worst < 60, ('the editor is never held for long: %.1f ms at most, 2 MB read'):format(worst))
  vim.fn.delete(root .. '/.aic/sessions/BIG', 'rf')

  -- tags: at most 12 cells, unique
  local alike = function(sid, title)
    return turn({ entry(concept('app/log_in', 2), 'in', { e('z', 'auth.js', 3, 4, 'x', 'in') }) }, {}, { session_id = sid, title = title })
  end
  for _, c in ipairs({ { 'Two-line reply confirmation', 'Export as CSV', '[Two-line]', '[Export as]' },
    { 'Two-line reply confirmation', 'Two-line replies', '[S1]', '[T2-abcde]' }, { 'Internationalization', '[aic] Please build', '[Internation…]', '[Please build]' },
    { 'Same', 'Same', '[S1]', '[T2-abcde]' } }) do
    answer(alike('S1', c[1]), nil, { alike('T2-abcdefgh', c[2]) })
    mod.refresh(true)
    local want_marks = ('+12 -3 %s +12 -3 %s'):format(c[3], c[4])
    ok(wait(function() return marks(docbuf)[2] == want_marks end), ('"%s", "%s": %s'):format(c[1], c[2], marks(docbuf)[2]))
  end
  local none = vim.deepcopy(FULL)
  none.concepts[1].review = 'accepted'
  answer(none)
  mod.refresh(true)
  ok(wait(function() return marks(docbuf)[2] == '+12 -3 ✓' end), 'one session left: no name in the marks')
  vim.fn.delete(log)
  vim.cmd('Aic accept')
  vim.wait(150)
  eq({ #calls('^review'), notes[#notes] }, { 0, 'aic: nothing in scope is still to accept' }, 'outside, near and unknown are never accepted this way')
  single('several sessions')
  vim.fn.delete(root .. '/.aic/workers', 'rf')
  require('aic.submit').kept = {}
end)

-------------------------------------------------------------------------
section('the watcher', function()
  local backend = require('aic.backend')
  local pid = vim.uv.os_getpid() -- (a live process that is no watcher: this one)
  local started = vim.split(read('/proc/self/stat'):match('.*%)%s*(.*)'), ' ')[20]
  local other = vim.system({ 'sh', '-c', 'read x', 'watch' }, { stdin = true }) -- (a live one with `watch` in its command)
  for _, c in ipairs({ { '', true, 'none' }, { pid .. '\n' .. started .. '\n', false, 'it runs' },
    { pid .. '\n12345\n', true, 'its pid is another program\'s now' }, { ('%d\n1\n'):format(2 ^ 22 + 1), true, 'it is gone' },
    { tostring(pid), true, 'an older aic\'s file, and another program' }, { tostring(other.pid), false, 'an older aic\'s, and it runs' } }) do
    backend.stop_watch()
    backend.stopping = nil
    vim.wait(200)
    write(root .. '/.aic/watch.pid', c[1])
    vim.fn.delete(log)
    backend.ensure_watch(root)
    vim.wait(200)
    eq(#calls('^watch') == 1, c[2], (c[2] and 'started: ' or 'not started: ') .. c[3])
  end
  other:kill('sigkill')
  os.remove(root .. '/.aic/watch.pid')
  for _, c in ipairs({ { false, 0, 'an open concept doc without a live session starts none' }, { true, 1, 'with one: it is followed at once' } }) do
    backend.stop_watch()
    backend.stopping = nil
    vim.wait(200)
    vim.fn.delete(root .. '/.aic/workers', 'rf')
    if c[1] then
      vim.fn.mkdir(root .. '/.aic/workers', 'p')
      write(root .. '/.aic/workers/S1.json', vim.json.encode({ session_id = 'S1', state = 'idle', pid = pid }))
    end
    vim.fn.delete(log)
    require('aic.turn').refresh(true)
    vim.wait(700)
    eq(#calls('^watch'), c[2], c[3])
  end
  vim.fn.delete(root .. '/.aic/workers', 'rf')
end)

section('with the real aic', function()
  local s3 = root .. '/.aic/sessions/S3'
  local function unit(f)
    return { id = f .. ':<module>', file = f, symbol = '<module>', start = 1, ['end'] = 40, kind = 'file', test = false }
  end
  local concepts = {}
  for i, key in ipairs({ 'app', 'app/log_in', 'app/log_in/count_failures', 'app/notes', 'app/notes/share', 'app/export' }) do
    local code = key == 'app/log_in' and { 'auth.js:<module>' } or key == 'app/notes' and { 'util.js:<module>' } or {}
    concepts[i] = { key = key, parent_key = key:match('^(.*)/[^/]+$') or vim.NIL, line = i, text = vim.trim(DOC[i]), note = '',
      status = 'ok', message = '', code = code, tests = {}, spans = {} }
  end
  write(root .. '/.aic/concepts/app.index.json', vim.json.encode({ concepts = concepts, symbols = { unit('auth.js'), unit('util.js') } }))
  local at = os.time()
  local function put(ev)
    write(s3 .. '/trace.jsonl', vim.json.encode(ev) .. '\n', 'ab')
  end
  put({ id = 'p', seq = 1, ts = at, kind = 'prompt', turn = 1, text = '[aic] Please build this.' })
  put(edit('r-1', 'auth.js', 3, { '-old', '+line_3' }, { ts = at + 1, done = at + 1 }))
  put(edit('r-2', 'util.js', 5, { '+line_5', '+line_6' }, { ts = at + 2, done = at + 2 }))
  write(s3 .. '/scopes.json', vim.json.encode({ { at = at, header = '[aic] Please build this.', prompt = 'build', doc = 'app',
    keys = { 'app/log_in' }, own = { 'auth.js:<module>' }, tests = {}, near = {}, files = { ['auth.js'] = { 'auth.js:<module>' },
      ['util.js'] = { 'util.js:<module>' } } } }))
  write(root .. '/.aic/workers/S3.json', vim.json.encode({ session_id = 'S3', state = 'busy', updated = at }))
  write(root .. '/.aic/current', 'S3')
  write(bin_dir .. '/real', '')
  status('S3')
  state.resolve()
  if not wait(function() return (marks(docbuf))[4] == '+2 -0 outside' end, 10000) then
    local r = vim.system({ bin, 'turn', '--json' }, { cwd = root, text = true }):wait()
    error('no marks from the real `aic turn`: ' .. r.stdout .. r.stderr)
  end
  eq((marks(docbuf)), { [2] = '+1 -1', [4] = '+2 -0 outside' }, 'one in what was asked, one outside')
  api.nvim_set_current_buf(docbuf)
  do_action(docbuf, 4, 'Accept notes')
  ok(wait(function() return marks(docbuf)[4] == '+2 -0 ✓' end, 10000), 'accepted for real: ' .. flat(notes[#notes]))
  do_action(docbuf, 4, 'Undo accepting')
  ok(wait(function() return marks(docbuf)[4] == '+2 -0 outside' end, 10000), 'and undone')
  typed = 'not asked for'
  do_action(docbuf, 4, 'Put back notes')
  ok(wait(function() return api.nvim_buf_get_name(0) == 'aic://preview' end, 10000), 'the real put-back prompt is in the preview')
  local text = table.concat(api.nvim_buf_get_lines(0, 0, -1, false), '\n')
  ok(text:find('util.js:5-6', 1, true) and text:find('not asked for', 1, true), 'with the change and the reason')
  api.nvim_set_current_buf(docbuf)
  eq(#calls('^submit'), 0, 'left: nothing more was sent')
  os.remove(bin_dir .. '/real')
end)

section('overall', function()
  single('after everything')
  ok(vim.deep_equal(api.nvim_buf_get_lines(docbuf, 0, -1, false), DOC) and read(root .. '/.aic/docs/app.aic') == table.concat(DOC, '\n') .. '\n',
    'the doc is as it was')
  eq(vim.tbl_filter(function(l) return l:find('^submit') and l:find('now') end, calls('.')), {}, 'nothing was sent now')
  eq(vim.v.errmsg, '', 'v:errmsg is empty')
end)

vim.cmd('silent! %bwipeout!')
for _, c in ipairs(vim.lsp.get_clients()) do
  c:stop(true)
end
require('aic.backend').stop_watch()
for _, d in ipairs({ root, bin_dir, vim.env.TMUX_TMPDIR }) do
  vim.fn.delete(d, 'rf')
end
io.stdout:write(failures == 0 and 'all passed\n' or (failures .. ' failed\n'))
os.exit(failures == 0 and 0 or 1)
