-- Headless end-to-end test of sending (lua/aic/submit.lua) and of reviewing what two live sessions did (turn.lua): the
-- real bin/aic and `aic watch`, a fake `claude` in real tmux panes, on a tmux server of its own (killed after). No model
-- is called.
-- Run from aic/nvim:
--   nvim --headless -u NONE -l tests/send_e2e.lua
local plugin_dir = vim.fn.fnamemodify(debug.getinfo(1, 'S').source:sub(2), ':p:h:h')
local aic_dir = vim.fn.fnamemodify(plugin_dir, ':h')
vim.opt.rtp:prepend(plugin_dir)
vim.o.swapfile, vim.o.shadafile, vim.o.columns, vim.o.lines = false, 'NONE', 200, 50
vim.cmd('filetype plugin on')
vim.cmd.runtime('plugin/aic.lua')

local api = vim.api
local failures = 0
local function ok(cond, msg)
  failures = failures + (cond and 0 or 1)
  io.stdout:write((cond and 'ok   - ' or 'FAIL - ') .. msg .. '\n')
end
local function wait(fn, ms)
  return vim.wait(ms or 15000, fn, 20)
end
local function write(path, text)
  vim.fn.mkdir(vim.fn.fnamemodify(path, ':h'), 'p')
  local f = assert(io.open(path .. '.new', 'wb'))
  f:write(text)
  f:close()
  assert(os.rename(path .. '.new', path))
end
local function read(path)
  local f = io.open(path, 'rb')
  local s = f and f:read('*a') or ''
  if f then
    f:close()
  end
  return s
end

local tmp = vim.fn.resolve(vim.fn.tempname())
local root, bin = tmp .. '/proj', tmp .. '/bin'
vim.fn.mkdir(tmp .. '/tmux', 'p', 448)
vim.env.HOME, vim.env.TMUX_TMPDIR = tmp, tmp .. '/tmux'
for _, v in ipairs({ 'XDG_STATE_HOME', 'XDG_CACHE_HOME', 'XDG_CONFIG_HOME' }) do
  vim.env[v] = tmp .. '/' .. v
end
vim.env.PATH = bin .. ':' .. vim.env.PATH
vim.env.TMUX, vim.env.TMUX_PANE = nil, nil

-- asks for trust (until a line is typed), then reports through the real hook and shows BIN/dialog-<sid> while that is
-- there, else an input box with what was typed since; all that is typed goes to BIN/typed-<sid>, and at each Enter
-- to its transcript, BIN/<sid>.jsonl
write(bin .. '/claude', ([[#!/usr/bin/env python3
import datetime, json, os, re, select, subprocess, sys, termios
here = os.path.dirname(os.path.abspath(sys.argv[0]))
sid = sys.argv[sys.argv.index("--session-id") + 1]
with open(os.path.join(here, "log"), "a") as f:
    f.write(sid + "\n")
print(" Trust this folder?\n \u276f No, exit", flush=True)
sys.stdin.readline()
print("\x1b[2J\x1b[HClaude Code", flush=True)
subprocess.run(["%s"], input=json.dumps({"hook_event_name": "SessionStart", "session_id": sid, "cwd": os.getcwd(),
                                         "transcript_path": os.path.join(here, sid + ".jsonl")}).encode())
t = termios.tcgetattr(0)
t[3] &= ~(termios.ICANON | termios.ECHO)
termios.tcsetattr(0, termios.TCSANOW, t)
dialog, typed, was, n = os.path.join(here, "dialog-" + sid), "", None, 0
while True:
    text = open(dialog).read() if os.path.exists(dialog) else "some output\n%%s\n\u276f\u00a0%%s\n%%s" %% ("\u2500" * 40, typed, "\u2500" * 40)
    if text != was:
        print("\x1b[2J\x1b[H" + text, end="", flush=True)
        was = text
    if select.select([0], [], [], 0.02)[0]:
        got = os.read(0, 65536).decode()
        typed += got
        with open(os.path.join(here, "typed-" + sid), "a") as f:
            f.write(got)
        if got in "\r\n":  # (Enter: Claude Code records what it was sent)
            n += 1
            with open(os.path.join(here, sid + ".jsonl"), "a") as f:
                f.write(json.dumps({"type": "user", "uuid": "f%%d" %% n, "message": {"role": "user", "content":
                    re.sub("\x1b[[]20[01]~", "", typed).strip()}, "timestamp":
                    datetime.datetime.now(datetime.timezone.utc).isoformat()}, ensure_ascii=False) + "\n")
            typed = ""
]]):format(aic_dir .. '/bin/aic-hook'))
vim.fn.setfperm(bin .. '/claude', 'rwxr-xr-x')
write(root .. '/.aic/docs/spec.md', '# Spec\n')
write(root .. '/app.py', 'x = 1\n')
local made = vim.system({ 'python3', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); from aic import worker; '
  .. 'worker.init(sys.argv[2], sys.argv[1] + "/bin/aic")', aic_dir, root }, { text = true }):wait()
assert(made.code == 0, made.stderr)

local server = 'aicd2c-' .. vim.uv.os_getpid()
local function tmux(...)
  return vim.trim(vim.system({ 'tmux', '-L', server, '-f', '/dev/null', ... }, { text = true }):wait().stdout)
end

local notes, picks, shown = {}, {}, {}
vim.notify = function(m)
  table.insert(notes, m)
end
vim.ui.select = function(items, o, cb)
  shown = vim.tbl_map(o.format_item or tostring, items)
  local want = table.remove(picks, 1)
  for i, row in ipairs(shown) do
    if want and row:find(want, 1, true) then
      return cb(items[i], i)
    end
  end
  cb(nil)
end
local function said(want)
  return vim.iter(notes):any(function(n) return n:find(want, 1, true) ~= nil end)
end

local function typed_to(sid)
  return read(bin .. '/typed-' .. sid)
end

local function run()
  tmux('new-session', '-d', '-s', 'human', 'cat')
  vim.env.TMUX = tmux('display', '-p', '#{socket_path},#{pid},0')
  require('aic').setup({ aigource = '/bin/false' })
  local state, submit, status = require('aic.state'), require('aic.submit'), require('aic.status')
  vim.cmd.edit(root .. '/app.py')
  local code = api.nvim_get_current_buf()
  ok(wait(function() return state.root == root and state.status ~= nil end), 'the project is found, with no worker')
  local function open()
    return api.nvim_buf_get_name(0) == 'aic://preview'
  end
  local function banner()
    local m = api.nvim_buf_get_extmarks(0, api.nvim_create_namespace('aic_preview'), 0, -1, { details = true })[1]
    return m and m[4].virt_lines and m[4].virt_lines[1][1][1] or ''
  end
  local function prompt(text)
    submit.render({ prompt = 'message', doc = 'spec', input = text })
    ok(wait(open), 'preview of "' .. text .. '": ' .. banner():sub(1, 60))
  end
  local function claudes()
    return vim.split(vim.trim(read(bin .. '/log')), '\n', { trimempty = true })
  end
  local typed = typed_to
  local function trust()
    for _, l in ipairs(vim.split(tmux('list-panes', '-a', '-F', '#{pane_id} #{window_name}'), '\n')) do
      local pane = l:match('^(%S+) claude')
      if pane and tmux('capture-pane', '-p', '-t', pane):find('Trust this folder', 1, true) then
        tmux('send-keys', '-t', pane, 'Enter') -- (the human's own key)
      end
    end
  end

  -- no worker, and the new claude asks for trust: one :w
  prompt('first words')
  ok(banner():find('to a new claude', 1, true) ~= nil, 'to a new claude')
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 1 end) and api.nvim_get_current_buf() == code, 'trust is asked: back in the code, it waits')
  ok(said('the new claude asks whether you trust this folder'), 'said: ' .. notes[#notes])
  vim.cmd('Aic worker')
  ok(wait(function() return said('tmux attach -t human') or said('attach') end), ':Aic worker: ' .. notes[#notes])
  -- taken back while the claude starts, and sent again: the same claude
  vim.cmd('Aic preview')
  ok(wait(open) and table.concat(api.nvim_buf_get_lines(0, 0, -1, false), '\n'):find('first words', 1, true) ~= nil, 'taken back: the text is there')
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 1 end), 'sent again: waits for the same question')
  trust()
  ok(wait(function() return #claudes() > 0 and typed(claudes()[1]):find('first words', 1, true) ~= nil end, 30000), 'trusted: it arrives by itself')
  ok(#claudes() == 1, 'one claude was started: ' .. #claudes())
  local one = claudes()[1]
  ok(wait(function() return state.sid == one and #submit.kept == 0 end), 'it is the attached one; nothing is left')

  -- a permission dialog
  write(bin .. '/dialog-' .. one, '● I run the tests now.\n────────────────────\n Bash command\n\n   make test\n   Run the tests\n\n'
    .. ' Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel · Tab to amend\n')
  vim.wait(300)
  for _, text in ipairs({ 'second words', 'third words', 'fourth words' }) do
    prompt(text)
    vim.cmd('write')
    ok(wait(function() return not open() end), 'waits: ' .. notes[#notes])
  end
  ok(status.get():find('3 waiting', 1, true) ~= nil, 'statusline: ' .. status.get())
  submit.kept = { submit.kept[2], submit.kept[3], submit.kept[1] } -- (reopen the one whose process waits)
  picks = { 'waits' }
  vim.cmd('Aic preview')
  ok(wait(open) and table.concat(api.nvim_buf_get_lines(0, 0, -1, false), '\n'):find('second words', 1, true) ~= nil, 'the first is taken back')
  api.nvim_set_current_buf(code)
  vim.wait(700)
  ok(not typed(one):find('second words', 1, true) and not typed(one):find('third words', 1, true), 'nothing was typed into the dialog')
  os.remove(bin .. '/dialog-' .. one)
  ok(wait(function() return typed(one):find('fourth words', 1, true) ~= nil and submit.waiting() == 0 end, 30000), 'answered: the others arrive')
  local got = typed(one)
  ok((got:find('third words', 1, true) or 1e9) < got:find('fourth words', 1, true), 'in order')
  ok(not got:find('second words', 1, true) and #submit.kept == 1, 'and the one taken back did not: it is a draft')
  local _, n = got:gsub('third words', '')
  ok(n == 1, 'each once')

  -- one more claude, for another prompt
  prompt('for the other')
  ok(banner():find(one:sub(1, 8), 1, true) ~= nil, 'names the running one: ' .. banner():sub(1, 60))
  picks = { '+ a new claude' }
  api.nvim_feedkeys(vim.keycode('<C-g>'), 'x', false)
  ok(wait(function() return banner():find('to a new claude', 1, true) ~= nil end), '<C-g>: ' .. vim.inspect(shown))
  vim.cmd('write')
  ok(wait(function() return submit.waiting() == 1 end), 'it asks for trust as well')
  trust()
  ok(wait(function() return #claudes() == 2 and typed(claudes()[2]):find('for the other', 1, true) ~= nil end, 30000), 'the second claude gets it')
  ok(not typed(one):find('for the other', 1, true), 'the first does not')
  ok(wait(function() return submit.waiting() == 0 end), '(settled)')
  vim.wait(500)
  ok(state.sid == one, 'and the first stays the attached one')
  prompt('to the second')
  picks = { claudes()[2]:sub(1, 8) }
  api.nvim_feedkeys(vim.keycode('<C-g>'), 'x', false)
  ok(wait(function() return banner():find(claudes()[2]:sub(1, 8), 1, true) ~= nil end), '<C-g> lists both: ' .. vim.inspect(shown))
  vim.cmd('write')
  ok(wait(function() return typed(claudes()[2]):find('to the second', 1, true) ~= nil end, 30000) and not typed(one):find('to the second', 1, true),
    'sent there, not to the attached one')
  ok(wait(function() return not open() end), '(back)')
  ok(#api.nvim_tabpage_list_wins(0) == 1 and #api.nvim_list_tabpages() == 1 and vim.v.errmsg == '', 'one tab, one window, no error: ' .. vim.v.errmsg)
end

-- what two live sessions did, turn after turn: their transcripts are written here, `aic watch` reads them
local function review()
  local state, turn = require('aic.state'), require('aic.turn')
  local sids = vim.split(vim.trim(read(bin .. '/log')), '\n')
  local one, two = sids[1], sids[2]
  local n = 0
  local function rec(sid, r)
    n = n + 1
    local s, us = vim.uv.gettimeofday()
    r.uuid, r.timestamp = 'u' .. n, os.date('!%Y-%m-%dT%H:%M:%S', s) .. ('.%06d+00:00'):format(us)
    local f = assert(io.open(bin .. '/' .. sid .. '.jsonl', 'ab'))
    f:write(vim.json.encode(r) .. '\n')
    f:close()
  end
  local function ask(sid, text)
    rec(sid, { type = 'user', message = { role = 'user', content = text } })
  end
  -- line `at` of `file` becomes `new`, by an Edit of `sid`
  local function edit(sid, file, at, new)
    n = n + 1
    local id, path = 'c' .. n, root .. '/' .. file
    rec(sid, { type = 'assistant', message = { role = 'assistant', content = { { type = 'tool_use', id = id, name = 'Edit',
      input = { file_path = path } } } } })
    local lines = vim.split(read(path), '\n')
    local old = lines[at]
    lines[at] = new
    write(path, table.concat(lines, '\n'))
    rec(sid, { type = 'user', toolUseResult = { filePath = path, structuredPatch = { { newStart = at, newLines = 1,
      lines = { '-' .. old, '+' .. new } } } }, message = { role = 'user', content = { { type = 'tool_result', tool_use_id = id,
      content = 'ok' } } } })
  end
  local doc = { 'app', '    log_in', '    notes', '    export' }
  local file = {}
  for i = 1, 30 do
    file[i] = 'const line_' .. i .. ' = ' .. i
  end
  write(root .. '/auth.js', table.concat(file, '\n') .. '\n')
  write(root .. '/util.js', table.concat(file, '\n') .. '\n')
  write(root .. '/.aic/docs/app.aic', table.concat(doc, '\n') .. '\n')
  local concepts, units = {}, {}
  for i, key in ipairs({ 'app', 'app/log_in', 'app/notes', 'app/export' }) do
    local code = key == 'app/log_in' and { 'auth.js:<module>' } or key == 'app/notes' and { 'util.js:<module>' } or {}
    concepts[i] = { key = key, parent_key = key:match('^(.*)/[^/]+$') or vim.NIL, line = i, text = vim.trim(doc[i]), note = '',
      status = 'ok', message = '', code = code, tests = {}, spans = {} }
  end
  for i, f in ipairs({ 'auth.js', 'util.js' }) do
    units[i] = { id = f .. ':<module>', file = f, symbol = '<module>', start = 1, ['end'] = 30, kind = 'file', test = false }
  end
  write(root .. '/.aic/concepts/app.index.json', vim.json.encode({ concepts = concepts, symbols = units }))
  rec(one, { type = 'ai-title', aiTitle = 'Lock the login after five' })
  rec(two, { type = 'ai-title', aiTitle = 'Export everything as CSV' })
  vim.wait(1500) -- (the watcher takes its first look at the files)
  local header = '[aic] Please build this.'
  write(root .. '/.aic/sessions/' .. one .. '/scopes.json', vim.json.encode({ { at = os.time(), header = header, prompt = 'build',
    doc = 'app', keys = { 'app/log_in' }, own = { 'auth.js:<module>' }, tests = {}, near = {},
    files = { ['auth.js'] = { 'auth.js:<module>' }, ['util.js'] = { 'util.js:<module>' } } } }))
  ask(one, header)
  ask(two, 'Export it')
  edit(one, 'auth.js', 3, 'const line_3 = "locked"')
  edit(one, 'util.js', 5, 'const line_5 = "by one"')
  edit(two, 'auth.js', 20, 'const line_20 = "csv"')

  vim.cmd.edit(root .. '/.aic/docs/app.aic')
  local buf = api.nvim_get_current_buf()
  local ns = api.nvim_create_namespace('aic_turn')
  local function marks()
    local out = {}
    for _, m in ipairs(api.nvim_buf_get_extmarks(buf, ns, 0, -1, { details = true })) do
      out[m[2] + 1] = vim.trim(table.concat(vim.tbl_map(function(c) return c[1] end, m[4].virt_text)))
    end
    return out
  end
  local function shows(want, msg)
    local same = wait(function() return vim.deep_equal(marks(), want) end, 20000)
    ok(same, msg .. ': ' .. vim.inspect(marks(), { newline = ' ', indent = '' }))
  end
  local function act(line, title)
    for _, a in ipairs(turn.actions(buf, line, line)) do
      if a.title:find(title, 1, true) then
        return a.run()
      end
    end
    error('no action ' .. title .. ' in ' .. vim.inspect(vim.tbl_map(function(a) return a.title end, turn.actions(buf, line, line))))
  end
  local first = { [2] = '+1 -1 [Lock the] +1 -1 [Export]', [3] = '+1 -1 outside [Lock the]' }
  shows(first, 'what both did, each with its session')
  ask(one, 'And something else')
  ask(two, '<task-notification>done</task-notification>')
  vim.wait(2500)
  shows(first, 'both began another turn, which edited nothing: still there')
  edit(one, 'auth.js', 4, 'const line_4 = "again"')
  local t = 0 -- (what `run` sent were turns too)
  for _, ev in ipairs(state.events) do
    t = ev.kind == 'prompt' and ev.turn or t
  end
  shows({ [2] = ('+1 -1 [Lock the] t%d +1 -1 [Lock the] t%d +1 -1 [Export]'):format(t - 1, t), [3] = first[3] }, 'the same concept again: two marks, with their turns (what is in scope before what nothing judges)')
  -- decide, on earlier turns
  act(2, 'Accept log_in [Export everything as CSV]')
  act(3, 'Accept notes')
  wait(function() return #vim.tbl_filter(function(m) return m:find('^[Aa]ccepted') ~= nil end, notes) >= 2 end)
  shows({ [2] = ('+1 -1 [Lock the] t%d +1 -1 [Lock the] t%d'):format(t - 1, t) }, 'accepted: what was of earlier turns is settled')
  vim.ui.input = function(_, cb)
    cb('not like this')
  end
  act(2, 'Put back log_in [Lock the login after five] t' .. t - 1)
  ok(wait(function() return api.nvim_buf_get_name(0) == 'aic://preview' end), 'put back: the preview')
  local text = table.concat(api.nvim_buf_get_lines(0, 0, -1, false), '\n')
  ok(text:find('line_3', 1, true) and not text:find('line_4', 1, true), 'of that turn only')
  vim.cmd('write')
  ok(wait(function() return typed_to(one):find('line_3', 1, true) ~= nil end, 30000), 'it goes to its session')
  shows({ [2] = ('+1 -1, put back declined [Lock the] t%d +1 -1 [Lock the] t%d'):format(t - 1, t) },
    'its turn ended with the lines still there: to be decided again')
  ask(one, 'Do put it back')
  edit(one, 'auth.js', 3, file[3])
  local left = ('+1 -1%%s t%d +1 -1%%s t%d'):format(t + 2, t) -- (undoing it is an edit too)
  shows({ [2] = left:format(' [Lock the]', ' [Lock the]') }, 'undone: settled')
  -- the other session ends with something undecided
  edit(two, 'util.js', 9, 'const line_9 = "csv"')
  shows({ [2] = left:format(' [Lock the]', ' [Lock the]'), [3] = '+1 -1 [Export]' }, 'the other one edits')
  for _, l in ipairs(vim.split(tmux('list-panes', '-a', '-F', '#{pane_id} #{pane_pid}'), '\n')) do
    local pane, pid = l:match('^(%S+) (%d+)')
    local w = vim.json.decode(read(root .. '/.aic/workers/' .. two .. '.json'))
    if w.pid == tonumber(pid) or w.pane == pane then
      tmux('kill-pane', '-t', pane)
    end
  end
  ok(wait(function()
    turn.refresh(true)
    vim.wait(700)
    return vim.iter(turn.actions(buf, 3, 3)):any(function(a)
      return a.title == 'No put back of notes [Export everything as CSV, ended]: its session has ended'
    end)
  end), 'it ended: its change stays, and can not be put back')
  local before = #notes
  act(3, 'Accept notes [Export everything as CSV, ended]')
  ok(wait(function() return #notes > before end) and notes[#notes]:find('^[Aa]ccepted') ~= nil, 'but accepted: ' .. notes[#notes])
  shows({ [2] = left:format('', '') }, 'settled, and one session left: no name')
  picks = {}
  shown = {}
  vim.cmd('Aic turn')
  ok(wait(function() return #shown > 0 end), 'the picker: ' .. vim.inspect(shown))
  ok(state.sid == one and #api.nvim_tabpage_list_wins(0) == 1, 'one window, the first is still the attached one')
end
local good, err = xpcall(function()
  run()
  review()
end, debug.traceback)
ok(good, 'ran to the end' .. (good and '' or ':\n' .. tostring(err) .. '\n' .. vim.inspect(notes)))

require('aic.backend').stop_runs()
require('aic.backend').stop_watch()
tmux('kill-server')
vim.fn.delete(tmp, 'rf')
io.stdout:write(failures == 0 and 'all passed\n' or (failures .. ' failed\n'))
os.exit(failures == 0 and 0 or 1)
