-- Headless smoke test. Run from aic/nvim:
--   nvim --headless -u NONE -l tests/smoke.lua
local plugin_dir = vim.fn.fnamemodify(debug.getinfo(1, 'S').source:sub(2), ':p:h:h')
vim.opt.rtp:prepend(plugin_dir)
vim.o.swapfile = false
vim.o.shadafile = 'NONE'
vim.cmd.runtime('plugin/aic.lua')

local failures = 0
local function ok(cond, msg)
  if cond then
    io.stdout:write('ok   - ' .. msg .. '\n')
  else
    failures = failures + 1
    io.stdout:write('FAIL - ' .. msg .. '\n')
  end
end
local function wait(ms, fn)
  return vim.wait(ms, fn, 20)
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
local function jl(t)
  return vim.json.encode(t) .. '\n'
end
local function count(s, pat)
  return select(2, (s or ''):gsub(pat, ''))
end

-- no tmux call may reach a live server: not the one we may run in ($TMUX), not the default one
vim.env.TMUX, vim.env.TMUX_PANE = nil, nil
vim.env.TMUX_TMPDIR = vim.fn.tempname()
vim.env.XDG_STATE_HOME = vim.fn.tempname() -- (aic's per-user state: grants, backups, the expand cache)
vim.env.XDG_CACHE_HOME = vim.fn.tempname() -- (the readers engine's caches)
vim.env.XDG_CONFIG_HOME = vim.fn.tempname() -- (user reader extensions)
vim.fn.mkdir(vim.env.TMUX_TMPDIR, 'p', 448)

-- silence notifications but keep them for assertions
local notes = {}
vim.notify = function(msg)
  table.insert(notes, msg)
end

---------------------------------------------------------------------------
-- fake project
local root = vim.fn.resolve(vim.fn.tempname())
local sid = 'S1'
local dir = root .. '/.aic/sessions/' .. sid
local log = root .. '/aic.log'
vim.fn.mkdir(dir, 'p')

local app = {}
for i = 1, 30 do
  app[i] = 'line ' .. i
end
write(root .. '/src/app.js', table.concat(app, '\n') .. '\n')

local now = os.time()
write(
  dir .. '/trace.jsonl',
  jl({ id = 'e1', seq = 1, ts = now, kind = 'prompt', turn = 1, text = 'Add a greeting\nmore detail' })
    .. jl({
      id = 'e2',
      seq = 2,
      ts = now + 1,
      kind = 'tool',
      turn = 1,
      tool = 'Edit',
      title = 'Edit src/app.js:3-5',
      why = 'Insert the greeting helper',
      file = 'src/app.js',
      hunks = { { start = 3, count = 3, lines = { '-line 3', '+line 3', '+hello', '+line 5' } } },
      input = 'src/app.js',
      error = false,
    })
    .. jl({
      id = 'e3',
      seq = 3,
      ts = now + 2,
      kind = 'human',
      turn = 1,
      file = 'src/app.js',
      hunks = { { start = 10, count = 1, lines = { '-old', '+line 10' } } },
    })
    .. jl({ id = 'e4', seq = 4, ts = now + 3, kind = 'text', turn = 1, text = 'Done.' })
)
write(
  dir .. '/touched.json',
  vim.json.encode({
    ['src/app.js'] = {
      { start = 3, ['end'] = 5, event = 'e2', actor = 'worker' },
      { start = 10, ['end'] = 10, event = 'e3', actor = 'human' },
    },
  })
)
write(dir .. '/diagnostics.spec.json', vim.json.encode({ compiled_at = 1, upto_seq = 1, summary = 'old', items = {} }))
local spec_path = root .. '/.aic/docs/spec.md'
write(spec_path, '<!-- aic: compile -->\n# Spec\n\n- greet users @src/app.js:4\n- helper @src/app.js:hello\n')
write(dir .. '/seen.json', vim.json.encode({ seen = {} }))
write(dir .. '/chat.md', '## You\nhi\n\n## Compiler\nhello\n')

-- usage.json: compile 41%, ask 63%, worker with unknown window; interleaved calls
local function usage_json(ask_tokens)
  local cc, ac = {}, {}
  for i = 1, 9 do
    table.insert(cc, { ts = now - 2 * i * 60, ['in'] = 2, cache_read = 30000 + i, cache_write = 4000, out = 900, cost = 0.08, note = 'compile #' .. i })
    table.insert(ac, { ts = now - (2 * i - 1) * 60, ['in'] = 3, cache_read = 50000, cache_write = 1500, out = 1200, cost = 0.1, note = 'ask #' .. i })
  end
  return vim.json.encode({
    compile = { session_id = 'C1', model = 'claude-sonnet-5-5', ctx_tokens = 82000, ctx_window = 200000, turns = 12,
      cost_usd = 1.2, updated = now, compacted_from = 'C0abcdefgh', calls = cc },
    ask = { session_id = 'A1', model = 'claude-opus-5-5', ctx_tokens = ask_tokens or 126000, ctx_window = 200000, turns = 9,
      cost_usd = 2.85, updated = now, calls = ac },
    worker = { model = 'claude-sonnet-5-5', ctx_tokens = 106701, ctx_window = vim.NIL, turn = 21, updated = now },
    windows = { ['claude-sonnet-5-5'] = 200000 },
  })
end
write(dir .. '/usage.json', usage_json())
local quota_json = vim.json.encode({ sessions = {}, quota = {
  five_hour = 57, five_hour_resets_in = 3 * 3600 + 30 * 60 + 40,
  weekly = 15, weekly_resets_in = 6 * 86400 + 7 * 3600 + 30 * 60,
  buckets = { { id = 'fable', label = 'Fable', percent = 0, resets_in = 86400, isActive = false } },
  age_s = 30,
} })
write(root .. '/quota.json', quota_json)

local bin = root .. '/fake-aic'
write(
  bin,
  ([[#!/bin/sh
echo "$*" >> '%s'
case "$1" in
  status) printf '{"root":"%s","session_id":"%s","dir":".aic/sessions/%s","worker":{"session_id":"%s","state":"busy","pane":"%%%%9"},"hold":false,"compiling":false,"watching":true}\n' ;;
  sessions) printf '[{"session_id":"%s","updated":%d,"state":"busy","title":"greeting","pane":null,"attached":true}]\n' ;;
  watch) cat >/dev/null ;;
  prompts) if [ -f build-prompts.json ] && [ "$2" != --compiler ]; then cat build-prompts.json
  elif [ "$2" = --compiler ]; then cat <<EOT
[{"name":"ask","source":"built-in","path":"$PWD/builtin-ask.md","overrides":[],"description":"Answer a question","task":"ask","model":null},
 {"name":"compile","source":"built-in","path":"/x/compile.md","overrides":[],"description":"Compile","task":"compile","model":null},
 {"name":"explain","source":"user","path":"/x/explain.md","overrides":[],"description":"Explain simply","task":"ask","model":"sonnet"}]
EOT
  else cat <<'EOT'
[{"name":"review","source":"built-in","path":"/x/review.md","description":"Review only","header":"Review:","requires":[],"input":null,"uses_input":false,"marks_sent":false},
 {"name":"spec","source":"built-in","path":"/x/spec.md","description":"The doc","header":"Here:","requires":["changed"],"input":null,"uses_input":false,"marks_sent":true},
 {"name":"message","source":"user","path":"/x/message.md","description":"A message","header":"Read:","requires":[],"input":"Message","uses_input":true,"marks_sent":false},
 {"name":"bad","source":"project","path":"/x/bad.md","error":"template bad: unknown key"}]
EOT
  fi ;;
  render) case "$*" in
    *refuse*) echo "aic: nothing to send" >&2; exit 1 ;;
  esac
  if [ -f render.json ]; then cat render.json; exit 0; fi
  printf '{"header":"[aic] Rendered by %%s","body":"body one\\nbody two","receipt":{"prompt":"%%s","doc":"%%s","marks_sent":false,"sid":"S1"}}\n' "$4" "$4" "$6" ;;
  submit) if [ "$2" = --rendered ] && [ "$3" = - ]; then cat > rendered.json; elif [ "$2" = --rendered ]; then cp "$3" rendered.json; fi; echo "submitted to %%9: sent" ;;
  fix) prev=; for a in "$@"; do if [ "$prev" = --content-file ]; then cp "$a" fixcontent.md; fi; prev=$a; done
    if [ -f fixfail ]; then echo "aic: no diagnostics to fix in notes (compile it first)" >&2; exit 1; fi
    cat fixes.json ;;
  docs) printf '[{"name":"spec","path":".aic/docs/spec.md","mtime":%d,"compile":true,"prompt":null}]\n' ;;
  ask) case "$*" in
    *fence*) cat <<'EOT'
Here:
```lua
step one
step two
```
see @server.js:3
EOT
;;
    *) echo "**answer**" ;;
  esac ;;
  compile) if [ -f noengine ]; then echo "aic: Python is read by the readers engine, which isn't set up: run \`aic init\` (downloads tree-sitter, once)" >&2; exit 1; fi
    if [ -f hintnote ]; then echo "note: rust read generically (units + calls) — see \`aic readers\`" >&2; fi
    if [ -f queue ]; then echo "compile queued: it runs again on your latest spec when the current one finishes"; else echo "ok compile"; fi ;;
  usage) cat quota.json ;;
  compact) if [ "$2" = worker ] && [ -f refuse ]; then echo "dialog open" >&2; exit 1; fi
    echo "compacted $2 $3" ;;
  anchor) cat <<'EOT'
[{"anchor":"@log","kind":"log","path":null,"abs":null,"line":null,"end":null,"symbol":null,"exists":true,"text":"commit abc123\nAuthor: t"}]
EOT
;;
  *) echo "ok $1" ;;
esac
]]):format(log, root, sid, sid, sid, sid, now, now)
)
vim.fn.setfperm(bin, 'rwxr-xr-x')

-- anchors: a symbol target, and a git repo (one commit) for @diff
write(root .. '/server.js', '// handle is called below\nconst x = 1\nfunction handle(req) {\n  return 1\n}\n')
local function git(...)
  return vim.system({ 'git', '-c', 'user.name=t', '-c', 'user.email=t@t', ... }, { cwd = root, text = true }):wait()
end
git('init', '-q')
git('add', '-A')
git('commit', '-qm', 'init')

-- AI blame: a fake aigource (tests/fake_aigource.py) that the stub `aigource`
-- starts when the plugin finds no server; src/app.js 3-5 and 10 are AI lines
local fake_dir = vim.fn.resolve(vim.fn.tempname()) -- outside the repo
vim.fn.mkdir(fake_dir, 'p')
local aig_stub = fake_dir .. '/aigource'
write(aig_stub, ('#!/bin/sh\necho "$*" >> "$AIG_FAKE_DIR/argv"\n[ "$1" = --serve ] && exec python3 %s "$@"\nexit 0\n')
  :format(plugin_dir .. '/tests/fake_aigource.py'))
vim.fn.setfperm(aig_stub, 'rwxr-xr-x')
vim.env.AIG_SOCK_NS = 'aicsmoke' .. vim.uv.os_getpid()
vim.env.AIG_FAKE_DIR = fake_dir
vim.env.AIG_SERVE_IDLE = '3'
vim.env.CLAUDE_CONFIG_DIR = fake_dir .. '/cfg' -- blame only where Claude Code has transcripts
vim.fn.mkdir(fake_dir .. '/cfg/projects/' .. root:gsub('[^A-Za-z0-9]', '-'), 'p')
local K1, K2 = '1700000000000000\31Add a greeting', '1700000100000000\31Fix line 10'
local aig_turns = { [K1] = { slot = 2, prompt = 'Add a greeting', ts = now }, [K2] = { slot = 5, prompt = 'Fix line 10', ts = now } }
local aig_changes = { ['0'] = { turn_key = K1, tool = 'Edit', agent = 'greeting', ts = now }, ['1'] = { turn_key = K2, tool = 'Edit', agent = 'greeting', ts = now } }
local aig_spec = { [root] = { rev = 1, files = {
  ['src/app.js'] = { text = table.concat(app, '\n') .. '\n', runs = { { 2, -1 }, { 3, 0 }, { 4, -1 }, { 1, 1 }, { 20, -1 } },
    changes = aig_changes, turns = aig_turns },
} } }
local function put_aig_spec()
  write(fake_dir .. '/spec.json', vim.json.encode(aig_spec))
end
put_aig_spec()

---------------------------------------------------------------------------
vim.cmd.cd(root)
local aic = require('aic')
aic.setup({ bin = bin, aigource = aig_stub })
local state = require('aic.state')
local trace = require('aic.trace')
local view = require('aic.view')

-- One tab, one (non-floating) window, always: checked after every step below
-- that switches views or jumps.
local function solid_wins()
  return vim.tbl_filter(function(w)
    return vim.api.nvim_win_get_config(w).relative == ''
  end, vim.api.nvim_tabpage_list_wins(0))
end
local function single(what)
  ok(#vim.api.nvim_list_tabpages() == 1 and #solid_wins() == 1,
    what .. ': one tab, one window (' .. #vim.api.nvim_list_tabpages() .. ' tabs, ' .. #solid_wins() .. ' windows)')
end
-- the code window's options before any aic view was shown in it
vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
local code0 = vim.api.nvim_get_current_buf()
local function opts_now()
  return { vim.wo.foldmethod, vim.wo.wrap, vim.wo.number, vim.wo.winbar, vim.wo.signcolumn, vim.wo.linebreak }
end
local wo0 = opts_now()
-- A buffer never shown in this window gets the window's own (global) values:
-- the only way to see a view's options leak (a buffer shown before gets its
-- saved values back).
local function fresh_opts()
  vim.cmd('enew')
  local o = opts_now()
  vim.cmd('bwipeout')
  return o
end

-- open: history view in the current window
aic.open()
ok(wait(3000, function()
  return state.dir ~= nil and vim.api.nvim_get_current_buf() == trace.buf
end), 'history shown in the current window and session resolved')
ok(state.dir == dir, 'session dir resolved relative to root: ' .. tostring(state.dir))
single(':Aic')
ok(vim.wo.foldmethod == 'expr' and not vim.wo.winfixbuf, 'trace options set, window not pinned')
ok(wait(2000, function()
  return (read(log) or ''):find('watch', 1, true) ~= nil
end), '`aic watch` started')

-- trace render
local tl = vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false)
local text = table.concat(tl, '\n')
ok(tl[1]:find('^▸ Turn 1  Add a greeting') ~= nil, 'turn header: ' .. tl[1])
ok(text:find('  ● Edit src/app.js:3-5 — Insert the greeting helper', 1, true) ~= nil, 'tool line rendered')
ok(text:find('  ✎ human src/app.js:10-10', 1, true) ~= nil, 'human line rendered')
ok(text:find('  ● ◆ Done.', 1, true) ~= nil, 'text line rendered')
ok(text:find('    +hello', 1, true) ~= nil, 'hunk lines rendered')
ok(vim.bo[trace.buf].filetype == 'aictrace', 'filetype aictrace')

-- ]u navigation + mark seen
vim.api.nvim_win_set_cursor(0, { 1, 0 })
local l = trace.next_unseen(1)
ok(l and vim.api.nvim_get_current_line():find('Edit src/app.js', 1, true) ~= nil, ']u moves to unseen tool node')
ok(vim.fn.foldlevel(1) == 1 and vim.fn.foldlevel(l) == 2 and vim.fn.foldlevel(l + 1) == 2, 'fold levels: turn 1, event with details 2')
ok(vim.fn.foldclosed(1) == -1, 'turn fold open')
trace.toggle_seen()
local seen = vim.json.decode(read(dir .. '/seen.json'))
ok(vim.tbl_contains(seen.seen, 'e2'), 'seen persisted to seen.json')
ok(vim.api.nvim_get_current_line():find('○ Edit', 1, true) ~= nil, 'node shows seen glyph')
local l2 = trace.next_unseen(1)
ok(l2 and vim.api.nvim_get_current_line():find('◆ Done.', 1, true) ~= nil, ']u moves to next unseen (text)')

-- status string
require('aic.status').update()
-- fixture diagnostics (no upto_seq) predate its code events: stale
ok(aic.status() == 'aic 1● stale ⚙', 'status: ' .. aic.status())

-- watcher: append an event, trace buffer updates via fs_event
local f = io.open(dir .. '/trace.jsonl', 'ab')
f:write(jl({ id = 'e5', seq = 5, ts = now + 4, kind = 'hold', turn = 1 }))
f:close()
ok(wait(3000, function()
  return table.concat(vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false), '\n'):find('⏸ hold', 1, true) ~= nil
end), 'trace re-rendered after trace.jsonl append (watcher)')

-- quickfix from diagnostics.json
write(
  dir .. '/diagnostics.spec.json',
  vim.json.encode({
    compiled_at = 2,
    upto_seq = 5,
    summary = 'Two problems',
    items = {
      { kind = 'mismatch', severity = 'error', file = 'doc', line = 3, spec_line = 3, message = 'not done' },
      { kind = 'unspecified', severity = 'warning', file = 'src/app.js', line = 4, message = 'extra' },
    },
  })
)
ok(wait(3000, function()
  return vim.fn.getqflist({ title = 0 }).title == 'aic compile spec'
end), 'quickfix loaded from diagnostics.spec.json')
local qf = vim.fn.getqflist()
ok(#qf == 2, 'two quickfix items')
ok(qf[1] and qf[1].type == 'E' and qf[1].text == '[mismatch] not done', 'qf item 1 type/text')
ok(qf[1] and vim.api.nvim_buf_get_name(qf[1].bufnr) == spec_path, 'spec item points at spec.md')
ok(qf[2] and vim.api.nvim_buf_get_name(qf[2].bufnr) == root .. '/src/app.js' and qf[2].type == 'W', 'code item points at project file')
local spec = require('aic.doc')
ok(#vim.diagnostic.get(spec.get_buf(), { namespace = spec.ns }) == 1, 'spec inline diagnostic set (on load)')
require('aic.status').update()
ok(aic.status() == 'aic 1● 1E ⚙', 'status with error: ' .. aic.status())
ok(vim.tbl_contains(notes, 'aic compile spec: 1E 1W 0I — Two problems'), 'compile summary notified')

-- jump to code from trace -> same window; signs placed
aic.show('trace')
vim.api.nvim_win_set_cursor(0, { 1, 0 })
for i, t in ipairs(vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false)) do
  if t:find('Edit src/app.js', 1, true) then
    vim.api.nvim_win_set_cursor(0, { i, 0 })
    break
  end
end
local trace_line = vim.fn.line('.')
trace.jump()
single('trace jump')
local cbuf = vim.api.nvim_get_current_buf()
ok(vim.deep_equal(opts_now(), wo0), 'code shown after the trace keeps its own window options: ' .. vim.inspect(opts_now()))
vim.cmd([[execute "normal! \<C-o>"]])
ok(vim.api.nvim_get_current_buf() == trace.buf and vim.fn.line('.') == trace_line, '<C-o> returns to the trace line')
vim.cmd([[execute "normal! \<C-^>"]])
ok(vim.api.nvim_get_current_buf() == cbuf, '<C-^> from the trace goes back to the code')
do
  aic.show('trace')
  local o = fresh_opts()
  ok(vim.deep_equal(o, wo0), 'trace options do not leak into a fresh buffer: ' .. vim.inspect(o))
  vim.api.nvim_set_current_buf(cbuf)
end
ok(vim.api.nvim_buf_get_name(cbuf) == root .. '/src/app.js' and vim.fn.line('.') == 3, 'cursor at hunk start')
local blame = require('aic.blame')
local marks
ok(wait(5000, function()
  marks = vim.api.nvim_buf_get_extmarks(cbuf, blame.ns, 0, -1, { details = true })
  return #marks == 4
end), 'AI blame: number highlights on the AI lines (' .. #marks .. ')')
ok(marks[1] and marks[1][2] == 2 and marks[1][4].number_hl_group == 'AicTurn3' and marks[4][4].number_hl_group == 'AicTurn6',
  'their turns\' colours')
vim.api.nvim_win_set_cursor(0, { 1, 0 })
ok(blame.jump(1) == 3, ']w -> 3')
ok(blame.jump(1) == 10, ']w -> 10')
ok(blame.jump(-1) == 3, '[w -> 3')

-- gd on anchor
vim.cmd.edit(vim.fn.fnameescape(spec_path))
local an = require('aic.anchors').anchor_at('- helper @src/app.js:hello', 12)
ok(an and an.path == 'src/app.js' and an.symbol == 'hello', 'anchor parse symbol')
an = require('aic.anchors').anchor_at('- greet users @src/app.js:4.', 16)
ok(an and an.path == 'src/app.js' and an.line == 4, 'anchor parse line')
vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))

-- human edit -> human.jsonl
vim.api.nvim_buf_set_lines(cbuf, 6, 7, false, { 'changed 7', 'inserted' })
vim.cmd('silent write')
local hj = read(dir .. '/human.jsonl')
ok(hj ~= nil, 'human.jsonl written')
local ev = hj and vim.json.decode(vim.split(hj, '\n')[1])
ok(ev and ev.file == 'src/app.js', 'human event file')
ok(ev and ev.hunks[1].start == 7 and ev.hunks[1].count == 2, 'hunk start/count')
ok(ev and vim.deep_equal(ev.hunks[1].lines, { '-line 7', '+changed 7', '+inserted' }), 'hunk lines')
vim.api.nvim_buf_set_lines(cbuf, 0, 1, false, {})
vim.cmd('silent write')
local hl = vim.split(vim.trim(read(dir .. '/human.jsonl')), '\n')
local ev2 = vim.json.decode(hl[2] or 'null')
ok(ev2 and ev2.hunks[1].start == 1 and ev2.hunks[1].count == 0 and ev2.hunks[1].lines[1] == '-line 1', 'deletion hunk')

-- toggle: code <-> last aic view, in this window
aic.toggle()
ok(vim.api.nvim_get_current_buf() == spec.bufnr(), 'toggle -> last aic buffer (the spec, opened for gd above)')
aic.toggle()
ok(vim.api.nvim_get_current_buf() == cbuf, 'toggle -> back to the code')
aic.show('questions')
ok(vim.api.nvim_get_current_buf() == require('aic.chat').buf and vim.wo.wrap and not vim.wo.number, 'questions view shown')
single('questions view')
do
  local o = fresh_opts()
  ok(vim.deep_equal(o, wo0), 'questions options do not leak into a fresh buffer: ' .. vim.inspect(o))
  aic.show('questions')
end
aic.toggle()
aic.toggle()
ok(vim.api.nvim_get_current_buf() == require('aic.chat').buf, 'toggle returns to the questions view (last aic view)')
vim.cmd([[execute "normal! \<C-^>"]])
ok(vim.api.nvim_get_current_buf() == cbuf and vim.deep_equal(opts_now(), wo0), '<C-^> from questions -> code, options intact')

-- hold / continue / skill reach the backend
aic.hold()
aic.continue('go on')
vim.cmd('Aic skill')
ok(wait(3000, function()
  local s = read(log) or ''
  return s:find('hold', 1, true) and s:find('continue -- go on', 1, true) and s:find('\nskill', 1, true)
end), 'hold/continue/skill invoked backend')

-- submit: template picker -> preview (current window) -> edit -> :w sends exactly that
local pick_name = 'review'
local picker_items
vim.ui.select = function(items, o, cb)
  picker_items = vim.tbl_map(function(it)
    return o.format_item and o.format_item(it) or it
  end, items)
  for _, it in ipairs(items) do
    if type(it) == 'table' and it.name == pick_name then
      return cb(it)
    end
  end
  cb(items[1])
end
local submit = require('aic.submit')
local before_buf = vim.api.nvim_get_current_buf()
aic.submit({})
ok(wait(3000, function()
  return vim.api.nvim_buf_get_name(0) == 'aic://preview'
end), 'submit: picked a template, the preview shows in the current window')
single('submit preview')
ok((read(log) or ''):find('prompts --json', 1, true) and (read(log) or ''):find('render --json --prompt review --doc spec', 1, true),
  'submit runs `aic prompts` then `aic render --prompt review --doc spec`')
ok(picker_items and picker_items[4]:find('^%[project%] bad  %(broken') and picker_items[2] == '[built-in] review — Review only',
  'picker lists templates with description and source, broken ones marked: ' .. vim.inspect(picker_items))
ok(vim.deep_equal(vim.api.nvim_buf_get_lines(0, 0, -1, false), { '[aic] Rendered by review', 'body one', 'body two' }),
  'preview: line 1 = typed header, then the pasted body')
ok(vim.bo.buftype == 'acwrite' and #vim.api.nvim_buf_get_extmarks(0, -1, 0, 0, { details = true }) > 0, 'preview: acwrite, separator shown')
vim.api.nvim_buf_set_lines(0, 2, 3, false, { 'body two, edited' })
vim.api.nvim_buf_set_lines(0, 0, 1, false, { 'Fix item 3' }) -- a digit in the typed header
ok(wait(1000, function()
  return #vim.diagnostic.get(0) == 1
end), 'a digit in the header is flagged live')
local n_sub0 = count(read(log), 'submit %-%-rendered')
vim.cmd('write')
vim.wait(200)
ok(count(read(log), 'submit %-%-rendered') == n_sub0 and vim.api.nvim_buf_get_name(0) == 'aic://preview',
  ':w with a bad header sends nothing; the preview stays')
vim.api.nvim_buf_set_lines(0, 0, 1, false, { 'Do it\u{E0041}\u{200B}' }) -- invisible tag + zero-width
ok(wait(1000, function()
  return #vim.diagnostic.get(0) == 2
end), 'invisible characters in the header are flagged, one by one')
ok(#vim.tbl_filter(function(m)
  return m[4].virt_text and m[4].virt_text[1][1]:find('U+E0041', 1, true)
end, vim.api.nvim_buf_get_extmarks(0, -1, 0, -1, { details = true })) == 1, 'an invisible character gets a visible ⟨U+…⟩ label')
vim.api.nvim_buf_set_lines(0, 0, 1, false, { '[aic] Review only the edited part:' })
ok(wait(1000, function()
  return #vim.diagnostic.get(0) == 0
end), 'fixed header: flag cleared')
local n_already = #vim.tbl_filter(function(m) return m == 'aic: already sending this prompt' end, notes)
vim.cmd('write')
pcall(vim.cmd, 'write') -- a second :w while the first send runs
ok(wait(3000, function()
  return vim.api.nvim_get_current_buf() == before_buf
end), ':w sent: back to the buffer before the preview')
local sent = vim.json.decode(read(root .. '/rendered.json') or 'null')
ok(sent and sent.header == '[aic] Review only the edited part:' and sent.body == 'body one\nbody two, edited'
  and sent.receipt.prompt == 'review', 'what is sent is the edited preview, with its receipt: ' .. vim.inspect(sent))
ok(submit.last_prompt.spec == 'review', 'the template is remembered for this doc')
ok(#vim.tbl_filter(function(m) return m == 'aic: already sending this prompt' end, notes) == n_already + 1
  and count(read(log), 'submit %-%-rendered') == n_sub0 + 1, 'a second :w while sending sends nothing')
-- 'nohidden' + an unsaved buffer: the preview can't show; nothing is left behind, the cursor stays
do
  vim.cmd('enew')
  vim.api.nvim_buf_set_lines(0, 0, -1, false, { 'a', 'b', 'c' })
  vim.api.nvim_win_set_cursor(0, { 3, 0 })
  vim.o.hidden = false
  submit.preview({ header = 'h', body = 'b', receipt = { prompt = 'p', doc = 'spec', sid = 'S1' } }, {})
  ok(vim.fn.bufexists('aic://preview') == 0 and vim.api.nvim_win_get_cursor(0)[1] == 3,
    "'nohidden': a refused preview leaves no buffer and keeps the cursor")
  vim.o.hidden = true
  vim.cmd('bwipeout!')
end
-- next time it is offered first; leaving the preview cancels
aic.submit({})
ok(wait(3000, function()
  return vim.api.nvim_buf_get_name(0) == 'aic://preview'
end) and picker_items[1]:find('^%[built%-in%] review') ~= nil, 'the last template for the doc is offered first')
local n_notes = #notes
vim.cmd([[execute "normal! \<C-^>"]])
ok(vim.fn.bufexists('aic://preview') == 0 and notes[#notes] == 'aic: not sent, kept: :Aic preview' and #notes > n_notes,
  'leaving the preview sends nothing: a draft (wiped, notified)')
vim.cmd('Aic preview')
ok(vim.wait(3000, function()
  return vim.api.nvim_buf_get_name(0) == 'aic://preview'
end, 10) and vim.api.nvim_buf_get_lines(0, 0, 1, false)[1] == '[aic] Rendered by review', ':Aic preview reopens it')
vim.cmd([[execute "normal! \<C-^>"]])
-- a template with input asks for it; a render error is reported, nothing opens
pick_name = 'message'
vim.ui.input = function(o, cb)
  ok(o.prompt == 'aic message: Message: ', 'input prompt from the template: ' .. o.prompt)
  cb('please refuse this')
end
aic.submit({})
ok(wait(3000, function()
  return (read(log) or ''):find('render --json --prompt message --doc spec --input=please refuse this', 1, true) ~= nil
end), 'input is passed to render')
ok(wait(3000, function()
  return notes[#notes]:find('aic render failed', 1, true) ~= nil
end) and vim.fn.bufexists('aic://preview') == 0, 'render error notified, no preview')
pick_name = 'review'
-- :Aic build / <prefix>B: the build template through the same preview. In a concept doc with no range: every
-- pending concept (no --from); a range: those lines; !: :w sends now; elsewhere: the project's concept doc
do
  local state = require('aic.state')
  local back = vim.api.nvim_get_current_buf()
  local bdoc = root .. '/.aic/docs/bdoc.aic'
  write(bdoc, 'app\n    log_in\n    log_out\n')
  local function renders()
    return count(read(log), 'render %-%-json %-%-prompt build')
  end
  local function preview_open()
    return wait(3000, function() return vim.api.nvim_buf_get_name(0) == 'aic://preview' end)
  end
  ok(vim.fn.maparg('<leader>zB', 'n') == '<Plug>(aic-build)' and vim.fn.maparg('<leader>zB', 'x') == '<Plug>(aic-build)',
    '<prefix>B: build, in normal and visual mode')
  vim.cmd.edit(vim.fn.fnameescape(bdoc))
  local bbuf = vim.api.nvim_get_current_buf()
  vim.cmd('Aic build')
  ok(preview_open() and (read(log) or ''):find('render --json --prompt build --doc bdoc\n', 1, true) ~= nil,
    ':Aic build in a concept doc: every pending concept (no lines)')
  single('build preview')
  vim.cmd('write')
  ok(wait(3000, function() return vim.api.nvim_get_current_buf() == bbuf end)
    and vim.json.decode(read(root .. '/rendered.json')).receipt.prompt == 'build', 'build: :w sends it, back in the doc')
  local n_now = count(read(log), 'submit %-%-rendered %S+ %-%-now')
  vim.cmd('2,3Aic build!')
  ok(preview_open() and (read(log) or ''):find('render --json --prompt build --doc bdoc --from 2 --to 3', 1, true) ~= nil,
    ':2,3Aic build!: the concepts on those lines')
  vim.cmd('write')
  ok(wait(3000, function() return count(read(log), 'submit %-%-rendered %S+ %-%-now') == n_now + 1 end),
    ':Aic build!: :w sends it now (--now)')
  wait(3000, function() return vim.api.nvim_get_current_buf() == bbuf end)
  -- an unsaved doc: :w first, nothing rendered
  vim.api.nvim_buf_set_lines(bbuf, 3, 3, false, { '    reset_password' })
  local r0 = renders()
  vim.cmd('Aic build')
  ok(notes[#notes] == 'aic: bdoc has unsaved changes: :w first (it compiles), then build' and renders() == r0
    and vim.fn.bufexists('aic://preview') == 0, 'build with the doc unsaved: :w first, nothing rendered')
  vim.api.nvim_buf_set_lines(bbuf, 3, 4, false, {})
  vim.bo[bbuf].modified = false
  -- from a code file: the only concept doc; with several, the one whose index maps the file
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  vim.cmd('Aic build')
  ok(preview_open() and count(read(log), 'render %-%-json %-%-prompt build %-%-doc bdoc\n') == 2,
    ':Aic build from a code file: the project\'s concept doc')
  vim.cmd([[execute "normal! \<C-^>"]])
  write(root .. '/.aic/docs/zdoc.aic', 'web\n')
  write(root .. '/.aic/concepts/zdoc.index.json', vim.json.encode({ concepts = { { key = 'web', text = 'web', line = 1,
    code = { 'src/app.js' }, spans = { { id = 'src/app.js', file = 'src/app.js', start = 1, ['end'] = 30 } } } } }))
  vim.cmd('Aic build')
  ok(preview_open() and (read(log) or ''):find('render --json --prompt build --doc zdoc\n', 1, true) ~= nil,
    'several concept docs: the one whose index maps the file')
  vim.cmd([[execute "normal! \<C-^>"]])
  os.remove(root .. '/.aic/docs/zdoc.aic')
  os.remove(root .. '/.aic/concepts/zdoc.index.json')
  -- :Aic build TEMPLATE; <prefix>B: a picker of the templates that take concepts, the last used (else build) first
  vim.api.nvim_set_current_buf(bbuf)
  vim.cmd('Aic build plan')
  ok(preview_open() and (read(log) or ''):find('render --json --prompt plan --doc bdoc\n', 1, true) ~= nil,
    ':Aic build plan: that template')
  vim.cmd([[execute "normal! \<C-^>"]])
  local list = { { name = 'build', uses_concept = true, description = 'Build' },
    { name = 'plan', uses_concept = true, description = 'Plan' }, { name = 'grill', uses_concept = true },
    { name = 'review', uses_concept = false }, { name = 'mine', uses_concept = true, error = 'broken' } }
  submit.last_build = nil
  ok(vim.deep_equal(vim.tbl_map(function(t) return t.name end, submit.build_templates(vim.deepcopy(list))),
    { 'build', 'grill', 'plan' }), 'build templates: those that take concepts, build first when none was used')
  submit.last_build = 'plan'
  ok(vim.deep_equal(vim.tbl_map(function(t) return t.name end, submit.build_templates(vim.deepcopy(list))),
    { 'plan', 'build', 'grill' }), 'build templates: the last used first')
  write(root .. '/build-prompts.json', vim.json.encode(list))
  ok(vim.deep_equal(vim.fn.getcompletion('Aic build ', 'cmdline'), { 'plan', 'build', 'grill' })
    and vim.deep_equal(vim.fn.getcompletion('Aic build g', 'cmdline'), { 'grill' }),
    ':Aic build completes the templates that take concepts: ' .. vim.inspect(vim.fn.getcompletion('Aic build ', 'cmdline')))
  pick_name = 'grill'
  vim.api.nvim_win_set_cursor(0, { 2, 0 })
  vim.api.nvim_feedkeys(vim.keycode('Vj<Plug>(aic-build)'), 'x', false)
  ok(preview_open() and (read(log) or ''):find('render --json --prompt grill --doc bdoc --from 2 --to 3', 1, true) ~= nil
    and picker_items[1]:find('^plan') ~= nil, 'visual <Plug>(aic-build): the picker (last used first), the lines: '
    .. vim.inspect(picker_items))
  vim.cmd([[execute "normal! \<C-^>"]])
  vim.api.nvim_feedkeys(vim.keycode('<Plug>(aic-build)'), 'x', false)
  ok(preview_open() and picker_items[1]:find('^grill') ~= nil
    and (read(log) or ''):find('render --json --prompt grill --doc bdoc\n', 1, true) ~= nil,
    '<Plug>(aic-build): grill is now first; no range: every pending concept')
  vim.cmd([[execute "normal! \<C-^>"]])
  os.remove(root .. '/build-prompts.json')
  pick_name = 'review'
  -- the tests switch: <C-t> swaps the sentence in place, edits kept; the receipt says which went out
  local on, off = 'Add tests for each change.', 'No tests, unless absolutely necessary.'
  write(root .. '/render.json', vim.json.encode({ header = '[aic] Please build this. ' .. on, body = 'the concept',
    receipt = { prompt = 'build', doc = 'bdoc', sid = 'S1', marks_sent = false, tests = true }, tests_forms = { on = on, off = off } }))
  vim.cmd('Aic build')
  ok(preview_open(), 'build preview with the tests switch')
  local function virt()
    local m = vim.api.nvim_buf_get_extmarks(0, -1, 0, 0, { details = true })
    return m[1] and m[1][4].virt_lines and m[1][4].virt_lines[1][1][1] or ''
  end
  ok(virt():find('tests on (<C-t>)', 1, true) ~= nil, 'the preview says tests are on: ' .. virt())
  vim.api.nvim_buf_set_lines(0, 1, 2, false, { 'the concept, edited' })
  vim.api.nvim_feedkeys(vim.keycode('<C-t>'), 'x', false)
  ok(vim.deep_equal(vim.api.nvim_buf_get_lines(0, 0, -1, false), { '[aic] Please build this. ' .. off, 'the concept, edited' })
    and wait(1000, function() return virt():find('tests off', 1, true) ~= nil end), '<C-t>: the other sentence, edits kept')
  vim.cmd('write')
  ok(wait(3000, function() return vim.api.nvim_get_current_buf() == bbuf end)
    and vim.json.decode(read(root .. '/rendered.json')).receipt.tests == false, 'the receipt sent says tests off')
  vim.cmd('Aic build')
  ok(preview_open(), 'build preview again')
  vim.api.nvim_buf_set_lines(0, 0, 1, false, { '[aic] Please build this, my way.' })
  vim.api.nvim_feedkeys(vim.keycode('<C-t>'), 'x', false)
  ok(notes[#notes]:find('is not in the preview any more (edited?): nothing toggled', 1, true) ~= nil
    and vim.api.nvim_buf_get_lines(0, 0, 1, false)[1] == '[aic] Please build this, my way.',
    '<C-t> with the sentence edited away: says so, changes nothing')
  wait(1000, function() return not vim.bo.modified end)
  vim.cmd([[execute "normal! \<C-^>"]])
  os.remove(root .. '/render.json')
  vim.cmd('bwipeout! ' .. bbuf)
  os.remove(bdoc)
  if vim.api.nvim_buf_is_valid(back) then
    vim.api.nvim_set_current_buf(back)
  end
end
-- :Aic prompts: a built-in is copied (project or user) before editing; new ones from a skeleton
do
  local real_select = vim.ui.select
  vim.ui.select = function(items, o, cb)
    if o.prompt:find('^aic: put') then
      return cb(items[1]) -- project
    end
    return real_select(items, o, cb)
  end
  vim.cmd('Aic prompts')
  ok(wait(3000, function()
    return vim.api.nvim_buf_get_name(0) == root .. '/.aic/prompts/review.md'
  end) and (read(root .. '/.aic/prompts/review.md') or ''):find('^%-%-%-\ndescription:') ~= nil,
    ':Aic prompts on a built-in copies it to .aic/prompts and opens it here')
  single(':Aic prompts')
  pick_name = 'none'
  local real_items_last = vim.ui.select
  local new_kind = 'submit'
  vim.ui.select = function(items, o, cb)
    if o.prompt == 'aic: prompt templates' then
      for _, it in ipairs(items) do
        if it.new == new_kind then
          return cb(it)
        end
      end
    elseif o.prompt == 'aic: a compiler template for' then
      return cb('ask')
    end
    return real_items_last(items, o, cb)
  end
  vim.ui.input = function(_, cb)
    cb('mine.md')
  end
  vim.cmd('Aic prompts')
  ok(wait(3000, function()
    return vim.api.nvim_buf_get_name(0) == root .. '/.aic/prompts/mine.md'
  end) and (read(root .. '/.aic/prompts/mine.md') or ''):find('{{content}}', 1, true) ~= nil,
    '+ new template: skeleton in .aic/prompts/mine.md, opened here')
  -- a new compiler template starts as a copy of the current one for its task
  write(root .. '/builtin-ask.md', '---\ndescription: Answer a question\ntask: ask\n---\n== QUESTION ==\n{{question}}\n')
  new_kind = 'compiler'
  vim.ui.input = function(_, cb)
    cb('terse')
  end
  vim.cmd('Aic prompts')
  ok(wait(3000, function()
    return vim.api.nvim_buf_get_name(0) == root .. '/.aic/prompts/compiler/terse.md'
  end) and read(root .. '/.aic/prompts/compiler/terse.md') == '---\ndescription: terse\ntask: ask\n---\n== QUESTION ==\n{{question}}\n',
    '+ new compiler template (ask): a copy of the ask template in .aic/prompts/compiler/, opened here')
  single(':Aic prompts compiler')
  -- a built-in's name is refused for another task (it would break every compile)
  vim.ui.input = function(_, cb)
    cb('compile')
  end
  local n1 = #notes
  vim.cmd('Aic prompts')
  ok(wait(3000, function()
    return #notes > n1 and notes[#notes]:find('compile is the built-in compile template', 1, true) ~= nil
  end) and not vim.uv.fs_stat(root .. '/.aic/prompts/compiler/compile.md'), 'a reserved name is refused')
  vim.ui.select = real_select
  pick_name = 'review'
end

-- spec :w -> compile
aic.show('doc')
single('spec view')
ok(vim.api.nvim_get_current_buf() == spec.bufnr(), 'spec view shows spec.md')
vim.cmd('silent write')
ok(wait(3000, function()
  return (read(log) or ''):find('compile', 1, true) ~= nil
end), ':w in spec runs aic compile')

-- :w during a running compile still calls `aic compile`; the backend queues it
wait(3000, function()
  return not state.local_compiling
end)
local before = count(read(log), 'compile')
write(root .. '/queue', '')
state.compiling = true -- a compile is running (the `compiling` file)
vim.cmd('silent write')
ok(wait(3000, function()
  return vim.tbl_contains(notes, 'aic: compile queued')
end), ':w while compiling runs `aic compile` and notifies "aic: compile queued"')
ok(count(read(log), 'compile') == before + 1, 'no local short-circuit while compiling')
require('aic.status').update()
ok(aic.status():find('compiling+queued', 1, true) ~= nil, 'status shows queued: ' .. aic.status())
os.remove(root .. '/queue')
state.compiling = false
state.compile_queued = false

-- :w when the readers engine is not set up: the backend refuses to compile; one warning, not an error
wait(3000, function()
  return not state.local_compiling
end)
write(root .. '/noengine', '')
local levels, real_notify = {}, vim.notify
vim.notify = function(msg, level, ...)
  levels[msg] = level
  return real_notify(msg, level, ...)
end
vim.cmd('silent write')
local refusal = "aic: Python is read by the readers engine, which isn't set up: run `aic init` (downloads tree-sitter, once)"
ok(wait(3000, function()
  return levels[refusal] == vim.log.levels.WARN
end), ':w refused for want of the readers engine: notifies its one line as a warning')
vim.notify = real_notify
os.remove(root .. '/noengine')
wait(3000, function()
  return not state.local_compiling
end)

-- :w when the CLI prints its one-time readers note on stderr: one INFO notification of it
write(root .. '/hintnote', '')
levels = {}
vim.notify = function(msg, level, ...)
  levels[msg] = level
  return real_notify(msg, level, ...)
end
vim.cmd('silent write')
local hint = 'aic: rust read generically (units + calls) — see `aic readers`'
ok(wait(3000, function()
  return levels[hint] == vim.log.levels.INFO
end), ':w shows the readers note as an INFO notification')
vim.notify = real_notify
os.remove(root .. '/hintnote')
wait(3000, function()
  return not state.local_compiling
end)

-- folds survive re-render: open the tool node, append an event, still open
aic.show('trace')
local tool_l
for i, t in ipairs(vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false)) do
  if t:find('Edit src/app.js', 1, true) then
    tool_l = i
  end
end
vim.api.nvim_win_set_cursor(0, { tool_l, 0 })
vim.cmd('normal! zo')
ok(vim.fn.foldclosed(tool_l + 1) == -1, 'tool node opened')
f = io.open(dir .. '/trace.jsonl', 'ab')
f:write(jl({ id = 'e6', seq = 6, ts = now + 5, kind = 'release', turn = 1 }))
f:close()
ok(wait(3000, function()
  return table.concat(vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false), '\n'):find('▶ release', 1, true) ~= nil
end), 'release event rendered')
ok(vim.fn.foldclosed(tool_l + 1) == -1, 'tool node still open after re-render')

-- <CR> on a node with details shows/hides them; on a bullet without details it
-- never folds the turn; new edits arrive folded
local function find_line(pat)
  for i, t in ipairs(vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false)) do
    if t:find(pat, 1, true) then
      return i
    end
  end
end
vim.api.nvim_win_set_cursor(0, { tool_l, 0 })
trace.enter()
ok(vim.fn.foldclosed(tool_l) == tool_l, '<CR> on open edit node hides its details')
trace.enter()
ok(vim.fn.foldclosed(tool_l + 1) == -1, '<CR> on closed edit node shows its details')
ok(vim.api.nvim_get_current_buf() == trace.buf, '<CR> on an edit node stays in the trace')
trace.enter()
local rel_l = find_line('▶ release')
vim.api.nvim_win_set_cursor(0, { rel_l, 0 })
trace.enter()
ok(vim.fn.foldclosed(1) == -1 and vim.fn.foldclosed(rel_l) == -1, '<CR> on a bullet without details leaves the turn open')
ok(vim.api.nvim_get_current_buf() == trace.buf, '<CR> on a bullet without file stays in the trace')
ok(vim.fn.maparg('gf', 'n', false, true).desc == 'aic: jump to code', 'gf jumps to code')
f = io.open(dir .. '/trace.jsonl', 'ab')
f:write(jl({ id = 'e7', seq = 7, ts = now + 6, kind = 'tool', turn = 1, tool = 'Edit', title = 'Edit src/app.js:20-20',
  why = 'later edit', file = 'src/app.js', hunks = { { start = 20, count = 1, lines = { '-a', '+b' } } } }))
f:close()
ok(wait(3000, function()
  return find_line('app.js:20-20') ~= nil
end), 'new edit rendered')
local e7 = find_line('app.js:20-20')
ok(vim.fn.foldclosed(e7) == e7, 'new edit arrives with details hidden')
ok(vim.fn.foldclosed(tool_l) == tool_l, 'edit hidden with <CR> stays hidden after re-render')
state.set_seen({ 'e7' }, true) -- one-line change inside folds: levels must stay right
ok(wait(2000, function()
  return find_line('○ Edit src/app.js:20-20') ~= nil
end), 'seen glyph re-rendered')
ok(vim.fn.foldlevel(e7 + 3) == 2 and vim.fn.foldlevel(tool_l + 5) == 2 and vim.fn.foldclosed(e7) == e7,
  'fold levels intact after a one-line re-render')
vim.api.nvim_win_set_cursor(0, { 1, 0 })
trace.enter()
ok(vim.fn.foldclosed(1) == 1, '<CR> on a turn header hides the turn')
f = io.open(dir .. '/trace.jsonl', 'ab')
f:write(jl({ id = 'e8', seq = 8, ts = now + 7, kind = 'release', turn = 1 }))
f:close()
ok(wait(3000, function()
  return #vim.tbl_filter(function(t) return t:find('▶ release', 1, true) end, vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false)) == 2
end) and vim.fn.foldclosed(1) == 1, 'hidden turn stays hidden after re-render')
trace.enter()
ok(vim.fn.foldclosed(1) == -1 and vim.fn.foldclosed(e7) == e7, '<CR> shows the turn again, its edits still hidden')
-- <CR> acts on the visible line when the cursor hides inside a closed fold
vim.api.nvim_win_set_cursor(0, { rel_l, 0 })
vim.cmd('normal! zc')
trace.enter()
ok(vim.fn.foldclosed(1) == -1, '<CR> on a turn closed with zc from a child line reopens it')
vim.api.nvim_win_set_cursor(0, { e7 + 2, 0 })
vim.cmd('normal! zo')
vim.cmd('normal! zc')
ok(vim.fn.foldclosed(e7) == e7, 'zc from a hunk line hides the edit')
trace.enter()
ok(vim.fn.foldclosed(e7 + 1) == -1 and vim.api.nvim_get_current_buf() == trace.buf,
  '<CR> on an edit closed with zc from a hunk line opens it (no jump)')
-- za/zo state survives re-showing the trace window without a render in between
vim.api.nvim_win_set_cursor(0, { e7, 0 })
vim.cmd('normal! zc')
vim.cmd('normal! zo')
view.show('trace')
ok(vim.fn.foldclosed(e7 + 1) == -1, 're-showing the shown trace is a no-op (zo state kept)')
-- ... and the trace leaving its window (BufWinLeave) and coming back
local tw = vim.api.nvim_get_current_win()
local scratch = vim.api.nvim_create_buf(false, true)
vim.api.nvim_win_set_buf(tw, scratch)
view.show('trace')
ok(vim.fn.foldclosed(e7 + 1) == -1 and vim.fn.foldclosed(tool_l) == tool_l, 'fold state survives the trace leaving its window')
vim.api.nvim_buf_delete(scratch, { force = true })
vim.api.nvim_win_set_cursor(0, { e7, 0 })
vim.cmd('normal! zc')

-- worker context compacted: one line, not an unseen item
local unseen_before = state.unseen_count()
f = io.open(dir .. '/trace.jsonl', 'ab')
f:write(jl({ id = 'e7', seq = 7, ts = now + 6, kind = 'compact', turn = 1, trigger = 'manual', pre = 106701, post = 9800 }))
f:close()
ok(wait(3000, function()
  return vim.tbl_contains(vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false), '  ⇣ compacted 107k → 10k (manual)')
end), 'compact event rendered as one line')
ok(not table.concat(vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false), '\n'):find('· compact', 1, true)
  and state.unseen_count() == unseen_before and not state.seenable(state.by_id.e7), 'compact event is not an unseen item')
do
  local cl
  for i, t in ipairs(vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false)) do
    if t:find('⇣ compacted', 1, true) then
      cl = i - 1
    end
  end
  local hm = cl and vim.api.nvim_buf_get_extmarks(trace.buf, -1, { cl, 0 }, { cl, -1 }, { details = true }) or {}
  ok(hm[1] and hm[1][4].hl_group == 'AicCompact' and vim.fn.hlexists('AicCompact') == 1, 'compact line uses AicCompact')
end

-- ask at cursor (trace node) -> float -> P appends to spec
vim.ui.input = function(_, cb)
  cb('is this right?')
end
vim.api.nvim_win_set_cursor(0, { tool_l, 0 })
local ctx = require('aic.ask').context()
ok(ctx.where == 'trace' and ctx.event and ctx.event.id == 'e2', 'ask context for trace node')
aic.ask()
ok(wait(3000, function()
  local b = vim.api.nvim_get_current_buf()
  return vim.bo[b].filetype == 'markdown' and vim.api.nvim_buf_get_lines(b, 0, 1, false)[1] == '**answer**'
end), 'ask float shows answer')
ok((read(log) or ''):find('ask %-%-doc spec %-%-context%-file .+%.json %-%- is this right%?') ~= nil, 'aic ask --context-file invoked')
local float_lines = vim.api.nvim_buf_get_lines(0, 0, -1, false)
ok(float_lines[#float_lines] == '_q close · P append to doc · S append pseudocode to doc + preview submit · Y yank pseudocode_', 'footer lists uppercase keys: ' .. float_lines[#float_lines])
ok(vim.fn.maparg('p', 'n') == '' and vim.fn.maparg('y', 'n') == '' and vim.fn.maparg('s', 'n') == '' and vim.fn.maparg('f', 'n') == '',
  'no lowercase p/y/s/f maps on the answer float')
vim.api.nvim_feedkeys('P', 'x', false)
local sl = vim.api.nvim_buf_get_lines(spec.bufnr(), 0, -1, false)
ok(sl[#sl] == '**answer**' and vim.tbl_contains(sl, '## Notes'), 'P appended answer under ## Notes')

-- what-if -> F folds into spec
aic.show('trace')
aic.whatif()
ok(wait(3000, function()
  return vim.api.nvim_buf_get_lines(0, 0, 1, false)[1] == '**answer**'
end), 'what-if float shows answer')
ok((read(log) or ''):find('ask %-%-doc spec %-%-context%-file .+ %-%-whatif %-%- is this right%?') ~= nil, 'aic ask --whatif invoked')
vim.api.nvim_feedkeys('F', 'x', false)
sl = vim.api.nvim_buf_get_lines(spec.bufnr(), 0, -1, false)
ok(vim.tbl_contains(sl, '## What-if: is this right?'), 'F folded what-if into spec')
aic.show('doc')
vim.cmd('silent write')

-- chat send
local chat = require('aic.chat')
local cb = chat.buf
vim.api.nvim_buf_set_lines(cb, -2, -1, false, { 'why?' })
ok(vim.deep_equal(chat.input_lines(), { 'why?' }), 'chat input under ## You')
chat.send()
ok(wait(3000, function()
  return (read(log) or ''):find('ask --doc spec -- why?', 1, true) ~= nil
end), 'chat <CR> sends via aic ask')
ok(read(dir .. '/chat.md'):find('why', 1, true) == nil, 'plugin did not write chat.md')

---------------------------------------------------------------------------
-- anchors: parsing
local anchors = require('aic.anchors')
local function A(line)
  return anchors.anchor_at(line, line:find('@', 1, true) - 1)
end
local function is(line, kind, fields)
  local a = A(line)
  local good = a and a.kind == kind
  for k, v in pairs(fields or {}) do
    good = good and a[k] == v
  end
  ok(good, ('parse %q -> %s%s'):format(line, kind, fields and (' ' .. vim.inspect(fields, { newline = '' })) or ''))
end
is('@server.js', 'file', { path = 'server.js', abs = root .. '/server.js', anchor = '@server.js' })
is('x @src/app.js:4', 'line', { path = 'src/app.js', line = 4 })
is('(@src/app.js:10-20)', 'range', { line = 10, ['end'] = 20, anchor = '@src/app.js:10-20' })
is('see @server.js:handle.', 'symbol', { symbol = 'handle' })
is('"@src/"', 'dir', { abs = root .. '/src' })
is('@' .. root .. '/server.js', 'file', { outside = true })
is('@~/', 'dir', { outside = true })
is('@diff', 'diff', { path = nil })
is('@diff:src/app.js,', 'diff', { path = 'src/app.js' })
is('@staged;', 'staged')
is('@turn:1', 'turn', { turn = 1 })
is('[@turn:last]', 'turn', { turn = 'last' })
is('@log', 'log')
is('@log:src/app.js', 'log', { path = 'src/app.js' })
is('@show:HEAD~1', 'show', { rev = 'HEAD~1' })
is('{@show:HEAD@{1}}', 'show', { rev = 'HEAD@{1}' })
is('@server.js:12.', 'line', { line = 12, anchor = '@server.js:12' })
ok(A('mail a@b.com') == nil, 'a@b.com is not an anchor')
ok(A('@nonexistent.js') == nil, '@nonexistent.js is not an anchor')
ok(A('@server.js/') == nil, 'file with trailing / is not an anchor')
ok(A('`@server.js`') == nil, 'backtick prefix is not an anchor')
ok(A('@show:-x') == nil, '@show:-x is not an anchor')
ok(A('@turn:x') == nil, '@turn:x is not an anchor')
local all = anchors.all('- see @server.js and @src/app.js:3, x@y @nope')
ok(#all == 2 and all[1].s == 7 and all[1].e == 16 and all[2].anchor == '@src/app.js:3', 'all(): two anchors with columns')
ok(anchors.anchor_at('- see @server.js', 3) == nil and anchors.anchor_at('- see @server.js', 6) ~= nil, 'anchor_at respects cursor column')
ok(A('@server.js:0') == nil and A('@server.js:0-3') == nil and A('@server.js:5-2') == nil, 'line 0 and reversed ranges rejected')

-- shared grammar fixture (also used by the Python tests)
do
  local fx = vim.json.decode(read(plugin_dir .. '/../tests/anchor_cases.json'))
  local froot = vim.fn.resolve(vim.fn.tempname())
  for _, d in ipairs(fx.dirs) do
    vim.fn.mkdir(froot .. '/' .. d, 'p')
  end
  for _, fname in ipairs(fx.files) do
    write(froot .. '/' .. fname, fname == 'src/app.js' and fx.app_js or 'x\n')
  end
  local saved = state.root
  state.root = froot
  for _, c in ipairs(fx.cases) do
    local got = vim.tbl_map(function(a)
      return { a.kind, a.anchor }
    end, anchors.all(c.text))
    ok(vim.deep_equal(got, c.anchors), ('fixture %q -> %s'):format(c.text, vim.json.encode(got)))
  end
  state.root = saved
end

-- highlighting + omnifunc in the spec buffer
local sb = spec.bufnr()
local hl_marks = vim.api.nvim_buf_get_extmarks(sb, anchors.ns, 0, -1, { details = true })
ok(#hl_marks >= 2 and hl_marks[1][4].hl_group == 'AicAnchor', 'spec anchors highlighted with AicAnchor (' .. #hl_marks .. ')')
ok(vim.bo[sb].omnifunc:find('aic.anchors', 1, true) ~= nil, 'spec omnifunc set')
ok(vim.bo[chat.buf].omnifunc:find('aic.anchors', 1, true) ~= nil, 'chat omnifunc set')
aic.show('doc')
vim.api.nvim_buf_set_lines(sb, -1, -1, false, { '- (@ser' })
vim.api.nvim_win_set_cursor(0, { vim.api.nvim_buf_line_count(sb), 7 })
ok(anchors.omnifunc(1, '') == 3, 'omnifunc findstart at @')
local words = vim.tbl_map(function(c)
  return c.word
end, anchors.omnifunc(0, '@ser'))
ok(words[1] == '@server.js', 'omnifunc @ser -> @server.js: ' .. table.concat(words, ' '))
words = vim.tbl_map(function(c)
  return c.word
end, anchors.omnifunc(0, '@'))
ok(vim.tbl_contains(words, '@src/') and vim.tbl_contains(words, '@src/app.js') and vim.tbl_contains(words, '@turn:1')
  and vim.tbl_contains(words, '@diff') and vim.tbl_contains(words, '@log') and vim.tbl_contains(words, '@show:HEAD')
  and not vim.tbl_contains(words, '@.aic/'), 'omnifunc @ -> dirs, files, specials, turns; no .aic')
vim.api.nvim_buf_set_lines(sb, -2, -1, false, {})

-- gd from the spec -> code in the same window
local function gd_on(text, col)
  aic.show('doc')
  vim.api.nvim_buf_set_lines(sb, -1, -1, false, { '- ' .. text })
  vim.api.nvim_win_set_cursor(0, { vim.api.nvim_buf_line_count(sb), col or 3 })
  vim.api.nvim_feedkeys('gd', 'x', false)
  vim.api.nvim_buf_set_lines(sb, -2, -1, false, {})
end
local function at(path, line)
  return #vim.api.nvim_list_tabpages() == 1 and #solid_wins() == 1
    and vim.fs.normalize(vim.api.nvim_buf_get_name(0)) == path
    and (line == nil or vim.fn.line('.') == line)
end
gd_on('@server.js')
ok(at(root .. '/server.js', 1), 'gd file -> same window, line 1')
gd_on('@src/app.js:7')
ok(at(root .. '/src/app.js', 7), 'gd line -> line 7')
gd_on('@src/app.js:4-6')
ok(at(root .. '/src/app.js', 4) and vim.fn.mode() == 'V' and vim.fn.line('v') == 6, 'gd range -> visual 4-6, cursor at 4')
vim.api.nvim_feedkeys(vim.keycode('<Esc>'), 'x', false)
ok(vim.fn.line("'<") == 4 and vim.fn.line("'>") == 6, "range marks '< '> set")
gd_on('@server.js:handle')
ok(at(root .. '/server.js', 3), 'gd symbol -> definition line 3 (not the comment)')
gd_on('@src/')
ok(at(root .. '/src'), 'gd dir -> directory buffer')
gd_on('plain words', 4)
ok(vim.api.nvim_get_current_buf() == sb, 'gd off an anchor stays (default gd)')
-- a concept doc is .aic/docs/<name>.aic: filetype aic (syntax + ftplugin, as a user's config with
-- `filetype plugin on` / `syntax on` loads them), :w compiles it with no marker, and a concept line
-- leads to its code, from aic's concept index (matched by the line's text)
vim.cmd('filetype plugin on')
vim.cmd('syntax on')
local demo = root .. '/.aic/docs/demo.aic'
write(demo, 'app\n    open_app // starts it\n    export_notes >\n        { title, body }\n')
write(root .. '/.aic/concepts/demo.index.json', vim.json.encode({ concepts = {
  { line = 2, text = 'open_app // starts it', spans = { { file = 'src/app.js', start = 4, ['end'] = 6 } } },
  { line = 3, text = 'export_notes >', spans = {} },
} }))
vim.cmd('Aic doc demo')
local db = vim.api.nvim_get_current_buf()
ok(vim.api.nvim_buf_get_name(db) == demo and spec.name_of(db) == 'demo' and vim.b[db].aic_doc == true,
  ':Aic doc demo opens demo.aic as a doc')
ok(vim.bo[db].filetype == 'aic' and vim.b[db].current_syntax == 'aic', 'a .aic doc has filetype aic and its syntax')
local function syn(l, c)
  return vim.fn.synIDattr(vim.fn.synID(l, c, 1), 'name')
end
ok(syn(1, 1) == 'aicName0' and syn(2, 5) == 'aicName1' and syn(4, 9) == 'aicBrace' and syn(2, 14) == 'aicNote'
  and syn(3, 18) == 'aicExpand' and syn(4, 11) == 'aicField',
  'syntax: names by depth, // note, > marker, { shape }: ' .. table.concat({ syn(1, 1), syn(2, 5), syn(4, 9),
    syn(2, 14), syn(3, 18), syn(4, 11) }, ' '))
ok(vim.bo[db].commentstring == '// %s' and vim.bo[db].expandtab and vim.bo[db].shiftwidth == 4
  and vim.wo.foldmethod == 'indent' and vim.wo.foldlevel == 99 and vim.fn.foldclosed(2) == -1,
  'ftplugin: // comments, 4-space levels, indent folds left open')
vim.cmd('normal! zM')
vim.cmd('Aic doc spec')
vim.cmd('Aic doc demo')
ok(vim.fn.foldclosed(2) == 2, 'folds closed with zM stay closed after leaving the doc and coming back')
vim.cmd('normal! zR')
vim.cmd('enew')
vim.wo.foldmethod = 'manual'
vim.cmd('setlocal filetype=aic')
ok(vim.wo.foldmethod == 'indent', ':setlocal ft=aic on a shown buffer folds it by indent')
vim.cmd('bwipeout!')
-- depth follows the doc's own indentation unit (2 spaces here); a name runs up to //, > or {
local two = root .. '/.aic/docs/two.aic'
write(two, 'app\n  log in>\n    count it // per user\n')
vim.cmd.edit(vim.fn.fnameescape(two))
ok(syn(2, 3) == 'aicName1' and syn(2, 6) == 'aicName1' and syn(2, 9) == 'aicExpand' and syn(3, 5) == 'aicName2'
  and syn(3, 11) == 'aicName2' and syn(3, 14) == 'aicNote',
  'syntax with 2-space levels, multi-word names, name>: ' .. table.concat({ syn(2, 3), syn(2, 6), syn(2, 9),
    syn(3, 5), syn(3, 11), syn(3, 14) }, ' '))
vim.cmd('bwipeout!')
os.remove(two)
-- `@NAME` (a setting a concept uses) and `$NAME` (an environment variable), on names and { } lines
local refs = root .. '/.aic/docs/refs.aic'
write(refs, 'app\n    limit @MAX $KEY // per @user\n    { MAX: 3, $KEY: 1 }\n')
vim.cmd.edit(vim.fn.fnameescape(refs))
ok(syn(2, 5) == 'aicName1' and syn(2, 11) == 'aicRef' and syn(2, 16) == 'aicEnv' and syn(2, 28) == 'aicNote'
  and syn(3, 7) == 'aicField' and syn(3, 15) == 'aicEnv',
  'syntax: @NAME and $NAME: ' .. table.concat({ syn(2, 5), syn(2, 11), syn(2, 16), syn(2, 28), syn(3, 7),
    syn(3, 15) }, ' '))
vim.cmd('bwipeout!')
os.remove(refs)
vim.cmd('Aic doc demo')
ok(vim.filetype.match({ filename = root .. '/notes.aic' }) == nil, 'a .aic file outside .aic/docs is not claimed')
vim.api.nvim_win_set_cursor(0, { 2, 6 })
vim.api.nvim_feedkeys('gd', 'x', false)
ok(at(root .. '/src/app.js', 4) and vim.fn.line('v') == 6, 'gd on a concept line -> its code span, selected')
vim.api.nvim_feedkeys(vim.keycode('<Esc>'), 'x', false)
vim.cmd('Aic doc demo')
vim.api.nvim_win_set_cursor(0, { 3, 6 })
vim.api.nvim_feedkeys('gd', 'x', false)
ok(vim.api.nvim_get_current_buf() == db and vim.tbl_contains(notes, 'aic: no code for this concept yet (to build)'),
  'gd on a concept with no code stays and says so')
-- `@NAME` leads to its key under `settings`; a key there leads to its own code span
local sets = root .. '/.aic/docs/sets.aic'
write(sets, 'app\n    limit @LIMIT @NOPE\n    settings\n        { MAX: 3, LIMIT: 9 }\n')
write(root .. '/.aic/concepts/sets.index.json', vim.json.encode({ concepts = { { line = 4, text = '{ MAX: 3, LIMIT: 9 }',
  spans = { { id = 'src/app.js:MAX', file = 'src/app.js', start = 2, ['end'] = 2 },
    { id = 'src/app.js:LIMIT', file = 'src/app.js', start = 5, ['end'] = 5 } } } } }))
vim.cmd.edit(vim.fn.fnameescape(sets))
vim.api.nvim_win_set_cursor(0, { 2, 12 })
vim.api.nvim_feedkeys('gd', 'x', false)
local landed = vim.api.nvim_win_get_cursor(0)
vim.api.nvim_feedkeys(vim.keycode('<C-o>'), 'x', false)
ok(landed[1] == 4 and landed[2] == 18 and vim.fn.line('.') == 2, 'gd on @NAME -> its key under settings, <C-o> back')
vim.api.nvim_win_set_cursor(0, { 2, 19 })
vim.api.nvim_feedkeys('gd', 'x', false)
ok(vim.fn.line('.') == 2 and vim.tbl_contains(notes, 'aic: @NOPE has no value under settings'),
  'gd on @NAME with no key under settings stays and says so')
vim.api.nvim_win_set_cursor(0, { 4, 19 })
vim.api.nvim_feedkeys('gd', 'x', false)
ok(at(root .. '/src/app.js', 5) and vim.tbl_contains(notes, 'aic: code span 2 of 2 (aic touch 4 lists them all)'),
  'gd on a key under settings -> the span of its own unit')
vim.api.nvim_feedkeys(vim.keycode('<Esc>'), 'x', false)
vim.cmd('Aic doc demo')
vim.cmd('bwipeout! ' .. vim.fn.bufnr(sets))
os.remove(sets)
os.remove(root .. '/.aic/concepts/sets.index.json')
local n_demo = count(read(log), 'compile %-%-doc demo')
vim.cmd('silent write')
ok(wait(3000, function()
  return count(read(log), 'compile %-%-doc demo') > n_demo
end), ':w on a .aic doc runs `aic compile --doc demo` (no marker)')
write(root .. '/.aic/concepts/diagnostics.demo.json', vim.json.encode({ doc = 'demo', compiled_at = 5, summary = 'one to build',
  items = { { kind = 'mismatch', severity = 'info', file = 'doc', line = 3, message = 'to build: no export' } } }))
state.refresh_concepts()
local dd = vim.diagnostic.get(db, { namespace = spec.ns })
ok(#dd == 1 and dd[1].lnum == 2 and dd[1].message:find('to build', 1, true) ~= nil,
  'concept diagnostics land on the .aic buffer')
-- gl: the line's diagnostics in a float (no LSP attaches to aic docs, so no gl of its own)
do
  local function gl_float()
    vim.api.nvim_feedkeys('gl', 'x', false)
    for _, w in ipairs(vim.api.nvim_list_wins()) do
      if vim.api.nvim_win_get_config(w).relative ~= '' then
        local t = table.concat(vim.api.nvim_buf_get_lines(vim.api.nvim_win_get_buf(w), 0, -1, false), '\n')
        vim.api.nvim_win_close(w, true)
        return t
      end
    end
  end
  ok(dd[1].message == '[to build] no export', 'one item text: [to build] what is missing: ' .. dd[1].message)
  ok(vim.fn.maparg('gl', 'n', false, true).buffer == 1, 'gl mapped in a concept doc')
  vim.api.nvim_win_set_cursor(0, { 3, 0 })
  local t = gl_float() or ''
  ok(t:find('aic: [to build] no export', 1, true) ~= nil, "gl: the line's diagnostic with its source, in a float: " .. t)
  vim.api.nvim_win_set_cursor(0, { 1, 0 })
  ok(gl_float() == nil, 'gl on a line without diagnostics: no float')
  spec.resolve_items('demo', 5, { 1 })
  vim.api.nvim_win_set_cursor(0, { 3, 0 })
  ok(gl_float() == nil, 'an item fixed with :Aic fix stays hidden from gl')
  spec.resolve_items('demo', 5, { 1 }, true)
  local function doc_buf(name)
    local b = vim.api.nvim_create_buf(true, false)
    vim.api.nvim_buf_set_name(b, root .. '/.aic/docs/' .. name)
    return b
  end
  local b1 = doc_buf('glmine.md')
  vim.keymap.set('n', 'gl', '<Cmd>let g:mine = 1<CR>', { buffer = b1 })
  spec.attach(b1)
  ok(vim.api.nvim_buf_call(b1, function() return vim.fn.maparg('gl', 'n') end) == '<Cmd>let g:mine = 1<CR>',
    "a buffer's own gl is kept")
  vim.keymap.set('n', 'gl', '<Cmd>let g:global = 1<CR>')
  local b2 = doc_buf('glglobal.md')
  spec.attach(b2)
  ok(vim.api.nvim_buf_call(b2, function() return vim.fn.maparg('gl', 'n', false, true).buffer end) == 0, 'a global gl is kept')
  vim.keymap.del('n', 'gl')
  require('aic.config').options.keymaps = false
  local b3 = doc_buf('glnone.md')
  spec.attach(b3)
  ok(vim.api.nvim_buf_call(b3, function() return vim.fn.maparg('gl', 'n') end) == '', 'keymaps = false: no gl')
  require('aic.config').options.keymaps = true
  local b4 = doc_buf('glmd.md')
  spec.attach(b4)
  ok(vim.api.nvim_buf_call(b4, function() return vim.fn.maparg('gl', 'n', false, true).buffer end) == 1, 'gl mapped in a .md doc')
  for _, b in ipairs({ b1, b2, b3, b4 }) do
    vim.api.nvim_buf_delete(b, { force = true })
  end
  ok(vim.api.nvim_buf_call(code0, function() return vim.fn.maparg('gl', 'n') end) == '', 'no gl in a code buffer')
  ok(vim.fn.maparg('<Plug>(aic-line-diagnostics)', 'n') ~= '', '<Plug>(aic-line-diagnostics)')
end
-- diagnostics by doc kind: a .aic doc's only from .aic/concepts/, a .md doc's only from the session
write(dir .. '/diagnostics.demo.json', vim.json.encode({ doc = 'demo', compiled_at = 6, summary = 'worker side', items = {} }))
state.refresh()
ok(state.diagnostics.demo.summary == 'one to build' and #vim.diagnostic.get(db, { namespace = spec.ns }) == 1,
  'a session diagnostics.demo.json is ignored for demo.aic')
os.remove(dir .. '/diagnostics.demo.json')
state.refresh()
local spec_summary = state.diagnostics.spec and state.diagnostics.spec.summary
write(root .. '/.aic/concepts/diagnostics.spec.json', vim.json.encode({ doc = 'spec', summary = 'not mine', items = {} }))
state.refresh_concepts()
ok(spec_summary ~= nil and (state.diagnostics.spec or {}).summary == spec_summary,
  'a .aic/concepts/diagnostics.spec.json is ignored for spec.md')
os.remove(root .. '/.aic/concepts/diagnostics.spec.json')
state.refresh_concepts()
-- ask answers are never appended into a concept doc
ok(spec.append_section('## Notes', { 'an answer' }, true, 'demo') == nil
  and vim.tbl_contains(notes, 'aic: demo is a concept doc: answers are not appended to it (the answer is in chat.md)')
  and vim.api.nvim_buf_line_count(db) == 4, 'answers are not appended to a .aic doc')
-- a directory is not a doc
vim.fn.mkdir(root .. '/.aic/docs/dirdoc.aic', 'p')
ok(spec.path('dirdoc') == root .. '/.aic/docs/dirdoc.md', 'a directory named dirdoc.aic is not the doc dirdoc')
vim.fn.delete(root .. '/.aic/docs/dirdoc.aic', 'd')
os.remove(root .. '/.aic/concepts/diagnostics.demo.json')
state.refresh_concepts()
-- a name is one doc: demo.md next to demo.aic is refused, not picked
write(root .. '/.aic/docs/demo.md', '# demo\n')
local p_demo, why = spec.path('demo')
ok(p_demo == nil and why:find('both demo.md and demo.aic', 1, true) ~= nil, 'demo.md + demo.aic: the name is refused')
os.remove(root .. '/.aic/docs/demo.md')
-- in a .md doc a line is never a concept, even with an index of that name
write(root .. '/.aic/concepts/spec.index.json', vim.json.encode({ concepts = {
  { line = 1, text = '- open_app', spans = { { file = 'src/app.js', start = 4, ['end'] = 6 } } },
} }))
vim.cmd('Aic doc spec')
gd_on('open_app', 4)
ok(vim.api.nvim_get_current_buf() == sb, 'gd on a concept-like line of a .md doc stays (default gd)')
os.remove(root .. '/.aic/concepts/spec.index.json')
vim.cmd('bwipeout! ' .. db)
os.remove(demo)
os.remove(root .. '/.aic/concepts/demo.index.json')
vim.cmd('Aic doc spec')
-- a concept doc's diagnostics load from .aic/concepts/, whatever the session
write(root .. '/.aic/docs/concepts_demo.aic', 'app\n')
write(root .. '/.aic/concepts/diagnostics.concepts_demo.json', vim.json.encode({ doc = 'concepts_demo',
  summary = 'from the index', items = {} }))
state.refresh_concepts()
ok(type(state.diagnostics.concepts_demo) == 'table' and state.diagnostics.concepts_demo.summary == 'from the index',
  'concept diagnostics load from .aic/concepts/')
os.remove(root .. '/.aic/concepts/diagnostics.concepts_demo.json')
state.refresh_concepts()
ok(state.diagnostics.concepts_demo == nil, 'a removed concept diagnostics file is dropped')
os.remove(root .. '/.aic/docs/concepts_demo.aic')
gd_on('@diff')
ok(wait(3000, function()
  return vim.bo.filetype == 'diff'
end) and #solid_wins() == 1, 'gd @diff -> diff buffer in the same window')
local dl = table.concat(vim.api.nvim_buf_get_lines(0, 0, -1, false), '\n')
ok(dl:find('diff --git a/src/app.js', 1, true) ~= nil and vim.bo.buftype == 'nofile', 'diff buffer has git diff HEAD')
gd_on('@diff:server.js')
ok(wait(3000, function()
  return vim.tbl_contains(notes, 'aic: no changes for @diff:server.js')
end), 'gd @diff:path with no changes notifies')
gd_on('@log')
ok(wait(3000, function()
  return vim.bo.filetype == 'git'
end) and vim.api.nvim_buf_get_lines(0, 0, 1, false)[1] == 'commit abc123', 'gd @log -> aic anchor --json text in git buffer')
ok((read(log) or ''):find('anchor --json @log', 1, true) ~= nil, 'aic anchor --json invoked')
gd_on('@turn:1')
ok(vim.api.nvim_get_current_buf() == trace.buf and vim.api.nvim_get_current_line():find('^▸ Turn 1') ~= nil, 'gd @turn:1 -> trace turn header')
gd_on('@turn:last')
ok(vim.api.nvim_get_current_line():find('^▸ Turn 1') ~= nil, 'gd @turn:last -> last turn header')

-- gd off an anchor calls a pre-existing buffer `gd` mapping
do
  local hit = 0
  local b = vim.api.nvim_create_buf(false, true)
  vim.keymap.set('n', 'gd', function()
    hit = hit + 1
  end, { buffer = b })
  anchors.attach(b)
  vim.api.nvim_set_current_buf(b)
  vim.api.nvim_buf_set_lines(b, 0, -1, false, { 'plain @server.js' })
  vim.api.nvim_win_set_cursor(0, { 1, 0 })
  vim.api.nvim_feedkeys('gd', 'x', false)
  ok(hit == 1, 'gd fallback calls the previous buffer gd callback')
  local b2 = vim.api.nvim_create_buf(false, true)
  vim.api.nvim_buf_set_keymap(b2, 'n', 'gd', '<Cmd>let g:aic_prev_gd = 1<CR>', { noremap = true })
  anchors.attach(b2)
  vim.api.nvim_set_current_buf(b2)
  vim.api.nvim_buf_set_lines(b2, 0, -1, false, { 'plain' })
  vim.api.nvim_feedkeys('gd', 'x', false)
  ok(vim.g.aic_prev_gd == 1, 'gd fallback feeds the previous buffer gd rhs')
  local b3 = vim.api.nvim_create_buf(false, true)
  anchors.attach(b3)
  vim.api.nvim_set_current_buf(b3)
  vim.api.nvim_buf_set_lines(b3, 0, -1, false, { '' })
  local n0 = #notes
  local okk = pcall(vim.api.nvim_feedkeys, 'gd', 'x', false)
  ok(okk and #notes == n0 + 1 and notes[#notes]:find('^aic: gd:') ~= nil, 'failing builtin gd is notified, not raised')
end

-- gd + send in chat
aic.show('questions')
vim.api.nvim_buf_set_lines(chat.buf, -2, -1, false, { '@server.js:3 why?' })
vim.api.nvim_win_set_cursor(0, { vim.api.nvim_buf_line_count(chat.buf), 2 })
vim.api.nvim_feedkeys('gd', 'x', false)
ok(at(root .. '/server.js', 3), 'gd in questions -> server.js:3 in the same window')
aic.show('questions')
vim.api.nvim_feedkeys(vim.keycode('<CR>'), 'x', false)
ok(wait(3000, function()
  return (read(log) or ''):find('ask --doc spec -- @server.js:3 why?', 1, true) ~= nil
end), 'chat <CR> sends anchors as-is')

-- global <prefix>g in a plain buffer
vim.cmd('enew')
vim.api.nvim_buf_set_lines(0, 0, -1, false, { 'go @src/app.js:9' })
vim.api.nvim_win_set_cursor(0, { 1, 5 })
vim.api.nvim_feedkeys(vim.keycode('<leader>zg'), 'x', false)
ok(at(root .. '/src/app.js', 9), '<prefix>g follows anchor in any buffer')

-- answer float: S appends first fenced block + submits, Y yanks, gd works
local function ask_float()
    aic.show('doc')
  vim.ui.input = function(_, cb2)
    cb2('fence it')
  end
  aic.ask()
  return wait(3000, function()
    return vim.api.nvim_get_current_line() == 'Here:'
  end)
end
ok(ask_float(), 'fenced answer float shown')
local fbuf, fwin = vim.api.nvim_get_current_buf(), vim.api.nvim_get_current_win()
ok(#vim.api.nvim_buf_get_extmarks(fbuf, anchors.ns, 0, -1, {}) == 1, 'anchor highlighted in answer float')
local cur = vim.api.nvim_buf_get_lines(sb, 0, -1, false)
local first = #cur + 1 + (cur[#cur] ~= '' and 1 or 0)
local last = first + 3
vim.api.nvim_feedkeys('S', 'x', false)
sl = vim.api.nvim_buf_get_lines(sb, 0, -1, false)
ok(sl[first] == '## From compiler' and sl[first + 2] == 'step one' and sl[last] == 'step two' and #sl == last,
  'S appended first fenced block under ## From compiler: heading')
ok(not vim.bo[sb].modified and read(spec_path):find('## From compiler', 1, true) ~= nil, 'S saved spec.md')
ok(wait(3000, function()
  return (read(log) or ''):find(('render --json --prompt selection --doc spec --from %d --to %d'):format(first, last), 1, true) ~= nil
end), ('S renders the selection template for lines %d-%d'):format(first, last))
ok(not vim.api.nvim_win_is_valid(fwin), 'S closed the float')
ok(wait(3000, function()
  return vim.api.nvim_buf_get_name(0) == 'aic://preview'
end), 'S: the preview opens in the window under the float')
single('S preview')
vim.cmd('write')
ok(wait(3000, function()
  return vim.api.nvim_buf_get_name(0) ~= 'aic://preview'
end) and vim.json.decode(read(root .. '/rendered.json')).receipt.prompt == 'selection', 'S preview :w sends it')

ok(ask_float(), 'second fenced answer float shown')
vim.api.nvim_feedkeys('Y', 'x', false)
ok(vim.fn.getreg('"') == 'step one\nstep two\n' and vim.fn.getregtype('"') == 'V', 'Y yanked first fenced block linewise')

ok(ask_float(), 'third fenced answer float shown')
fwin = vim.api.nvim_get_current_win()
vim.api.nvim_win_set_cursor(0, { 6, 5 })
vim.api.nvim_feedkeys('gd', 'x', false)
ok(at(root .. '/server.js', 3), 'gd in answer float -> server.js:3')
pcall(vim.api.nvim_win_close, fwin, true)

-- a block that brings its own heading gets no extra "## From compiler"
do
  local spec = require('aic.doc')
  local f, l = spec.append_section(nil, { '## Feature: x', 'do y' }, false)
  local cur = vim.api.nvim_buf_get_lines(sb, 0, -1, false)
  ok(cur[f] == '## Feature: x' and cur[l] == 'do y' and cur[f - 2] ~= '## From compiler',
    'heading-less append keeps the block heading only')
end

-- :Aic last-answer reopens the closed float with its keys
vim.cmd('Aic last-answer')
ok(vim.api.nvim_win_get_config(0).relative ~= '' and vim.api.nvim_get_current_line() == 'Here:',
  ':Aic last-answer reopened the last answer')
vim.api.nvim_feedkeys('Y', 'x', false)
ok(vim.fn.getreg('"') == 'step one\nstep two\n', 'reopened float keeps its Y key')

-- S is one-shot per answer, also across :Aic last-answer
local function submits()
  return count(read(log), 'render %-%-json %-%-prompt selection %-%-doc spec %-%-from')
end
local n_sub = submits()
vim.cmd('Aic last-answer')
vim.api.nvim_feedkeys('S', 'x', false)
ok(wait(3000, function()
  return submits() == n_sub + 1
end), 'S on the reopened answer submits once')
vim.cmd('Aic last-answer')
fwin = vim.api.nvim_get_current_win()
vim.api.nvim_feedkeys('S', 'x', false)
ok(notes[#notes]:find('^aic: already appended to the doc') ~= nil, 'second S says the block is already in the doc')
vim.wait(300)
ok(submits() == n_sub + 1, 'second S did not submit again')
pcall(vim.api.nvim_win_close, fwin, true)

-- questions starting with `-` are not parsed as options
aic.show('doc')
vim.ui.input = function(_, cb2)
  cb2('-h what?')
end
aic.ask()
ok(wait(3000, function()
  return (read(log) or ''):find(' -- -h what?', 1, true) ~= nil
end), 'ask passes `--` before a question starting with -')
pcall(vim.api.nvim_win_close, vim.api.nvim_get_current_win(), true)
aic.continue('-x go')
ok(wait(3000, function()
  return (read(log) or ''):find('continue -- -x go', 1, true) ~= nil
end), 'continue passes `--` before the message')

---------------------------------------------------------------------------
-- usage: winbars, quota, 80% hint, :Aic usage float, compact/reset
do
  local usage = require('aic.usage')
  local function strip(s)
    return (s:gsub('%%#[^#]*#', ''):gsub('%%%*', ''):gsub('%%%%', '%%'))
  end
  -- show view `name` in the window, then evaluate that window's winbar
  local function bar_of(name)
    aic.show(name)
    local w = vim.api.nvim_get_current_win()
    return vim.api.nvim_eval_statusline(vim.wo[w].winbar, { winid = w, use_winbar = true, maxwidth = 300 }).str
  end
  -- the headless screen is 80 columns: check the full format here, narrow apart
  require('aic.usage').force_full = true
  local W_SPEC = 'compile · sonnet  ctx:[####------] 82k/200k (41%)  12 runs  $1.20'
  local W_TRACE = 'worker · sonnet  ctx 107k (?%)  turn 21'
  local W_CHAT = 'ask · opus  ctx:[######----] 126k/200k (63%)  9 turns  $2.85   5h:57% wk:15%'
  ok(wait(3000, function()
    return strip(usage.cache.questions) == W_CHAT
  end), 'chat winbar (ask + quota, inactive 0% bucket omitted): ' .. strip(usage.cache.questions))
  ok(strip(usage.cache.doc) == W_SPEC, 'spec winbar (compile): ' .. strip(usage.cache.doc))
  ok(strip(usage.cache.trace) == W_TRACE, 'trace winbar (worker, null ctx_window): ' .. strip(usage.cache.trace))
  ok(usage.cache.doc:find('%#AicUsageOk#[####------] 82k/200k (41%%)%*', 1, true) ~= nil, 'bar+percent colored with AicUsageOk')
  ok(bar_of('doc') == W_SPEC and bar_of('trace') == W_TRACE and bar_of('questions') == W_CHAT,
    'view winbars evaluate to the cached strings: ' .. vim.inspect({ bar_of('doc'), bar_of('trace'), bar_of('questions') }))
  aic.show('doc')
  ok(vim.api.nvim_get_option_value('winbar', { win = 0, scope = 'local' }):find('aic.usage', 1, true) ~= nil
    and vim.go.winbar == '', 'winbar is local (global empty)')
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  ok(vim.wo.winbar == '', 'the winbar goes away with the view (code in the same window has none)')
  aic.show('doc')
  ok(fresh_opts()[4] == '', 'the spec winbar does not leak into a fresh buffer')
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  single('winbar checks')
  aic.show('doc')
  vim.cmd('split') -- the user's own split
  local split_win = vim.api.nvim_get_current_win()
  vim.cmd.edit(vim.fn.fnameescape(root .. '/server.js'))
  ok(vim.wo[split_win].winbar == '', 'code opened in a split of a view has no winbar')
  vim.api.nvim_win_close(split_win, true)
  ok(usage.short_model('claude-fable-5-1') == 'fable' and usage.short_model('claude-haiku-5-5') == 'haiku',
    'short model names')

  -- quota omitted when null
  write(root .. '/quota.json', '{"sessions":{},"quota":null}')
  usage.fetch_quota()
  ok(wait(3000, function()
    return strip(usage.cache.questions) == 'ask · opus  ctx:[######----] 126k/200k (63%)  9 turns  $2.85'
  end), 'quota omitted when null: ' .. strip(usage.cache.questions))
  write(root .. '/quota.json', quota_json)
  usage.fetch_quota()
  ok(wait(3000, function()
    return strip(usage.cache.questions) == W_CHAT
  end), 'quota back')

  -- 80% hint: once per session per crossing
  local function hints()
    local n = 0
    for _, m in ipairs(notes) do
      if m:find('aic: ask context', 1, true) then
        n = n + 1
      end
    end
    return n
  end
  write(dir .. '/usage.json', usage_json(164000))
  ok(wait(3000, function()
    return vim.tbl_contains(notes, 'aic: ask context 82% — <leader>zU then C to compact (R to reset)')
  end), '80% hint notified')
  write(dir .. '/usage.json', usage_json(171000) .. ' ')
  ok(wait(3000, function()
    return strip(usage.cache.questions):find('86%', 1, true) ~= nil
  end) and hints() == 1, 'still above 80%: no second hint (' .. hints() .. ')')
  ok(usage.cache.questions:find('%#AicUsageHot#', 1, true) ~= nil, '>= 85% uses AicUsageHot')
  -- big but far from full (1M window): the token threshold hints anyway
  do
    local orig = read(dir .. '/usage.json')
    local u = vim.json.decode(orig)
    u.compile.session_id, u.compile.ctx_tokens, u.compile.ctx_window = 'BIG1', 260000, 1000000
    write(dir .. '/usage.json', vim.json.encode(u))
    ok(wait(3000, function()
      return vim.tbl_contains(notes, 'aic: compile context 26% — <leader>zU then c to compact (r to reset)')
    end), '250k-token hint on a 1M window')
    write(dir .. '/usage.json', orig .. '  ')
    wait(3000, function()
      return strip(usage.cache.doc or ''):find('41%', 1, true) ~= nil
    end)
  end

  -- narrow window: the bar is dropped, tokens/window (percent) stay
  do
    local usage_m = require('aic.usage')
    usage_m.force_full = false
    aic.show('doc')
    vim.cmd('vsplit') -- room to make one narrow
    local w = vim.api.nvim_get_current_win()
    vim.api.nvim_win_set_width(w, 30)
    local got = vim.api.nvim_win_call(w, function() return usage_m.winbar('doc') end)
    ok(strip(got) == 'compile · sonnet  ctx:82k/200k (41%)  12 runs  $1.20', 'narrow winbar drops the bar: ' .. strip(got))
    vim.api.nvim_win_close(w, true)
    usage_m.force_full = true
  end

  -- :Aic usage float
    vim.cmd('Aic usage')
  local ub = vim.api.nvim_get_current_buf()
  local ul = vim.api.nvim_buf_get_lines(ub, 0, -1, false)
  local ut = table.concat(ul, '\n')
  ok(vim.api.nvim_win_get_config(0).relative ~= '' and vim.bo[ub].filetype == 'markdown', ':Aic usage opens a markdown float')
  ok(ut:find('## compile · sonnet  `C1`', 1, true) and ut:find('- ctx `[####------]` 82k / 200k (41%)', 1, true)
    and ut:find('- 12 runs · $1.20', 1, true) and ut:find('- compacted from `C0abcdef`', 1, true), 'compile block')
  ok(ut:find('## ask · opus', 1, true) and ut:find('- ctx `[#########-]` 171k / 200k (86%)', 1, true)
    and ut:find('- 9 turns · $2.85', 1, true), 'ask block')
  ok(ut:find('## worker · sonnet', 1, true) and ut:find('- ctx 107k / ? (?%): the window size is learned on its next call', 1, true) and ut:find('- turn 21', 1, true), 'worker block')
  ok(ut:find('## account quota  (updated 30s ago)', 1, true) and ut:find('- 5h: 57%  resets in 3h30m', 1, true)
    and ut:find('- week: 15%  resets in 6d7h', 1, true) and ut:find('- Fable: 0%  resets in', 1, true), 'quota block: ' .. ut)
  local rows = {}
  for _, line in ipairs(ul) do
    if line:find('^| %d') then
      table.insert(rows, line)
    end
  end
  ok(#rows == 15, 'last calls capped at 15 (' .. #rows .. ')')
  ok(rows[1] and rows[1]:find('^| ' .. os.date('%H:%M', now - 60) .. ' | ask | ask #1 | 3 | 50k | 2k | 1k | $0.10 |') ~= nil
    and rows[2]:find('| compile | compile #1 |', 1, true) and rows[15]:find('| ask | ask #8 |', 1, true),
    'last calls newest first across compile+ask: ' .. tostring(rows[1]))
  local FOOT = '_c compact compile · C compact ask · w compact worker · r reset compile · R reset ask · q close_'
  ok(ul[#ul - 2] == FOOT and ul[#ul]:find('reset = free', 1, true) ~= nil, 'usage footer keys + cost note')

  -- c / R with confirmation stubbed to yes
  vim.ui.select = function(_, _, cb2)
    cb2('yes')
  end
  local uwin = vim.api.nvim_get_current_win()
  vim.api.nvim_feedkeys('c', 'x', false)
  local function last()
    local l = vim.api.nvim_buf_get_lines(ub, 0, -1, false)
    return l[#l]:find('compacting', 1, true) and l[#l] or l[#l - 2]
  end
  ok(last():find('compacting…', 1, true) ~= nil, 'footer shows compacting… while running')
  ok(wait(3000, function()
    return (read(log) or ''):find('compact compile\n', 1, true) ~= nil and last() == FOOT
  end), 'c runs `aic compact compile` and re-renders')
  ok(vim.tbl_contains(notes, 'compacted compile'), 'compact result notified')
  vim.api.nvim_feedkeys('R', 'x', false)
  ok(wait(3000, function()
    return (read(log) or ''):find('compact ask --reset', 1, true) ~= nil and last() == FOOT
  end) and vim.api.nvim_win_is_valid(uwin), 'R runs `aic compact ask --reset`, float stays open')
  local asked
  vim.ui.select = function(_, o, cb2)
    asked = o.prompt
    cb2('yes')
  end
  vim.api.nvim_feedkeys('w', 'x', false)
  ok(asked == 'aic: compact the worker session?', 'w asks yes/no first: ' .. tostring(asked))
  ok(wait(3000, function()
    return (read(log) or ''):find('compact worker\n', 1, true) ~= nil and last() == FOOT
  end) and vim.tbl_contains(notes, 'compacted worker') and vim.api.nvim_win_is_valid(uwin),
    'w runs `aic compact worker`, notifies, float stays open')
  write(root .. '/refuse', '')
  vim.api.nvim_feedkeys('w', 'x', false)
  ok(wait(3000, function()
    return vim.tbl_contains(notes, 'aic compact worker failed (1): dialog open')
      and last() == FOOT
  end), 'worker compact refusal notified as an error')
  os.remove(root .. '/refuse')
  vim.ui.select = function(_, _, cb2)
    cb2('no')
  end
  local before = read(log)
  vim.api.nvim_feedkeys('w', 'x', false)
  vim.wait(200)
  ok(read(log) == before, 'w answered no runs nothing')
  pcall(vim.api.nvim_win_close, uwin, true)
  ok(vim.deep_equal(vim.fn.getcompletion('Aic compact a', 'cmdline'), { 'ask' })
    and vim.deep_equal(vim.fn.getcompletion('Aic compact ', 'cmdline'), { 'compile', 'ask', 'worker' })
    and vim.deep_equal(vim.fn.getcompletion('Aic reset ', 'cmdline'), { 'compile', 'ask' }), ':Aic compact/:Aic reset complete names')
  local before_rw = read(log)
  vim.cmd('Aic reset worker')
  vim.wait(200)
  ok(read(log) == before_rw and vim.tbl_contains(notes, 'aic: reset compile|ask'), ':Aic reset worker is refused (reset is compile|ask only)')
  vim.cmd('Aic compact worker')
  ok(wait(3000, function()
    local n = 0
    for _ in (read(log) or ''):gmatch('compact worker\n') do
      n = n + 1
    end
    return n == 3 and usage.running == nil
  end), ':Aic compact worker runs `aic compact worker`')
  vim.cmd('Aic reset compile')
  ok(wait(3000, function()
    return (read(log) or ''):find('compact compile --reset', 1, true) ~= nil
  end), ':Aic reset compile runs `aic compact compile --reset`')
  ok(vim.fn.maparg('<leader>zU', 'n') ~= '', '<prefix>U mapped')

  -- the winbar comes back with the view
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  ok(bar_of('questions'):find('^ask · opus') ~= nil and bar_of('doc') == W_SPEC,
    'winbars back when the views come back: ' .. vim.inspect({ bar_of('doc'), bar_of('questions') }))
  single('winbar views')
end

---------------------------------------------------------------------------
-- chat anchors: only the visible lines (±50) are highlighted
do
  local anchors = require('aic.anchors')
  local chat = require('aic.chat')
  local big = { '## Compiler' }
  for i = 1, 400 do
    big[#big + 1] = 'see @server.js:3 line ' .. i
  end
  write(dir .. '/chat.md', table.concat(big, '\n') .. '\n')
  ok(wait(3000, function()
    return vim.api.nvim_buf_line_count(chat.buf) > 400
  end), 'big chat.md rendered')
  aic.show('questions')
  local cw = vim.api.nvim_get_current_win()
  vim.api.nvim_win_set_cursor(cw, { vim.api.nvim_buf_line_count(chat.buf), 0 })
  anchors.highlight(chat.buf)
  local top, bot = unpack(vim.api.nvim_win_call(cw, function()
    return { vim.fn.line('w0'), vim.fn.line('w$') }
  end))
  local hm = vim.api.nvim_buf_get_extmarks(chat.buf, anchors.ns, 0, -1, {})
  local inside = #hm > 0
  for _, m in ipairs(hm) do
    if m[2] + 1 < top - 50 or m[2] + 1 > bot + 50 then
      inside = false
    end
  end
  ok(inside and #hm <= (bot - top + 1) + 100, ('chat highlights only visible ±50 lines (%d marks, view %d-%d)'):format(#hm, top, bot))
end

---------------------------------------------------------------------------
-- AI blame: drawn around the view (±200 lines), a push refetches only the
-- files it names
do
  local blame = require('aic.blame')
  local bl = {}
  for i = 1, 3000 do
    bl[i] = 'b' .. i
  end
  write(root .. '/src/big.js', table.concat(bl, '\n') .. '\n')
  local function app_runs(app_end)
    aig_spec[root].rev = aig_spec[root].rev + 1
    aig_spec[root].files['src/app.js'] = { text = read(root .. '/src/app.js'), runs = { { 2, -1 }, { app_end - 2, 0 }, { 10000, -1 } },
      changes = { ['0'] = aig_changes['0'] }, turns = { [K1] = aig_turns[K1] } }
    aig_spec[root].files['src/big.js'] = { text = read(root .. '/src/big.js'), runs = { { 3000, 0 } },
      changes = { ['0'] = aig_changes['0'] }, turns = { [K1] = aig_turns[K1] },
      detail = { ['2500'] = { turn_key = K1, tool = 'Edit', agent = 'greeting', ts = now, prompt = 'Add a greeting', hunks = {} } } }
    put_aig_spec()
  end
  app_runs(5)
  vim.cmd('silent! only')
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/big.js'))
  local bbuf = vim.api.nvim_get_current_buf()
  local bwin = vim.api.nvim_get_current_win()
  vim.cmd('botright split ' .. vim.fn.fnameescape(root .. '/src/app.js'))
  local abuf = vim.api.nvim_get_current_buf()
  vim.api.nvim_set_current_win(bwin)
  local function rows(b)
    local r = {}
    for _, m in ipairs(vim.api.nvim_buf_get_extmarks(b, blame.ns, 0, -1, {})) do
      r[#r + 1] = m[2]
    end
    return r
  end
  local function ids(b)
    local r = {}
    for _, m in ipairs(vim.api.nvim_buf_get_extmarks(b, blame.ns, 0, -1, {})) do
      r[#r + 1] = m[1]
    end
    return r
  end
  -- app.js was already open: the push brings its new blame
  local pid = tonumber(vim.split(read(fake_dir .. '/pids'), '\n')[1])
  local function push(files)
    local f = assert(io.open(fake_dir .. '/ctl.' .. pid, 'a'))
    f:write(vim.json.encode({ push = files }) .. '\n')
    f:close()
  end
  push({ 'src/app.js' })
  local h = vim.api.nvim_win_get_height(bwin)
  local br
  ok(wait(3000, function()
    br = rows(bbuf)
    return #br > 0 and vim.deep_equal(rows(abuf), { 2, 3, 4 })
  end), 'big file and app.js blamed')
  ok(#br > 0 and #br <= h + 2 * blame.margin + 1 and br[1] == 0,
    ('big run: colours only around the view (%d marks for 3000 lines)'):format(#br))
  vim.api.nvim_win_set_cursor(bwin, { 2500, 0 })
  vim.cmd('normal! zt')
  vim.api.nvim_exec_autocmds('WinScrolled', {})
  ok(wait(2000, function()
    local r = rows(bbuf)
    return vim.tbl_contains(r, 2499) and not vim.tbl_contains(r, 0)
  end), 'colours follow the view after WinScrolled')
  ok(blame.jump(1) == nil and blame.jump(-1) == 1, 'inside one big run: ]w finds none, [w goes to its start')
  vim.api.nvim_win_set_cursor(bwin, { 2500, 0 })
  blame.detail()
  ok(wait(3000, function()
    return vim.api.nvim_win_get_config(0).relative ~= ''
  end) and vim.api.nvim_buf_get_lines(0, 0, 1, false)[1] == '# Add a greeting', 'blame float on a line outside the drawn colours')
  vim.api.nvim_win_close(0, true)
  vim.api.nvim_set_current_win(bwin)
  local before_big = ids(bbuf)
  app_runs(7)
  push({ 'src/app.js' })
  ok(wait(3000, function()
    return vim.deep_equal(rows(abuf), { 2, 3, 4, 5, 6 })
  end), 'a pushed file refetched (app.js 3-7)')
  ok(vim.deep_equal(ids(bbuf), before_big), 'a file the push did not name is left alone (same extmark ids)')
end

---------------------------------------------------------------------------
-- debounce/throttle timers are reused across set_dir/activate
do
  local function timers()
    local n = 0
    vim.uv.walk(function(hd)
      if hd:get_type() == 'timer' and not hd:is_closing() then
        n = n + 1
      end
    end)
    return n
  end
  vim.wait(400)
  local before = timers()
  for _ = 1, 3 do
    state.deactivate()
    state.activate(root)
    wait(3000, function()
      return state.dir == dir
    end)
  end
  vim.wait(400)
  ok(state.dir == dir and timers() <= before, ('no timer leak on re-activate (%d -> %d)'):format(before, timers()))
end

---------------------------------------------------------------------------
-- docs: several files, compile only with the marker, diagnostics per doc
do
  local doc = require('aic.doc')
  local notes_path = root .. '/.aic/docs/notes.md'
  vim.cmd('silent! only') -- the signs test above made its own split
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  local answer = 'No'
  vim.ui.select = function(items, o, cb)
    if o.prompt and o.prompt:find('when saved', 1, true) then
      return cb(answer)
    end
    for _, it in ipairs(items) do -- the template picker: review
      if type(it) == 'table' and it.name == 'review' then
        return cb(it)
      end
    end
    cb(items[1])
  end
  vim.cmd('Aic doc-new notes')
  ok(vim.api.nvim_get_current_buf() == doc.bufnr('notes') and read(notes_path) == '# notes\n\n',
    ':Aic doc-new notes (compile: No) creates the doc without a marker and shows it here')
  single('new doc')
  ok(doc.current() == 'notes' and require('aic.view').name_of(0) == 'doc', 'notes is the current doc')
  local n_compile = count(read(log), 'compile')
  vim.api.nvim_buf_set_lines(0, -1, -1, false, { '- idea @src/app.js:3' })
  vim.cmd('silent write')
  vim.wait(300)
  ok(count(read(log), 'compile') == n_compile, ':w on a doc without the marker does not compile')
  answer = 'Yes'
  vim.cmd('Aic doc-new plan')
  ok(read(root .. '/.aic/docs/plan.md') == '<!-- aic: compile -->\n# plan\n\n', ':Aic doc-new plan (compile: Yes) writes the marker')
  vim.cmd('silent write')
  ok(wait(3000, function()
    return (read(log) or ''):find('compile --doc plan', 1, true) ~= nil
  end), ':w on a doc with the marker runs `aic compile --doc plan`')
  vim.cmd('Aic doc-new bad/name')
  ok(notes[#notes]:find('bad doc name', 1, true) ~= nil and not vim.uv.fs_stat(root .. '/.aic/docs/bad'), 'bad doc names are refused')
  -- per-doc diagnostics: notes gets its own, spec keeps its own
  vim.cmd('Aic doc notes')
  write(dir .. '/diagnostics.notes.json', vim.json.encode({ doc = 'notes', compiled_at = 9, upto_seq = 99, summary = 'notes ok',
    items = { { kind = 'incoherent', severity = 'error', file = 'doc', line = 3, message = 'which idea?' },
      { kind = 'model', severity = 'error', file = 'doc', line = 1, message = 'no' } } }))
  ok(wait(3000, function()
    return #vim.diagnostic.get(doc.bufnr('notes'), { namespace = doc.ns }) == 2
  end), 'diagnostics.notes.json -> inline diagnostics on notes')
  ok(#vim.diagnostic.get(doc.bufnr('spec'), { namespace = doc.ns }) == 1, 'spec keeps its own diagnostics')
  ok(vim.fn.getqflist({ title = 0 }).title == 'aic compile notes' and vim.tbl_contains(notes, 'aic compile notes: 2E 0W 0I — notes ok'),
    'notes compile -> quickfix list + summary named after the doc')
  require('aic.status').update()
  ok(aic.status():find('2E', 1, true) ~= nil, 'statusline counts the current doc (notes): ' .. aic.status())
  vim.cmd('Aic doc spec')
  ok(aic.status():find('1E', 1, true) ~= nil, 'statusline follows the doc entered (spec): ' .. aic.status())
  -- submit / ask / range carry the doc
  vim.cmd('Aic doc notes')
  vim.cmd('3,3Aic submit')
  ok(wait(3000, function()
    return (read(log) or ''):find('render --json --prompt review --doc notes --from 3 --to 3', 1, true) ~= nil
  end), 'range submit in notes -> render --doc notes --from 3 --to 3')
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  aic.submit({})
  ok(wait(3000, function()
    return (read(log) or ''):find('render --json --prompt review --doc notes\n', 1, true) ~= nil
  end), 'submit from code uses the last doc entered (notes)')
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js')) -- (leaves the preview: cancelled)
  aic.show('questions')
  chat.ask('which doc?')
  ok(wait(3000, function()
    return (read(log) or ''):find('ask --doc notes -- which doc?', 1, true) ~= nil
  end), 'questions ask about the last doc (notes)')
  -- picker
  vim.cmd('Aic docs')
  ok(wait(3000, function()
    return vim.api.nvim_get_current_buf() == doc.bufnr('spec')
  end) and (read(log) or ''):find('docs --json', 1, true) ~= nil, ':Aic docs lists docs (aic docs --json) and shows the pick')
  ok(vim.deep_equal(doc.names(), { 'notes', 'plan', 'spec' }), ':Aic doc completes doc names: ' .. table.concat(doc.names(), ' '))
  -- a typed .md is not doubled; a deleted last doc is not recreated by accident
  vim.cmd('Aic doc-new scratch.md')
  ok(vim.uv.fs_stat(root .. '/.aic/docs/scratch.md') ~= nil and not vim.uv.fs_stat(root .. '/.aic/docs/scratch.md.md'),
    ':Aic doc-new scratch.md makes scratch.md')
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  vim.cmd('bwipeout! ' .. doc.bufnr('scratch'))
  os.remove(root .. '/.aic/docs/scratch.md')
  ok(doc.last == 'scratch' and doc.current() == 'spec', 'the last doc deleted: the current doc falls back to spec')
  -- a typed .aic makes an (empty) concept doc, listed by its name
  vim.cmd('Aic doc-new tree.aic')
  ok(read(root .. '/.aic/docs/tree.aic') == '' and not vim.uv.fs_stat(root .. '/.aic/docs/tree.md')
    and doc.name_of(0) == 'tree' and vim.tbl_contains(doc.names(), 'tree'), ':Aic doc-new tree.aic makes the concept doc tree.aic')
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  vim.cmd('bwipeout! ' .. doc.bufnr('tree'))
  os.remove(root .. '/.aic/docs/tree.aic')
  -- a typed .aic never opens a .md of that name
  write(root .. '/.aic/docs/clash.md', '# clash\n')
  vim.cmd('Aic doc-new clash.aic')
  ok(notes[#notes]:find('already clash.md', 1, true) ~= nil and not vim.uv.fs_stat(root .. '/.aic/docs/clash.aic')
    and doc.name_of(0) ~= 'clash', ':Aic doc-new clash.aic with clash.md there is refused')
  os.remove(root .. '/.aic/docs/clash.md')
  -- the old concept marker in a .md: named on :w, never compiled
  write(root .. '/.aic/docs/old.md', '<!-- aic: compile concepts -->\nserver_app\n')
  vim.cmd('Aic doc old')
  local n_old = count(read(log), 'compile %-%-doc old')
  vim.cmd('silent write')
  vim.wait(300)
  ok(count(read(log), 'compile %-%-doc old') == n_old and notes[#notes]:find('concept docs are now old.aic', 1, true) ~= nil,
    ':w on a .md with the old concepts marker says to rename it and does not compile')
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  vim.cmd('bwipeout! ' .. doc.bufnr('old'))
  os.remove(root .. '/.aic/docs/old.md')
  -- removing a doc's diagnostics file clears them
  os.remove(dir .. '/diagnostics.notes.json')
  ok(wait(3000, function()
    return #vim.diagnostic.get(doc.bufnr('notes'), { namespace = doc.ns }) == 0
  end), 'diagnostics.notes.json removed -> notes diagnostics cleared')
  -- a doc opened through a symlinked path is still a doc
  local link = vim.fn.tempname()
  vim.uv.fs_symlink(root, link)
  vim.cmd.edit(vim.fn.fnameescape(link .. '/.aic/docs/plan.md'))
  ok(doc.name_of(0) == 'plan', 'a doc opened through a symlink is a doc: ' .. tostring(doc.name_of(0)))
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  -- the first doc of a project makes the docs dir
  local docs_dir = root .. '/.aic/docs'
  os.rename(docs_dir, docs_dir .. '.away')
  doc.ensure_file('fresh', false)
  ok(read(docs_dir .. '/fresh.md') == '# fresh\n\n', 'first doc in a project: the docs dir is made')
  vim.fn.delete(docs_dir, 'rf')
  os.rename(docs_dir .. '.away', docs_dir)
end

---------------------------------------------------------------------------
-- history: long lines are cut with … and readable in full under <CR>; the view
-- re-wraps on resize; nvim-ufo never keeps the trace's folds (it showed `0`)
do
  vim.cmd('silent! only')
  aic.show('trace')
  local tw = vim.api.nvim_get_current_win()
  local long = 'This worker message is much longer than the window is wide, so its end used to be lost '
    .. 'off the right edge with nothing to expand. THE END.'
  local cmdline = 'Bash: cd /some/long/project/path && python3 -m unittest discover tests 2>&1 | tail -20 && echo all done'
  local f2 = io.open(dir .. '/trace.jsonl', 'ab')
  f2:write(jl({ id = 'e20', seq = 20, ts = now + 30, kind = 'text', turn = 9, text = long }))
  f2:write(jl({ id = 'e21', seq = 21, ts = now + 31, kind = 'tool', turn = 9, tool = 'Bash', title = cmdline,
    why = 'Run the tests.', input = 'x', error = false }))
  f2:close()
  local function line_with(pat)
    for i, t in ipairs(vim.api.nvim_buf_get_lines(trace.buf, 0, -1, false)) do
      if t:find(pat, 1, true) then
        return i, t
      end
    end
  end
  ok(wait(3000, function()
    return line_with('◆ This worker message') ~= nil
  end), 'long text event rendered')
  -- turns start collapsed (config history_turns = 'closed'); <CR> on the header opens one, remembered
  local t9 = line_with('▸ Turn 9')
  ok(t9 and vim.fn.foldclosed(t9) == t9, 'a new turn arrives collapsed')
  vim.api.nvim_win_set_cursor(tw, { t9, 0 })
  trace.enter()
  ok(vim.fn.foldclosed(t9) == -1, '<CR> on a turn header opens it')
  local width = vim.api.nvim_win_get_width(tw)
  local hl, head = line_with('◆ This worker message')
  ok(head:sub(-3) == '…' and vim.fn.strdisplaywidth(head) < width, 'a long head line is cut to the window with …: ' .. head)
  ok(vim.fn.foldclosed(hl) == hl, '... and its details start hidden')
  local _, tail = line_with('THE END.')
  ok(tail and tail:find('^    ') ~= nil and vim.fn.strdisplaywidth(tail) < width, 'the full text is in the details, wrapped, not cut')
  vim.api.nvim_win_set_cursor(tw, { hl, 0 })
  trace.enter()
  ok(vim.fn.foldclosed(hl) == -1, '<CR> on a cut line shows the whole text')
  local bl, bhead = line_with('Bash: cd /some')
  ok(bhead:find('…', 1, true) ~= nil and vim.fn.foldclosed(bl) == bl, 'a long tool title is cut and expandable')
  vim.api.nvim_win_set_cursor(tw, { bl, 0 })
  trace.enter()
  ok(line_with('echo all done') ~= nil and line_with('Run the tests.') ~= nil, '... its details hold the full title and the why')
  -- re-wrapped to a narrower window (headless has no UI to resize: a test-only split narrows it);
  -- the cursor stays on its node while detail lines above it come and go
  local f4 = io.open(dir .. '/trace.jsonl', 'ab')
  f4:write(jl({ id = 'e25', seq = 25, ts = now + 35, kind = 'text', turn = 9, text = 'tabs\there\tand\tthere ' .. string.rep('word ', 30) }))
  f4:write(jl({ id = 'e26', seq = 26, ts = now + 36, kind = 'text', turn = 9, text = 'CURSOR TARGET' }))
  f4:close()
  ok(wait(3000, function()
    return line_with('CURSOR TARGET') ~= nil
  end), 'more events rendered')
  local _, tabbed = line_with('tabs')
  ok(not tabbed:find('\t') and vim.fn.strdisplaywidth(tabbed) < width, 'tabs become spaces and the line is still cut to the window')
  vim.api.nvim_win_set_cursor(tw, { (line_with('CURSOR TARGET')), 0 })
  vim.cmd('vertical new')
  local tmp = vim.api.nvim_get_current_win()
  vim.api.nvim_win_set_width(tw, 50)
  vim.api.nvim_exec_autocmds('WinResized', {})
  ok(wait(3000, function()
    local _, h = line_with('◆ This worker message')
    return h and vim.fn.strdisplaywidth(h) < 50
  end), 'a narrower window re-cuts the lines')
  ok(vim.api.nvim_get_current_line():find('CURSOR TARGET', 1, true) ~= nil or
    vim.api.nvim_buf_get_lines(trace.buf, vim.api.nvim_win_get_cursor(tw)[1] - 1, vim.api.nvim_win_get_cursor(tw)[1], false)[1]
      :find('CURSOR TARGET', 1, true) ~= nil, 'the cursor stays on its node across the re-wrap')
  vim.api.nvim_win_close(tmp, true)
  vim.api.nvim_exec_autocmds('WinResized', {})
  -- ufo: never loaded by aic; when it grabs the trace window anyway, aic takes it back
  local loaded = false
  package.preload.ufo = function()
    loaded = true
    return {}
  end
  require('aic.util').detach_ufo(trace.buf)
  ok(not loaded, 'detaching ufo never loads a lazy ufo')
  package.preload.ufo = nil
  local detached
  package.loaded.ufo = { detach = function(b) detached = b end }
  vim.api.nvim_win_call(tw, function()
    vim.cmd([[setlocal foldtext=v:lua.UfoLike() foldmethod=manual]])
  end)
  ok(wait(2000, function()
    return vim.wo[tw].foldtext == '' and vim.wo[tw].foldmethod == 'expr'
  end) and detached == trace.buf, 'another plugin changing the trace folds: aic detaches it and restores its own')
  -- only the fold text taken: what the human opened with zo stays open
  local hl2 = line_with('◆ This worker message')
  vim.api.nvim_win_call(tw, function()
    vim.cmd(hl2 .. 'foldclose')
    vim.cmd(hl2 .. 'foldopen') -- (zo: not recorded in M.folds)
    vim.cmd([[setlocal foldtext=v:lua.UfoLike()]])
  end)
  ok(wait(2000, function()
    return vim.wo[tw].foldtext == ''
  end) and vim.api.nvim_win_call(tw, function()
    return vim.fn.foldclosed(hl2)
  end) == -1, 'a foldtext-only takeover keeps the folds the human opened')
  package.loaded.ufo = nil
  -- a tool whose title the backend already cut (it ends in …): its input is the details
  local f3 = io.open(dir .. '/trace.jsonl', 'ab')
  f3:write(jl({ id = 'e22', seq = 22, ts = now + 32, kind = 'tool', turn = 9, tool = 'Bash', why = '', hunks = {},
    title = 'Bash: cd /home/someone/project && cat Mak…', file = vim.NIL, error = false,
    input = '{"command": "cd /home/someone/project && cat Makefile; ls vendor && echo \\"done\\" FULLCMD',
    detail = '$ cd /home/someone/project && cat Makefile; ls vendor && echo "done" FULLCMD' }))
  f3:write(jl({ id = 'e23', seq = 23, ts = now + 33, kind = 'tool', turn = 9, tool = 'Bash', why = '', hunks = {},
    title = 'Bash: Run the tests', file = vim.NIL, error = false, input = '{}',
    detail = 'Run the tests\n$ python3 -m unittest discover tests  # DETAILCMD' }))
  f3:write(jl({ id = 'e24', seq = 24, ts = now + 34, kind = 'tool', turn = 9, tool = 'Bash', why = '', hunks = {},
    title = 'Bash: ls', file = vim.NIL, error = false, input = '{"command": "ls"}', detail = '$ ls' }))
  f3:close()
  ok(wait(3000, function()
    return line_with('Bash: ls') ~= nil
  end), 'backend-cut tool titles rendered')
  ok(vim.fn.foldclosed((line_with('▸ Turn 9'))) == -1, 'an opened turn stays open when events arrive')
  local cl = line_with('cat Mak…')
  ok(vim.fn.foldclosed(cl) == cl, 'a title cut by the backend has details')
  vim.api.nvim_win_set_cursor(tw, { cl, 0 })
  trace.enter()
  local fl = line_with('FULLCMD')
  local full = fl and table.concat(vim.tbl_map(vim.trim, vim.api.nvim_buf_get_lines(trace.buf, cl, fl, false)), ' ')
  ok(full and full:find('$ cd /home/someone/project && cat Makefile; ls vendor && echo "done" FULLCMD', 1, true) ~= nil,
    '... <CR> shows its full command, wrapped: ' .. tostring(full))
  ok(state.seen.e22 == true, '... and marks it read')
  local dl = line_with('Bash: Run the tests')
  vim.api.nvim_win_set_cursor(tw, { dl, 0 })
  trace.enter()
  ok(line_with('DETAILCMD') ~= nil, 'a description in place of the command: the command is in the details')
  local ll = line_with('Bash: ls')
  ok(vim.fn.foldclosed(ll) == -1 and (trace.levels[ll] or ''):sub(1, 1) ~= '>', 'a short command shown whole: nothing to expand')
  vim.api.nvim_win_set_cursor(tw, { ll, 0 })
  ok(not state.seen.e24, 'not read yet')
  trace.enter()
  ok(state.seen.e24 == true and vim.api.nvim_get_current_buf() == trace.buf,
    '<CR> on a line with nothing to show or open still marks it read')
end

---------------------------------------------------------------------------
-- :Aic fix: proposals in a float, picked like radio buttons, applied in one undo step
do
  local doc = require('aic.doc')
  local fix = require('aic.fix')
  vim.cmd('Aic doc notes')
  local nb = doc.bufnr('notes')
  vim.api.nvim_buf_set_lines(nb, 0, -1, false, { '# notes', '', '- idea @src/app.js:3', '- unsaved' })
  write(dir .. '/diagnostics.notes.json', vim.json.encode({ doc = 'notes', compiled_at = 11, upto_seq = 99, summary = 's',
    items = { { kind = 'incoherent', severity = 'error', file = 'doc', line = 3, message = 'which idea?' },
      { kind = 'model', severity = 'warning', file = 'doc', line = 1, message = 'title?' },
      { kind = 'unspecified', severity = 'info', file = 'src/app.js', line = 9, message = 'cache' } } }))
  ok(wait(3000, function()
    return #vim.diagnostic.get(nb, { namespace = doc.ns }) == 2
  end), 'notes has two doc diagnostics before fixing')
  write(root .. '/fixes.json', vim.json.encode({ doc = 'notes', compiled_at = 11, created_at = 1,
    fixes = {
      { id = 1, item = 1, title = 'Name the idea', why = 'Say which one.', kind = 'incoherent', message = 'which idea?',
        edits = { { old = '- idea @src/app.js:3', new = '- greeting idea @src/app.js:3', line = 3, end_line = 3 } }, conflicts = { 2 } },
      { id = 2, item = 1, title = 'Drop the idea', why = '', edits = { { old = '- idea @src/app.js:3\n', new = '', line = 3, end_line = 3 } },
        conflicts = { 1 } },
      { id = 3, item = 2, title = 'Title it', why = 'w', edits = { { old = '# notes', new = '# Notes: greeting', line = 1, end_line = 1 } },
        conflicts = {} },
      { id = 4, title = 'Stale one', edits = { { old = 'not in the doc', new = 'x', line = 9, end_line = 9 } }, conflicts = {} },
    },
    rejected = { { title = 'Twice', reason = 'its text occurs 2 times in the doc' } },
    skipped = { { item = 3, message = 'cache', reason = 'the worker should drop it' } } }))
  local function fbuf_lines()
    return vim.api.nvim_buf_get_lines(0, 0, -1, false)
  end
  local function line_of(pat)
    for i, l in ipairs(fbuf_lines()) do
      if l:find(pat, 1, true) then
        return i
      end
    end
  end
  local function press_on(pat, key)
    vim.api.nvim_win_set_cursor(0, { line_of(pat), 0 })
    vim.api.nvim_feedkeys(vim.keycode(key), 'x', false)
  end
  vim.cmd('Aic fix')
  ok(wait(3000, function()
    return line_of('( ) 1. Name the idea') ~= nil
  end), ':Aic fix shows the proposed fixes in a float, none picked')
  local fwin = vim.api.nvim_get_current_win()
  ok(vim.api.nvim_win_get_config(fwin).relative ~= '' and #solid_wins() == 1 and #vim.api.nvim_list_tabpages() == 1,
    'the fix list is a float: one tab, one window')
  ok((read(log) or ''):find('fix --doc notes --json --content-file ', 1, true) ~= nil
    and (read(root .. '/fixcontent.md') or ''):find('- unsaved', 1, true) ~= nil,
    'aic fix gets the unsaved buffer text')
  ok(line_of('stale: its text is no longer in the doc') ~= nil and line_of('✗ unusable: Twice') ~= nil
    and line_of('not a doc fix: #3 cache — the worker should drop it') ~= nil, 'stale, unusable and skipped fixes are listed')
  press_on('1. Name the idea', '<Space>')
  ok(line_of('(•) 1. Name the idea') ~= nil, '<Space> picks a fix')
  press_on('2. Drop the idea', '<Space>')
  ok(line_of('(•) 2. Drop the idea') ~= nil and line_of('( ) 1. Name the idea') ~= nil,
    'picking a fix that changes the same text unpicks the other (radio)')
  press_on('4. Stale one', '<Space>')
  ok(line_of('( ) 4. Stale one') ~= nil, 'a stale fix cannot be picked')
  press_on('3. Title it', '<Tab>')
  ok(line_of('      - # notes') ~= nil and line_of('      + # Notes: greeting') ~= nil, '<Tab> shows the edit as a diff')
  press_on('3. Title it', '<Space>')
  press_on('1. Name the idea', '<Space>')
  ok(line_of('(•) 1.') and line_of('( ) 2.') and line_of('(•) 3.'), 'picked: 1 and 3')
  vim.api.nvim_feedkeys(vim.keycode('<CR>'), 'x', false)
  ok(not vim.api.nvim_win_is_valid(fwin) and vim.api.nvim_get_current_buf() == nb, '<CR> closes the float and shows the doc')
  ok(vim.deep_equal(vim.api.nvim_buf_get_lines(nb, 0, -1, false), { '# Notes: greeting', '', '- greeting idea @src/app.js:3', '- unsaved' })
    and vim.bo[nb].modified, 'the picked fixes are applied to the buffer, unsaved')
  ok(#vim.diagnostic.get(nb, { namespace = doc.ns }) == 0, 'the fixed items are hidden until the next compile')
  single('fix applied')
  vim.cmd('silent undo')
  ok(vim.deep_equal(vim.api.nvim_buf_get_lines(nb, 0, -1, false), { '# notes', '', '- idea @src/app.js:3', '- unsaved' }),
    'one u undoes every applied fix')
  -- :Aic fix! shows the last proposal: undone fixes stay applied (never twice)
  vim.api.nvim_buf_set_lines(nb, 3, 4, false, {})
  vim.cmd('Aic fix!')
  ok(line_of('(✓) 1. Name the idea') ~= nil and line_of('2. Drop the idea  doc:3  its alternative 1 is applied') ~= nil,
    ':Aic fix! reopens; undone fixes stay applied, their alternatives blocked')
  vim.cmd('close')
  -- :Aic fix asks again: a fresh proposal; an edit through the last line
  vim.cmd('Aic fix')
  ok(wait(3000, function()
    return line_of('( ) 1. Name the idea') ~= nil
  end), ':Aic fix again offers the undone fixes')
  press_on('2. Drop the idea', '<Space>')
  vim.api.nvim_feedkeys(vim.keycode('<CR>'), 'x', false)
  ok(vim.deep_equal(vim.api.nvim_buf_get_lines(nb, 0, -1, false), { '# notes', '' }), 'an edit through the last line applies')
  vim.cmd('Aic fix!')
  ok(line_of('(✓) 2. Drop the idea') ~= nil and line_of('stale: its text is no longer in the doc', 1) ~= nil,
    'applied fixes stay marked; ones it removed the text of are stale')
  vim.cmd('close')
  -- a failure shows in the float
  write(root .. '/fixfail', '')
  vim.cmd('Aic fix')
  ok(wait(3000, function()
    return line_of('no diagnostics to fix in notes') ~= nil
  end), 'aic fix failing shows its error in the float')
  vim.cmd('close')
  os.remove(root .. '/fixfail')
  vim.cmd('silent undo')
  vim.cmd('silent write')
  ok(fix.last and fix.last.doc == 'notes', 'the last proposal is kept')
end

-- :Aic fix edge cases: the end of the doc, touching edits, applied state
do
  local doc = require('aic.doc')
  local fix = require('aic.fix')
  doc.ensure_file('edge', false)
  vim.cmd('Aic doc edge')
  local eb = doc.bufnr('edge')
  local function lines_now()
    return vim.api.nvim_buf_get_lines(eb, 0, -1, false)
  end
  local function line_of(pat)
    for i, l in ipairs(vim.api.nvim_buf_get_lines(0, 0, -1, false)) do
      if l:find(pat, 1, true) then
        return i
      end
    end
  end
  local n = 0
  -- set the doc, propose `fixes`, pick `picks` and apply
  local function run(lines, fixes, picks)
    vim.cmd('Aic doc edge')
    vim.api.nvim_buf_set_lines(eb, 0, -1, false, lines)
    for i, f in ipairs(fixes) do
      f.id, f.title, f.conflicts = i, f.title or ('fix ' .. i), f.conflicts or {}
      for _, e in ipairs(f.edits) do
        e.line, e.end_line = 1, 1
      end
    end
    n = n + 1
    write(root .. '/fixes.json', vim.json.encode({ doc = 'edge', created_at = n, fixes = fixes, rejected = {}, skipped = {} }))
    vim.cmd('Aic fix')
    wait(3000, function()
      return line_of('. fix 1') ~= nil or line_of('. ' .. (fixes[1].title or '')) ~= nil
    end)
    for _, id in ipairs(picks or {}) do
      vim.api.nvim_win_set_cursor(0, { line_of(('%d. '):format(id)), 0 })
      vim.api.nvim_feedkeys(' ', 'x', false)
    end
    if picks then
      vim.api.nvim_feedkeys(vim.keycode('<CR>'), 'x', false)
    end
  end
  run({ '# t', 'items' }, { { edits = { { old = 's\n', new = '' } } } }, { 1 })
  ok(vim.deep_equal(lines_now(), { '# t', 'item' }), 'deleting text that ends at the end of the doc removes only that text: '
    .. table.concat(lines_now(), '|'))
  run({ '# t', 'abc foo' }, { { edits = { { old = 'foo\n', new = '' } } } }, { 1 })
  ok(vim.deep_equal(lines_now(), { '# t', 'abc ' }), '... mid-line too')
  run({ 'prev', 'last' }, { { edits = { { old = '\nlast\n', new = '' } } } }, { 1 })
  ok(vim.deep_equal(lines_now(), { 'prev' }), '... and starting with a newline')
  run({ '- a', '- b', '- c' }, { { edits = { { old = '- b\n', new = '- B\n' } } }, { edits = { { old = '- c\n', new = '' } } } }, { 1, 2 })
  ok(vim.deep_equal(lines_now(), { '- a', '- B' }), 'touching edits of two fixes both apply')
  vim.cmd('silent undo')
  ok(vim.deep_equal(lines_now(), { '- a', '- b', '- c' }), '... and one u undoes both')
  -- a fix edited after it was applied stays applied (never applied twice)
  run({ '# t', '- retry' }, { { title = 'Count', edits = { { old = '- retry', new = '- retry 3 times' } } } }, { 1 })
  vim.api.nvim_buf_set_lines(eb, 1, 2, false, { '- retry 4 times' })
  vim.cmd('Aic fix!')
  ok(line_of('(✓) 1. Count') ~= nil, 'a fix edited after applying stays applied')
  vim.cmd('close')
  -- undo it, redo it: applied again (never offered twice)
  vim.cmd('silent undo')
  vim.cmd('silent undo')
  vim.cmd('silent redo')
  vim.cmd('silent redo')
  vim.cmd('Aic fix!')
  ok(line_of('(✓) 1. Count') ~= nil and lines_now()[2] == '- retry 4 times', 'undo + redo: the fix is applied again')
  vim.cmd('close')
  -- undone: still applied (never offered twice; :Aic fix asks again)
  vim.cmd('silent undo')
  vim.cmd('silent undo')
  vim.cmd('Aic fix!')
  ok(line_of('(✓) 1. Count') ~= nil, 'undone: the fix stays applied')
  vim.cmd('close')
  -- the apply trimmed from the undo history: still applied
  run({ '# t', '- retry' }, { { title = 'Count', edits = { { old = '- retry', new = '- retry 3 times' } } } }, { 1 })
  vim.bo[eb].undolevels = 1
  for _, t in ipairs({ '# t2', '# t3', '- retry 4 times' }) do
    vim.cmd('let &g:undolevels = &g:undolevels')
    vim.api.nvim_buf_set_lines(eb, t:sub(1, 1) == '#' and 0 or 1, t:sub(1, 1) == '#' and 1 or 2, false, { t })
  end
  vim.cmd('Aic fix!')
  ok(line_of('(✓) 1. Count') ~= nil, 'an apply trimmed from the undo history still counts as applied')
  vim.cmd('close')
  vim.bo[eb].undolevels = -123456
  -- an applied insertion is "already in the doc" for a fresh copy of the proposal (e.g. after a restart)
  run({ '# t', 'L1', 'end' }, {
    { title = 'Insert', edits = { { old = 'L1\n', new = 'L1\nNEW\n' } }, conflicts = { 2 } },
    { title = 'Change', edits = { { old = 'L1\n', new = 'L1 changed\n' } }, conflicts = { 1 } },
  }, { 1 })
  ok(vim.deep_equal(lines_now(), { '# t', 'L1', 'NEW', 'end' }), 'insertion applied')
  vim.cmd('Aic fix!')
  ok(line_of('( ) 2. Change  doc:2  its alternative 1 is applied') ~= nil, 'the alternative of an applied fix is blocked')
  vim.api.nvim_feedkeys(vim.keycode('a<CR>'), 'x', false)
  ok(vim.deep_equal(lines_now(), { '# t', 'L1', 'NEW', 'end' }), 'pick-all + apply cannot apply it')
  vim.cmd('silent! close')
  fix.by_doc.edge = nil
  write(dir .. '/fixes.edge.json', read(root .. '/fixes.json')) -- (what the real backend writes)
  vim.cmd('Aic fix!')
  ok(line_of('( ) 1. Insert  doc:2  its text is already in the doc') ~= nil, 'reloaded: an applied insertion is already in the doc')
  vim.cmd('close')
  -- a new text that also appears elsewhere in the doc is not "already in the doc"
  run({ '```python', 'a', '```', '```pyhton', 'b', '```' }, { { title = 'Typo', edits = { { old = '```pyhton', new = '```python' } } } })
  ok(line_of('( ) 1. Typo  doc:4') ~= nil and not line_of('already in the doc'), 'a typo fix to a word used elsewhere can be picked')
  vim.cmd('close')
  -- multi-line text from the compiler renders on one line
  run({ '# t', 'x' }, { { title = 'Two\nlines', message = 'a\nb', kind = 'model', edits = { { old = 'x', new = 'y' } } } })
  ok(line_of('( ) 1. Two lines') ~= nil and line_of('[model] a b') ~= nil, 'newlines in titles/messages do not break the float')
  vim.cmd('close')
  vim.cmd('Aic doc edge')
  vim.cmd('silent write')
end

---------------------------------------------------------------------------
-- compiler templates: ask with a template; compile=NAME; the compile notice names a non-built-in template
do
  local ask = require('aic.ask')
  local chat = require('aic.chat')
  local doc = require('aic.doc')
  local real_select = vim.ui.select
  local offered
  vim.ui.select = function(items, o, cb)
    if o.prompt == 'aic: ask with' then
      offered = vim.tbl_map(function(t)
        return o.format_item(t)
      end, items)
      return cb(items[2])
    end
    return real_select(items, o, cb)
  end
  vim.cmd('Aic ask-template')
  ok(wait(3000, function()
    return ask.template == 'explain'
  end), ':Aic ask-template picks an ask template')
  ok(offered and #offered == 2 and offered[1]:find('* [built-in] ask', 1, true) == 1
    and offered[2]:find('[user] explain — Explain simply', 1, true) ~= nil, 'only ask templates are offered, the current one starred')
  vim.ui.select = real_select
  aic.show('questions')
  local marks = vim.api.nvim_buf_get_extmarks(chat.buf, -1, 0, -1, { details = true })
  local shown = false
  for _, m in ipairs(marks) do
    for _, c in ipairs(m[4].virt_text or {}) do
      shown = shown or c[1]:find('template: explain', 1, true) ~= nil
    end
  end
  ok(shown, 'the questions footer shows the template')
  chat.ask('templated?')
  ok(wait(3000, function()
    return (read(log) or ''):find('ask %-%-doc %S+ %-%-template explain %-%- templated%?') ~= nil
  end), 'questions are asked with --template: ' .. table.concat(vim.tbl_filter(function(l)
    return l:find('templated', 1, true) ~= nil
  end, vim.split(read(log) or '', '\n')), ' | '))
  vim.ui.input = function(_, cb)
    cb('at cursor?')
  end
  aic.ask()
  ok(wait(3000, function()
    return (read(log) or ''):find('ask %-%-doc %S+ %-%-context%-file %S+ %-%-template explain %-%- at cursor%?') ~= nil
  end), 'ask at cursor uses the template too')
  vim.cmd('close')
  vim.ui.input = function(_, cb)
    cb('instead?')
  end
  aic.whatif()
  ok(wait(3000, function()
    return (read(log) or ''):find('%-%-whatif %-%- instead%?') ~= nil
  end) and not (read(log) or ''):find('template explain --whatif', 1, true), 'what-if never takes the ask template')
  vim.cmd('silent! close')
  local n0 = #notes
  vim.cmd('Aic ask-template compile')
  ok(wait(3000, function()
    return #notes > n0 and notes[#notes]:find('no usable ask template compile', 1, true) ~= nil
  end) and ask.template == 'explain', ':Aic ask-template refuses a template that is not for asking')
  vim.cmd('Aic ask-template ask')
  ok(wait(3000, function()
    return ask.template == nil
  end), ':Aic ask-template ask goes back to the default')
  -- compile=NAME
  local m = doc.marker('<!-- aic: compile=plan prompt=review -->')
  ok(m.compile == true and m.compile_template == 'plan' and m.prompt == 'review', 'marker compile=NAME: compiles, with that template')
  -- the notice names a template that is not the built-in compile
  write(dir .. '/diagnostics.notes.json', vim.json.encode({ doc = 'notes', compiled_at = 77, summary = 'plan ok', items = {},
    template = { name = 'plan', source = 'project', shadows = { 'user' } } }))
  ok(wait(3000, function()
    for _, n in ipairs(notes) do -- (cut to the screen width)
      if n:find('aic compile notes [plan, project, shadows user]', 1, true) == 1 then
        return true
      end
    end
  end), 'the compile notice names a non-built-in template (and what it shadows)')
  local n2 = #notes
  doc.on_diagnostics('notes', { compiled_at = 77, items = {}, template = { name = 'plan', source = 'user' } }, true)
  ok(notes[n2 + 1] == 'aic: notes was last compiled with template [plan, user]', 'and at load time')
  write(dir .. '/diagnostics.notes.json', vim.json.encode({ doc = 'notes', compiled_at = 78, summary = 'std', items = {},
    template = { name = 'compile', source = 'built-in' } }))
  ok(wait(3000, function()
    return vim.tbl_contains(notes, 'aic compile notes: 0E 0W 0I — std')
  end), '... and not the built-in one')
end

---------------------------------------------------------------------------
-- sweep: no command or key ever adds a tab, a split or the quickfix window,
-- and no view pins its window
do
  vim.cmd('silent! only')
  vim.cmd('silent! tabonly')
  vim.cmd('cclose')
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  vim.ui.select = function(items, _, cb)
    cb(items[1])
  end
  vim.ui.input = function(_, cb)
    cb('sweep question')
  end
  local function qf_open()
    for _, w in ipairs(vim.api.nvim_tabpage_list_wins(0)) do
      if vim.bo[vim.api.nvim_win_get_buf(w)].buftype == 'quickfix' then
        return true
      end
    end
    return false
  end
  local function close_floats()
    for _, w in ipairs(vim.api.nvim_tabpage_list_wins(0)) do
      if vim.api.nvim_win_get_config(w).relative ~= '' then
        pcall(vim.api.nvim_win_close, w, true)
      end
    end
  end
  local steps = { 'Aic', 'Aic history', 'Aic questions', 'Aic doc', 'Aic toggle', 'Aic toggle', 'Aic diagnostics',
    'Aic next-unseen', 'Aic prev-unseen', 'Aic attach', 'Aic usage', 'Aic blame', 'Aic last-answer', 'Aic ask', 'Aic what-if',
    'Aic refresh', 'Aic compile', 'Aic hold', 'Aic continue', 'Aic fix', 'Aic fix!', 'Aic ask-template', 'Aic blame-show', 'Aic blame-lines', 'Aic run', 'Aic help', 'Aic help loop' }
  local keys = { 'z', 't', 'q', 'd', 'e', 'u', 'U', 'b', 'l', '?', 'w', 'h', 'c', 'g', ']', '[', 'a', 's', 'S', 'p', 'f', 'A', 'o', 'r', 'R' }
  for _, c in ipairs(steps) do
    pcall(vim.cmd, c)
    vim.wait(50)
    close_floats()
    ok(#vim.api.nvim_list_tabpages() == 1 and #solid_wins() == 1 and not qf_open(), ':' .. c .. ' keeps one tab, one window')
    ok(not vim.wo.winfixbuf, ':' .. c .. ' leaves the window unpinned')
  end
  for _, k in ipairs(keys) do
    pcall(vim.api.nvim_feedkeys, vim.keycode('<leader>z' .. k), 'x', false)
    vim.wait(50)
    close_floats()
    ok(#vim.api.nvim_list_tabpages() == 1 and #solid_wins() == 1 and not qf_open(), '<prefix>' .. k .. ' keeps one tab, one window')
  end
  -- views never land in special windows (quickfix, help)
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  local code_win = vim.api.nvim_get_current_win()
  vim.cmd('copen')
  local qf_win = vim.api.nvim_get_current_win()
  aic.show('trace')
  ok(vim.api.nvim_get_current_win() == code_win and vim.api.nvim_get_current_buf() == trace.buf
    and vim.bo[vim.api.nvim_win_get_buf(qf_win)].buftype == 'quickfix', 'a view from the quickfix window shows in the code window')
  vim.cmd('cclose')
  -- a float that is not aic's is never closed; aic's own are
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  local fb = vim.api.nvim_create_buf(false, true)
  local fw = vim.api.nvim_open_win(fb, true, { relative = 'editor', row = 1, col = 1, width = 20, height = 3 })
  aic.show('questions')
  ok(vim.api.nvim_win_is_valid(fw) and vim.api.nvim_get_current_buf() == require('aic.chat').buf
    and vim.api.nvim_get_current_win() ~= fw, 'a foreign float stays open; the view shows under it')
  vim.api.nvim_win_close(fw, true)
  local _, aw = require('aic.util').float({ 'x' }, {})
  aic.show('trace')
  ok(not vim.api.nvim_win_is_valid(aw) and vim.api.nvim_get_current_buf() == trace.buf, "aic's own float closes when a view is shown from it")
  -- 'nohidden' + unsaved spec: the refused switch is notified, not raised
  aic.show('doc')
  vim.o.hidden = false
  vim.api.nvim_buf_set_lines(0, -1, -1, false, { 'unsaved' })
  local n0 = #notes
  local okk = pcall(aic.show, 'trace')
  ok(okk and #notes > n0 and notes[#notes]:find('E37', 1, true) ~= nil and vim.api.nvim_get_current_buf() == spec.bufnr(),
    "'nohidden': switching away from an unsaved spec is notified (E37), not raised")
  vim.api.nvim_buf_set_lines(0, -2, -1, false, {})
  vim.bo.modified = false
  vim.o.hidden = true
  for _, name in ipairs({ 'trace', 'questions', 'doc' }) do
    vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
    aic.show(name)
    local vb = vim.api.nvim_get_current_buf()
    vim.cmd([[execute "normal! \<C-^>"]])
    ok(vim.api.nvim_get_current_buf() ~= vb and vim.api.nvim_buf_get_name(0) == root .. '/src/app.js',
      '<C-^> works from the ' .. name .. ' view')
  end
end

---------------------------------------------------------------------------
-- subagents: nested under their Agent call, running calls, gs view
do
  aic.show('trace')
  local function lines_of(b)
    return vim.api.nvim_buf_get_lines(b, 0, -1, false)
  end
  local function line_of(b, pat)
    for i, t in ipairs(lines_of(b)) do
      if t:find(pat, 1, true) then
        return i
      end
    end
  end
  local agents = {
    ['t-A1'] = { agent = 'ag1xxxxxxx', type = 'reviewer', description = 'review it', events = 3, calls = 1, state = 'running' },
    ['t-A2'] = { running = { id = 't-A2', ts = now + 102, kind = 'tool', turn = 50, tool = 'Agent',
      title = 'Agent: still going', why = 'in parallel', detail = 'still going\nthe prompt', hunks = {} } },
    ['t-A3'] = { ['in'] = 'ag1xxxxxxx', running = { id = 't-A3', ts = now + 103, kind = 'tool', turn = 1,
      tool = 'Agent', title = 'Agent: nested one', why = '', detail = 'nested one', hunks = {} } },
  }
  write(dir .. '/agents/ag1xxxxxxx.jsonl',
    jl({ id = 'sp', seq = 1, ts = now + 100, kind = 'prompt', turn = 1, text = 'Review the diff.' })
    .. jl({ id = 'sr', seq = 2, ts = now + 101, kind = 'tool', turn = 1, tool = 'Read', title = 'Read src/app.js',
      why = 'look first', file = 'src/app.js', hunks = {} })
    .. jl({ id = 'sx', seq = 3, ts = now + 104, kind = 'text', turn = 1, text = 'all good' }))
  write(dir .. '/agents.json', vim.json.encode(agents))
  f = io.open(dir .. '/trace.jsonl', 'ab')
  f:write(jl({ id = 'p50', seq = 50, ts = now + 99, kind = 'prompt', turn = 50, text = 'delegate it' }))
  f:write(jl({ id = 't-A1', seq = 51, ts = now + 100, kind = 'tool', turn = 50, tool = 'Agent', title = 'Agent: review it',
    why = 'delegating', detail = 'review it\nReview the diff.', hunks = {} }))
  f:close()
  ok(wait(3000, function()
    return line_of(trace.buf, '↳ reviewer ag1xxxx · 1 call · running') ~= nil
  end), 'subagent header under its Agent call')
  local a1, sh = line_of(trace.buf, 'Agent: review it'), line_of(trace.buf, '↳ reviewer')
  ok(vim.fn.foldlevel(sh) > vim.fn.foldlevel(a1) and line_of(trace.buf, 'Review the diff.') < sh,
    'subagent header inside the Agent call\'s details, after its prompt')
  ok(line_of(trace.buf, 'Agent: still going ⋯ running — in parallel') ~= nil, 'a running Agent call is shown')
  vim.api.nvim_win_set_cursor(0, { a1 - 1, 0 })
  vim.cmd('normal! zv')
  vim.api.nvim_win_set_cursor(0, { a1, 0 })
  trace.enter() -- the Agent call's details
  ok(vim.fn.foldclosed(sh) == sh, 'the subagent arrives folded inside the open Agent call')
  vim.api.nvim_win_set_cursor(0, { sh, 0 })
  trace.enter()
  local rl = line_of(trace.buf, 'Read src/app.js — look first')
  ok(rl and rl > sh and vim.fn.foldclosed(rl) == -1, '<CR> on the subagent header shows what it did')
  ok(not lines_of(trace.buf)[rl]:find('●', 1, true) and not table.concat(lines_of(trace.buf), '\n'):find('Turn 1  Review', 1, true),
    'nested events: no inbox glyph, no prompt repeated')
  ok(line_of(trace.buf, 'Agent: nested one ⋯ running') ~= nil and line_of(trace.buf, '◆ all good') ~= nil,
    'a running call inside the subagent, and its report')
  vim.api.nvim_win_set_cursor(0, { rl, 0 })
  ok(trace.agent_at() == 'ag1xxxxxxx' and trace.node_at().nested, 'a nested line belongs to its subagent')
  trace.next_unseen(1)
  local nn = trace.node_at()
  ok(not (nn and nn.nested), ']u never stops on a nested line')

  vim.api.nvim_win_set_cursor(0, { a1, 0 })
  trace.goto_agent()
  local sb = vim.api.nvim_get_current_buf()
  ok(vim.api.nvim_buf_get_name(sb) == 'aic://agent/ag1xxxxxxx' and trace.is_view(sb) and view.name_of(sb) == 'trace',
    'gs on the Agent call shows the subagent in its own view')
  ok((lines_of(sb)[1] or ''):find('⇡ reviewer ag1xxxx · running · Agent: review it', 1, true) == 1
    and line_of(sb, 'Turn 1  Review the diff.') and line_of(sb, 'Read src/app.js'),
    'subagent view: what started it, its turn, its events: ' .. vim.inspect(lines_of(sb)))
  ok(vim.fn.line('.') == vim.fn.line('$'), 'subagent view starts at its tail')
  ok(require('aic.ask').context().where == 'trace', 'ask context in a subagent view is the trace')
  f = io.open(dir .. '/agents/ag1xxxxxxx.jsonl', 'ab')
  f:write(jl({ id = 'sb', seq = 4, ts = now + 105, kind = 'tool', turn = 1, tool = 'Bash', title = 'Bash: run tests',
    why = '', hunks = {} }))
  f:close()
  agents['t-A1'].events, agents['t-A1'].calls = 4, 2
  write(dir .. '/agents.json', vim.json.encode(agents))
  ok(wait(3000, function()
    return line_of(sb, 'Bash: run tests') ~= nil and line_of(trace.buf, '· 2 calls ·') ~= nil
  end), 'subagent view and header follow its trace live')
  vim.api.nvim_win_set_cursor(0, { 1, 0 })
  trace.goto_agent()
  ok(vim.api.nvim_get_current_buf() == trace.buf, 'gs on the first line goes back to what started it')
  a1, sh = line_of(trace.buf, 'Agent: review it'), line_of(trace.buf, '↳ reviewer')
  vim.api.nvim_win_set_cursor(0, { a1, 0 })
  trace.enter()
  ok(vim.fn.foldclosed(a1) == a1, '<CR> hides the Agent call (its subagent open inside)')
  agents['t-A1'].state = 'done'
  write(dir .. '/agents.json', vim.json.encode(agents))
  ok(wait(3000, function()
    return line_of(trace.buf, '· 2 calls · done') ~= nil
  end) and vim.fn.foldclosed(a1) == a1, 'a hidden Agent call stays hidden when its open subagent re-renders')
  trace.enter()
  ok(vim.fn.foldclosed(a1) == -1 and vim.fn.foldclosed(sh) == -1, 'shown again: its subagent still open')
  -- the cursor on the ↳ line stays there while the subagent works (it shares its Agent call's event)
  vim.api.nvim_win_set_cursor(0, { sh, 0 })
  f = io.open(dir .. '/agents/ag1xxxxxxx.jsonl', 'ab')
  f:write(jl({ id = 'sc', seq = 5, ts = now + 106, kind = 'tool', turn = 1, tool = 'Bash', title = 'Bash: lint', why = '', hunks = {} }))
  f:close()
  agents['t-A1'].events, agents['t-A1'].calls = 5, 3
  write(dir .. '/agents.json', vim.json.encode(agents))
  ok(wait(3000, function()
    return line_of(trace.buf, '· 3 calls ·') ~= nil
  end) and vim.api.nvim_get_current_line():find('↳ reviewer', 1, true) ~= nil, 'cursor stays on the ↳ line across re-renders')
  ok(line_of(sb, 'Bash: lint') == nil, 'a hidden subagent view is not re-rendered')
  trace.goto_agent()
  ok(vim.api.nvim_get_current_buf() == sb and line_of(sb, 'Bash: lint') ~= nil, '...until it is shown again')
  ok((function()
    vim.api.nvim_win_set_cursor(0, { vim.fn.line('$'), 0 })
    trace.next_unseen(-1)
    return vim.fn.line('.') ~= 1
  end)() and trace.node_at(1).nested, 'the subagent view\'s first line is not an inbox item')
  vim.cmd([[execute "normal! \<C-o>"]])
  ok(vim.api.nvim_get_current_buf() == trace.buf, '<C-o> from the subagent view comes back to the history')
end

---------------------------------------------------------------------------
-- live model-call progress: .aic/progress/*.json -> statusline + echo area, then the summary once
do
  local live = require('aic.live')
  local aic = require('aic')
  local echoes = {}
  local real_echo = vim.api.nvim_echo
  vim.api.nvim_echo = function(chunks, history, opts)
    local s = ''
    for _, c in ipairs(chunks) do
      s = s .. c[1]
    end
    table.insert(echoes, { text = s, history = history })
    return real_echo(chunks, history, opts)
  end
  local columns = vim.o.columns
  vim.o.columns = 200 -- (the echo is cut to the echo area's width)
  ok(live.root == root, 'live progress watches the project: ' .. tostring(live.root))
  local s, us = vim.uv.gettimeofday()
  local p = root .. '/.aic/progress/' .. vim.fn.getpid() .. '-1.json'
  local call = {
    pid = vim.fn.getpid(), task = 'concepts', doc = 'flask', verb = 'Compiling', model = 'claude-sonnet-5-5',
    started = s + us / 1e6 - 12, updated = s + us / 1e6, state = 'running', doing = 'Read auth.py',
    text = 'checking the login path', tools = 1,
  }
  write(p, vim.json.encode(call))
  ok(wait(3000, function()
    return aic.status():find('compiling flask · 12s · Read auth.py', 1, true) ~= nil
  end), 'statusline shows the running call: ' .. aic.status())
  ok(wait(3000, function()
    for _, e in ipairs(echoes) do
      if e.text == 'aic: compiling flask · sonnet-5-5 · Read auth.py  checking the login path' and not e.history then
        return true
      end
    end
  end), 'echo area shows it with the model and the streaming text')
  local n_echo = #echoes
  vim.wait(700, function()
    return false
  end)
  ok(#echoes == n_echo, 'the echo is redrawn only when its text changes: ' .. (#echoes - n_echo))
  call.state, call.summary = 'done', 'Finished compile flask in 3.4s · 12.4k in / 380 out · cache 9.1k · $0.02'
  call.updated = call.started + 15.4
  write(p, vim.json.encode(call))
  ok(wait(3000, function()
    return vim.fn.filereadable(p) == 0
  end), 'a finished call is collected (its file deleted)')
  local last = echoes[#echoes]
  ok(last and last.history and last.text == 'aic: ' .. call.summary, 'then its summary, once: ' .. vim.inspect(last))
  ok(not aic.status():find('compiling flask', 1, true), 'and the statusline lets it go: ' .. aic.status())
  -- a summary left from before (e.g. a terminal run an hour ago) is collected without an echo
  local n = #echoes
  write(p, vim.json.encode(vim.tbl_extend('force', call, { updated = call.started - 3600 })))
  ok(wait(3000, function()
    return vim.fn.filereadable(p) == 0
  end) and #vim.tbl_filter(function(e)
    return e.text:find('Finished', 1, true) ~= nil
  end, vim.list_slice(echoes, n + 1)) == 0, 'an old summary is not echoed')
  -- a running file with a live pid (reused) but no update for over 10s is dropped
  call.state, call.summary, call.updated = 'running', nil, call.started - 30
  write(p, vim.json.encode(call))
  ok(wait(3000, function()
    return vim.fn.filereadable(p) == 0
  end) and next(live.calls) == nil, 'a running call not updated for 10s is dropped')
  -- a call whose process died mid-way is dropped
  call.pid, call.state = 999999999, 'running'
  write(p, vim.json.encode(call))
  ok(wait(3000, function()
    return vim.fn.filereadable(p) == 0
  end) and next(live.calls) == nil, 'a dead running call is dropped')
  vim.api.nvim_echo = real_echo
  vim.o.columns = columns
  -- Neovim quitting kills the aic commands still running (they kill their claude)
  do
    local backend = require('aic.backend')
    local cfg0 = require('aic.config').options
    local bin0, done = cfg0.bin, nil
    cfg0.bin = 'sh'
    backend.run({ '-c', 'sleep 30' }, root, function(_, _, _, code)
      done = code
    end)
    cfg0.bin = bin0
    ok(next(backend.runs) ~= nil, 'a running aic command is tracked')
    backend.stop_runs()
    ok(wait(3000, function()
      return done ~= nil
    end) and next(backend.runs) == nil, 'stop_runs (VimLeavePre) ends it: ' .. tostring(done))
  end
  -- every aic run asks for progress files (AIC_PROGRESS)
  local cfg = require('aic.config').options
  local bin, got = cfg.bin, nil
  cfg.bin = 'sh'
  vim.env.FORCE_COLOR = '1'
  require('aic.backend').run({ '-c', 'printf %s,%s "$AIC_PROGRESS" "$NO_COLOR"' }, root, function(_, out)
    got = out
  end)
  ok(wait(3000, function()
    return got ~= nil
  end) and got == '1,1', 'backend runs aic with AIC_PROGRESS=1 and NO_COLOR=1: ' .. tostring(got))
  vim.env.FORCE_COLOR = nil
  -- the real aic, as the plugin runs it, with FORCE_COLOR in the editor's environment: plain
  cfg.bin = vim.fn.fnamemodify(plugin_dir, ':h') .. '/bin/aic'
  got = nil
  vim.env.FORCE_COLOR = '1'
  require('aic.backend').run({ 'docs' }, root, function(_, out)
    got = out
  end)
  ok(wait(5000, function()
    return got ~= nil
  end) and got:find('spec', 1, true) and not got:find('\27[', 1, true), 'aic output stays plain in Neovim: ' .. vim.inspect(got))
  vim.env.FORCE_COLOR = nil
  cfg.bin = bin
end

---------------------------------------------------------------------------
-- :Aic SUB: one command with subcommands (the old one-per-action commands are gone)
do
  local old = { 'AicToggle', 'AicHistory', 'AicQuestions', 'AicDocs', 'AicDoc', 'AicPrompts', 'AicDocNew', 'AicSubmit',
    'AicSubmitNow', 'AicHold', 'AicContinue', 'AicSkill', 'AicCompile', 'AicFix', 'AicAsk', 'AicAskTemplate',
    'AicLastAnswer', 'AicWhatIf', 'AicChat', 'AicBlame', 'AicBlameShow', 'AicBlameLines', 'AicAttach', 'AicDiagnostics',
    'AicNextUnseen', 'AicPrevUnseen', 'AicNextTouched', 'AicPrevTouched', 'AicRefresh', 'AicUsage', 'AicCompact',
    'AicReset' }
  ok(#vim.tbl_filter(function(n)
    return vim.fn.exists(':' .. n) == 2
  end, old) == 0, 'the old one-per-action commands are gone')
  local subs = { 'accept', 'ask', 'ask-template', 'attach', 'blame', 'blame-lines', 'blame-show', 'build', 'chat', 'compact', 'compile',
    'concepts', 'continue', 'diagnostics', 'doc', 'doc-new', 'docs', 'expand', 'find', 'fix', 'grant-end', 'graph', 'help',
    'history', 'hold', 'hover',
    'last-answer', 'next-touched', 'next-unseen', 'prev-touched', 'prev-unseen', 'preview', 'prompts', 'questions', 'readers',
    'refresh', 'reset', 'run', 'skill', 'submit', 'submit-now', 'tests', 'toggle', 'touch', 'turn', 'usage', 'what-if', 'worker' }
  ok(vim.deep_equal(vim.fn.getcompletion('Aic ', 'cmdline'), subs), ':Aic completes its subcommands: '
    .. table.concat(vim.fn.getcompletion('Aic ', 'cmdline'), ' '))
  ok(vim.deep_equal(vim.fn.getcompletion('Aic su', 'cmdline'), { 'submit', 'submit-now' })
    and vim.deep_equal(vim.fn.getcompletion("'<,'>Aic fi", 'cmdline'), { 'find', 'fix' })
    and vim.deep_equal(vim.fn.getcompletion('3,4Aic sub', 'cmdline'), { 'submit', 'submit-now' }),
    'subcommands complete by prefix, also after a range')
  ok(vim.deep_equal(vim.fn.getcompletion('Aic compact a', 'cmdline'), { 'ask' })
    and vim.deep_equal(vim.fn.getcompletion('Aic compact ', 'cmdline'), { 'compile', 'ask', 'worker' })
    and vim.deep_equal(vim.fn.getcompletion('Aic reset ', 'cmdline'), { 'compile', 'ask' })
    and vim.deep_equal(vim.fn.getcompletion('Aic doc sp', 'cmdline'), { 'spec' })
    and #vim.fn.getcompletion('Aic hold ', 'cmdline') == 0, 'then what the old command completed')
  -- every subcommand reaches its function (stubbed here), with what the old command passed
  local fns = { 'toggle', 'show', 'docs', 'doc', 'doc_new', 'prompts', 'submit', 'build', 'hold', 'continue', 'skill', 'compile',
    'fix', 'ask', 'ask_template', 'whatif', 'chat', 'blame', 'blame_show', 'blame_lines', 'attach', 'diagnostics',
    'next_unseen', 'next_touched', 'refresh', 'usage', 'compact', 'run', 'open', 'touch', 'turn', 'graph', 'tests', 'find',
    'hover', 'expand', 'grant_end', 'concepts', 'help', 'readers', 'accept', 'preview', 'worker' }
  local calls, saved = {}, {}
  for _, f in ipairs(fns) do
    saved[f] = aic[f]
    aic[f] = function(...)
      table.insert(calls, { f, ... })
    end
  end
  local ask_mod = require('aic.ask')
  local reopen0 = ask_mod.reopen
  ask_mod.reopen = function()
    table.insert(calls, { 'reopen' })
  end
  local want = { toggle = 'toggle', history = 'show', questions = 'show', docs = 'docs', doc = 'doc',
    ['doc-new'] = 'doc_new', prompts = 'prompts', submit = 'submit', ['submit-now'] = 'submit', build = 'build',
    hold = 'hold',
    continue = 'continue', skill = 'skill', compile = 'compile', fix = 'fix', ask = 'ask',
    ['ask-template'] = 'ask_template', ['last-answer'] = 'reopen', ['what-if'] = 'whatif', chat = 'chat',
    blame = 'blame', ['blame-show'] = 'blame_show', ['blame-lines'] = 'blame_lines', attach = 'attach',
    diagnostics = 'diagnostics', ['next-unseen'] = 'next_unseen', ['prev-unseen'] = 'next_unseen',
    ['next-touched'] = 'next_touched', ['prev-touched'] = 'next_touched', refresh = 'refresh', usage = 'usage',
    compact = 'compact', reset = 'compact', run = 'run', touch = 'touch', turn = 'turn', graph = 'graph', tests = 'tests',
    find = 'find', hover = 'hover', expand = 'expand', ['grant-end'] = 'grant_end', concepts = 'concepts', help = 'help',
    readers = 'readers', accept = 'accept', preview = 'preview', worker = 'worker' }
  local bad = {}
  for _, s in ipairs(subs) do
    calls = {}
    vim.cmd('Aic ' .. s .. ((s == 'chat' or s == 'compact' or s == 'reset') and ' ask' or ''))
    if not (#calls == 1 and calls[1][1] == want[s]) then
      table.insert(bad, s)
    end
  end
  ok(#bad == 0, 'every subcommand reaches its function' .. (#bad > 0 and (': not ' .. table.concat(bad, ', ')) or ''))
  calls = {}
  vim.cmd('Aic hold " note')
  vim.cmd('Aic " note')
  ok(vim.deep_equal(calls, { { 'hold' }, { 'open' } }), 'a trailing " comment after a subcommand without arguments')
  calls = {}
  vim.cmd('Aic history')
  vim.cmd('Aic questions')
  vim.cmd('Aic prev-unseen')
  vim.cmd('Aic reset compile')
  vim.cmd('Aic compact worker')
  vim.cmd('Aic')
  ok(vim.deep_equal(calls, { { 'show', 'trace' }, { 'show', 'questions' }, { 'next_unseen', -1 },
    { 'compact', 'compile', true }, { 'compact', 'worker', false }, { 'open' } }), 'their arguments; bare :Aic opens')
  calls = {}
  vim.cmd('Aic find where are failed logins counted')
  vim.cmd('Aic find!')
  vim.cmd('Aic touch auth.py:142')
  ok(vim.deep_equal(calls, { { 'find', 'where are failed logins counted', false }, { 'find', '', true },
    { 'touch', 'auth.py:142' } }), 'find takes raw text (no quotes) and !; touch its argument')
  -- ranges: as before (range = 0 without one), and the bang on the subcommand
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  calls = {}
  vim.cmd('3,3Aic submit')
  vim.cmd('Aic submit')
  vim.cmd('2,4Aic submit-now')
  vim.cmd('5Aic fix')
  vim.cmd('Aic fix!')
  local c = vim.tbl_map(function(x)
    return x[2]
  end, calls)
  ok(#c == 5 and c[1].range == 2 and c[1].line1 == 3 and c[1].line2 == 3 and c[2].range == 0
    and c[3].range == 2 and c[3].line1 == 2 and c[3].line2 == 4 and c[3].now == true
    and c[4].range == 1 and c[4].line1 == 5 and not c[4].reopen and c[5].range == 0 and c[5].reopen == true,
    'ranges and ! reach submit/fix as the old commands passed them: ' .. vim.inspect(c))
  -- raw arguments, exactly as typed (quotes, inner double spaces, |, backslashes)
  calls = {}
  vim.cmd([[Aic chat say "hi"  there | x \ y 'z']])
  vim.cmd([[Aic continue  keep  going]])
  vim.cmd([[Aic doc-new a b]])
  ok(calls[1][2] == [[say "hi"  there | x \ y 'z']] and calls[2][2] == 'keep  going' and calls[3][2] == 'a b',
    'free text arrives as typed: ' .. vim.inspect(calls))
  -- refused like Neovim refused them, nothing called
  calls = {}
  local n0 = #notes
  vim.cmd('3Aic hold')
  vim.cmd('Aic hold!')
  vim.cmd('Aic hold now')
  vim.cmd('Aic chat')
  vim.cmd('Aic compact')
  vim.cmd('Aic sumbit')
  vim.cmd('Aic xyzzy')
  vim.cmd('2Aic')
  local got = vim.list_slice(notes, n0 + 1)
  ok(#calls == 0 and #got == 8 and got[1]:find('E481', 1, true) and got[2]:find('E477', 1, true)
    and got[3]:find('E488: Trailing characters: now', 1, true) and got[4]:find('E471', 1, true)
    and got[5]:find('E471', 1, true) and got[6]:find('no subcommand "sumbit"; closest: submit', 1, true)
    and got[7]:find('subcommands: accept, ask, ', 1, true) and got[8]:find('E481', 1, true),
    'a range, !, args or a name it does not take is an error: ' .. vim.inspect(got))
  for _, f in ipairs(fns) do
    aic[f] = saved[f]
  end
  ask_mod.reopen = reopen0
end

---------------------------------------------------------------------------
-- :Aic run: the start file's commands in a float, with the real aic (HOME: a fake one whose .bashrc has
-- `start`); tmux only on a server of this test's own
if vim.fn.executable('argc') == 1 and vim.fn.executable('tmux') == 1 then
  local cfg = require('aic.config').options
  local bin0, home0, tmux0, pane0 = cfg.bin, vim.env.HOME, vim.env.TMUX, vim.env.TMUX_PANE
  local select0, input0 = vim.ui.select, vim.ui.input
  cfg.bin = vim.fn.fnamemodify(plugin_dir, ':h') .. '/bin/aic'
  local proj = vim.fn.resolve(vim.fn.tempname())
  local home = proj .. '-home'
  write(home .. '/.bashrc', 'start() { printf "%s\\n" FN "$@" > "$HOME/fn.log"; ./start "$@"; }\n')
  write(proj .. '/start', [[#!/usr/bin/env bash
# @cmd Write the args
# @arg args~
write-args() { printf '%s\n' "$@" > args.out; }

# @cmd Sleep
nap() { sleep 30; }

# @cmd Serve it
# @arg port! the port
serve() { echo "$1" > serve.out; }

eval "$(argc --argc-eval "$0" "$@")"
]])
  vim.fn.setfperm(proj .. '/start', 'rwxr-xr-x')
  write(proj .. '/src/main.py', 'x = 1\n')
  vim.env.HOME, vim.env.TMUX, vim.env.TMUX_PANE = home, nil, nil
  local function float_buf()
    local b
    wait(8000, function()
      if vim.api.nvim_win_get_config(0).relative ~= '' then
        b = vim.api.nvim_get_current_buf()
        return true
      end
    end)
    return b
  end
  local function run_float(row)
    vim.cmd('Aic run')
    local b = float_buf()
    if b and row then
      vim.api.nvim_win_set_cursor(0, { row, 0 })
    end
    return b
  end
  local function feed(keys)
    vim.api.nvim_feedkeys(vim.keycode(keys), 'x', false)
  end
  local function exists(p)
    return vim.fn.filereadable(proj .. '/' .. p) == 1
  end
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/src/main.py'))
  local code = vim.api.nvim_get_current_buf()
  local b = run_float()
  local lines = b and vim.api.nvim_buf_get_lines(b, 0, -1, false) or {}
  ok(b and lines[1]:find('^    write%-args +%[args%]%.%.%. +Write the args') and lines[2]:find('nap', 1, true)
    and lines[3]:find('serve +<port> +Serve it') and lines[4]:find('the whole start file', 1, true)
    and lines[#lines]:find('<CR> start', 1, true) and vim.api.nvim_win_get_cursor(0)[1] == 1,
    ':Aic run lists the commands, the whole file last, the keys; cursor on the first: ' .. vim.inspect(lines))
  ok(b and vim.inspect(vim.api.nvim_win_get_config(0).title):find(proj .. '/start', 1, true) ~= nil,
    'its title is the start file')
  ok(b and #vim.tbl_filter(function(m)
    return m[4].hl_group == 'AicRunName'
  end, vim.api.nvim_buf_get_extmarks(b, -1, 0, -1, { details = true })) >= 3, 'names highlighted (AicRunName)')
  -- not in tmux: a :terminal in the current window
  feed('<CR>')
  ok(wait(8000, function()
    return exists('args.out')
  end) and vim.bo.buftype == 'terminal' and vim.api.nvim_win_get_config(0).relative == '',
    '<CR> outside tmux runs it in a terminal in this window')
  single(':Aic run <CR> in a terminal')
  ok(read(home .. '/fn.log') == 'FN\nwrite-args\n', 'through the start function: ' .. tostring(read(home .. '/fn.log')))
  vim.api.nvim_set_current_buf(code)
  -- a required argument always asks (the prompt shows the signature); the cursor remembers the last one
  local asked
  vim.ui.input = function(o, cb)
    asked = o.prompt
    cb('8080')
  end
  run_float(3)
  feed('<CR>')
  ok(wait(8000, function()
    return read(proj .. '/serve.out') == '8080\n'
  end) and asked == 'aic run serve <port>: ', 'a required argument is asked for: ' .. tostring(asked))
  vim.api.nvim_set_current_buf(code)
  run_float()
  ok(vim.api.nvim_win_get_cursor(0)[1] == 3, 'the cursor starts on the last command run')
  -- gd: the start file at that command's function, in this window
  feed('gd')
  ok(vim.api.nvim_buf_get_name(0) == proj .. '/start' and vim.api.nvim_win_get_cursor(0)[1] == 11
    and vim.api.nvim_win_get_config(0).relative == '', 'gd opens the start file at the function')
  single(':Aic run gd')
  vim.api.nvim_set_current_buf(code)
  -- several marked, outside tmux: one terminal each, only the first shown
  local terms0 = #vim.tbl_filter(function(x)
    return vim.bo[x].buftype == 'terminal'
  end, vim.api.nvim_list_bufs())
  os.remove(proj .. '/args.out')
  run_float(1)
  feed('<Tab>')
  feed('<Tab>')
  feed('<CR>')
  ok(wait(8000, function()
    return #vim.tbl_filter(function(x)
      return vim.bo[x].buftype == 'terminal'
    end, vim.api.nvim_list_bufs()) == terms0 + 2
  end) and vim.bo.buftype == 'terminal' and vim.api.nvim_get_current_buf() == math.max(unpack(vim.api.nvim_list_bufs())),
    'marked: a terminal each, the first (made last) shown')
  single(':Aic run marked')
  vim.api.nvim_set_current_buf(code)
  -- outside tmux too, one that runs is shown again, never started twice (nap: a terminal of the marked run)
  local nap_term = vim.tbl_filter(function(x)
    return vim.bo[x].buftype == 'terminal' and vim.fn.jobwait({ vim.bo[x].channel }, 0)[1] == -1
  end, vim.api.nvim_list_bufs())[1]
  local fb = run_float(2)
  ok(fb and vim.api.nvim_buf_get_lines(fb, 1, 2, false)[1]:find('● nap', 1, true) ~= nil, 'its terminal counts as running')
  local nterms = #vim.tbl_filter(function(x)
    return vim.bo[x].buftype == 'terminal'
  end, vim.api.nvim_list_bufs())
  feed('<CR>')
  ok(vim.api.nvim_get_current_buf() == nap_term and #vim.tbl_filter(function(x)
    return vim.bo[x].buftype == 'terminal'
  end, vim.api.nvim_list_bufs()) == nterms, '<CR> on it shows its terminal, no second copy')
  vim.api.nvim_set_current_buf(code)
  vim.cmd('Aic run nap')
  ok(wait(5000, function()
    return vim.api.nvim_get_current_buf() == nap_term
  end), ':Aic run NAME alone does the same')
  vim.fn.jobstop(vim.bo[nap_term].channel)
  vim.api.nvim_set_current_buf(code)
  -- an alias, or a nested name, with arguments: remembered under the entry's real name
  do
    local p2 = vim.fn.resolve(vim.fn.tempname())
    write(p2 .. '/start', [[#!/usr/bin/env bash
# @cmd Wait
# @alias wa
# @arg args~
wait-a() { sleep 30; }
# @cmd Group
db() { :; }
# @cmd Migrate
# @arg args~
db::migrate() { sleep 30; }
eval "$(argc --argc-eval "$0" "$@")"
]])
    vim.fn.setfperm(p2 .. '/start', 'rwxr-xr-x')
    write(p2 .. '/x.txt', 'x\n')
    vim.cmd.edit(vim.fn.fnameescape(p2 .. '/x.txt'))
    local x2 = vim.api.nvim_get_current_buf()
    local runm = require('aic.run')
    vim.cmd('Aic run wa x')
    ok(wait(8000, function()
      return runm.terms[p2 .. '/start\nwait-a'] ~= nil
    end) and runm.terms[p2 .. '/start\nwa'] == nil, ':Aic run ALIAS ARGS: its terminal is the command\'s')
    vim.api.nvim_set_current_buf(x2)
    vim.cmd('Aic run db migrate x')
    ok(wait(8000, function()
      return runm.terms[p2 .. '/start\ndb migrate'] ~= nil
    end) and runm.terms[p2 .. '/start\ndb'] == nil, ':Aic run db migrate ARGS: remembered as `db migrate`')
    vim.api.nvim_set_current_buf(x2)
    local t = runm.terms[p2 .. '/start\ndb migrate']
    vim.cmd('Aic run db migrate')
    ok(wait(5000, function()
      return t and vim.api.nvim_get_current_buf() == t.buf
    end), 'so `:Aic run db migrate` goes back to it')
    for _, tt in pairs(runm.terms) do
      pcall(vim.fn.jobstop, tt.job)
    end
    vim.api.nvim_set_current_buf(code)
  end

  -- inside tmux (this test's own server)
  local sock = 'aicrun-test-' .. vim.fn.getpid()
  local function tm(...)
    return vim.system(vim.list_extend({ 'tmux', '-L', sock }, { ... }), { text = true }):wait()
  end
  tm('-f', '/dev/null', 'new-session', '-d', '-s', 't', '-x', '100', '-y', '20')
  vim.env.TMUX = vim.trim(tm('display', '-p', '#{socket_path},#{pid},0').stdout)
  local function wins()
    return tm('list-windows', '-F', '#{window_name}').stdout
  end
  local n1 = #notes
  run_float(2)
  feed('<CR>')
  ok(wait(8000, function()
    return wins():find('nap', 1, true) and notes[#notes]:find('started nap', 1, true)
  end) and vim.api.nvim_win_get_config(0).relative == '' and vim.api.nvim_get_current_buf() == code,
    '<CR> in tmux: a background window named after it, a notice, still here: ' .. tostring(notes[#notes]))
  ok(#notes == n1 + 1, 'one notice')
  local l2
  ok(wait(8000, function()
    vim.api.nvim_set_current_buf(code)
    local fb = run_float()
    l2 = fb and vim.api.nvim_buf_get_lines(fb, 1, 2, false)[1] or ''
    feed('q')
    return l2:find('● nap', 1, true) ~= nil
  end), 'a running one has its dot: ' .. tostring(l2))
  tm('select-window', '-t', 't:0')
  run_float(2)
  feed('<CR>')
  ok(wait(5000, function()
    return vim.trim(tm('display', '-p', '-t', 't', '#{window_name}').stdout) == 'nap'
  end) and select(2, wins():gsub('nap', '')) == 1, '<CR> on a running one goes to its window (not twice)')
  tm('select-window', '-t', 't:0')
  vim.cmd('Aic run nap')
  ok(wait(5000, function()
    return vim.trim(tm('display', '-p', '-t', 't', '#{window_name}').stdout) == 'nap'
  end) and select(2, wins():gsub('nap', '')) == 1, ':Aic run NAME alone goes to its running window too')
  local n3 = #notes
  vim.cmd('Aic run -h')
  ok(wait(5000, function()
    return #notes > n3 and notes[#notes]:find("no command '-h'", 1, true) ~= nil
  end), ':Aic run -h is a command name (unknown), not aic\'s usage: ' .. tostring(notes[#notes]))
  -- a: arguments, split like a shell
  os.remove(proj .. '/args.out')
  vim.ui.input = function(o, cb)
    asked = o.prompt
    cb([[x "a b" 'c  d' '$(touch MARK)' \;]])
  end
  run_float(1)
  feed('a')
  ok(wait(8000, function()
    return read(proj .. '/args.out') == 'x\na b\nc  d\n$(touch MARK)\n;\n'
  end) and not exists('MARK') and asked == 'aic run write-args [args]...: ',
    'a asks for arguments, split like a shell, passed literally: ' .. tostring(read(proj .. '/args.out')))
  -- :Aic run NAME ARGS directly; its names complete
  os.remove(proj .. '/args.out')
  vim.cmd([[Aic run write-args 'e f' g]])
  ok(wait(8000, function()
    return read(proj .. '/args.out') == 'e f\ng\n'
  end), ':Aic run NAME ARGS runs it directly')
  ok(vim.deep_equal(vim.fn.getcompletion('Aic run ', 'cmdline'), { 'write-args', 'nap', 'serve', '.' })
    and vim.deep_equal(vim.fn.getcompletion('Aic run n', 'cmdline'), { 'nap' }), ':Aic run completes the names')
  tm('kill-server')
  os.remove(vim.split(vim.env.TMUX, ',')[1]) -- (the socket file can outlive the server)
  vim.env.TMUX = nil
  vim.fn.delete(vim.env.TMUX_TMPDIR, 'rf')

  -- no start file: a plain notice outside an aic project; in one, the offer of the `start` template
  local none = vim.fn.resolve(vim.fn.tempname())
  write(none .. '/x.txt', 'x\n')
  vim.cmd.edit(vim.fn.fnameescape(none .. '/x.txt'))
  local offered
  vim.ui.select = function(items, o, cb)
    offered = o.prompt
    cb(items[1])
  end
  local n2 = #notes
  vim.cmd('Aic run')
  local function noted(pat)
    for i = n2 + 1, #notes do
      if notes[i]:find(pat, 1, true) then
        return notes[i]
      end
    end
  end
  ok(wait(5000, function()
    return noted('no start file')
  end) and not offered, 'no start file, no aic project: a notice: ' .. tostring(noted('no start file') or nil))
  -- a start file anybody can write: its error, and no offer to write one
  do
    local p3 = vim.fn.resolve(vim.fn.tempname())
    vim.fn.mkdir(p3 .. '/.aic', 'p')
    write(p3 .. '/start', 'echo x\n')
    vim.fn.setfperm(p3 .. '/start', 'rw-rw-rw-')
    write(p3 .. '/x.txt', 'x\n')
    vim.cmd.edit(vim.fn.fnameescape(p3 .. '/x.txt'))
    offered = nil
    n2 = #notes
    vim.cmd('Aic run')
    ok(wait(5000, function()
      return noted('can be written by anyone')
    end) and noted('chmod o-w') and not offered, 'a start anybody can write: said so, nothing offered: '
      .. tostring(noted('start') or nil))
  end
  vim.cmd.edit(vim.fn.fnameescape(root .. '/src/app.js'))
  vim.cmd('Aic run')
  ok(wait(8000, function()
    return vim.api.nvim_buf_get_name(0):find('aic://preview', 1, true) ~= nil
  end) and offered == 'aic: No start file here. Ask the worker to write one?'
    and vim.api.nvim_buf_get_lines(0, 0, 1, false)[1]:find('^%[aic%] Please write the start file') ~= nil,
    'in an aic project: offered, and yes previews the start template')
  local log0 = read(log)
  vim.cmd.buffer(code0)
  ok(notes[#notes]:find('aic: not sent, kept: :Aic preview', 1, true) == 1 and read(log):sub(#log0 + 1):find('submit', 1, true) == nil, 'leaving it sends nothing')

  cfg.bin = bin0
  vim.env.HOME, vim.env.TMUX, vim.env.TMUX_PANE = home0, tmux0, pane0
  vim.ui.select, vim.ui.input = select0, input0
else
  io.stdout:write('skip - :Aic run (argc or tmux missing)\n')
end

---------------------------------------------------------------------------
-- :Aic touch / graph / tests / find / hover (explore.lua), gt and K: the real aic on a small
-- project with a written index; find through a fake `claude` (no model call)
do
  local cfg = require('aic.config').options
  local explore = require('aic.explore')
  local bin0, path0 = cfg.bin, vim.env.PATH
  local select0, input0 = vim.ui.select, vim.ui.input
  cfg.bin = vim.fn.fnamemodify(plugin_dir, ':h') .. '/bin/aic'
  local proj = vim.fn.resolve(vim.fn.tempname())
  local fakebin = proj .. '-bin'
  write(fakebin .. '/claude', ([[#!/bin/sh
cat >/dev/null
echo called >> '%s/claude.log'
echo '{"type":"system","subtype":"init","model":"claude-sonnet-5-5","session_id":"f"}'
sleep 1
echo '{"type":"result","subtype":"success","is_error":false,"result":"","structured_output":{"matches":[{"line":3,"why":"counts them"}]},"total_cost_usd":0,"session_id":"f","usage":{"input_tokens":1,"output_tokens":1}}'
]]):format(fakebin))
  vim.fn.setfperm(fakebin .. '/claude', 'rwxr-xr-x')
  vim.env.PATH = fakebin .. ':' .. path0
  local DOC = 'server_app\n    log_in // lock after *5* failures\n        count_failures\n            // per `user`\n'
    .. '    lock_screen\n    export_notes // to come\n        { title, body }\n'
  write(proj .. '/.aic/docs/app.aic', DOC)
  write(proj .. '/server.py', 'LIMIT = 5\n\n\n@route("/login")\ndef login(user, pw):\n    if failures(user) >= LIMIT:\n'
    .. '        return 429\n    return 200\n\n\ndef failures(user):\n    return 0\n\n\ndef health():\n    return "ok"\n')
  write(proj .. '/tests/test_server.py', 'from server import login\n\n\ndef test_login():\n    assert login("a", "b") == 200\n')
  write(proj .. '/notes.txt', 'not in the project\n')
  local function c(line, key, text, code, status, message)
    local parent = key:match('^(.*)/[^/]+$')
    return { line = line, key = key, parent_key = parent, text = text, code = code, status = status or 'ok',
      message = message or '', note = '', spans = {} }
  end
  local function s(id, start, e, test)
    return { id = id, file = id:match('^[^:]+'), symbol = id:match(':(.*)$'), start = start, ['end'] = e,
      kind = 'def', test = test or false, what = '' }
  end
  write(proj .. '/.aic/concepts/app.index.json', vim.json.encode({
    concepts = {
      c(1, 'server_app', 'server_app', {}),
      c(2, 'server_app/log_in', 'log_in // lock after *5* failures', { 'server.py:login', 'server.py:LIMIT' }),
      c(3, 'server_app/log_in/count_failures', 'count_failures', { 'server.py:failures' }, 'mismatch', 'counts **all** users'),
      c(5, 'server_app/lock_screen', 'lock_screen', { 'server.py:login' }),
      c(6, 'server_app/export_notes', 'export_notes // to come', {}, 'to-build', 'nothing exports notes'),
      c(7, 'server_app/export_notes/{ title, body }', '{ title, body }', {}, 'to-build', 'no shape'),
    },
    symbols = { s('server.py:LIMIT', 1, 1), s('server.py:login', 4, 8), s('server.py:failures', 11, 12),
      s('server.py:health', 15, 16), s('tests/test_server.py:test_login', 4, 5, true) },
  }))
  write(proj .. '/.aic/concepts/diagnostics.app.json', vim.json.encode({ items = {
    { kind = 'mismatch', severity = 'error', file = 'doc', line = 3, message = 'counts **all** users, see `failures`' },
    { kind = 'mismatch', severity = 'info', file = 'doc', line = 6, message = 'to build: nothing exports notes' },
  } }))
  local function is_float(w)
    return vim.api.nvim_win_get_config(w or 0).relative ~= ''
  end
  local function float_lines()
    if not wait(8000, function() return is_float() end) then
      return nil
    end
    return vim.api.nvim_buf_get_lines(0, 0, -1, false)
  end
  local function close_float()
    if is_float() then
      vim.cmd('close')
    end
  end
  local function feed(keys)
    vim.api.nvim_feedkeys(vim.keycode(keys), 'x', false)
  end
  local function last_note()
    return notes[#notes] or ''
  end
  local function other_wins()
    return vim.tbl_filter(function(w) return w ~= vim.api.nvim_get_current_win() and is_float(w) end,
      vim.api.nvim_list_wins())
  end

  -- ANSI -> highlights: SGR colours become extmarks, every other escape and control character goes
  local l, m = explore.ansi('\27[2mapp/\27[0m\27[1mlog_in\27[0m \27[36m(line 2)\27[0m\27]0;title\7 x\1\27[K\194\133y\tz')
  ok(l[1] == 'app/log_in (line 2) xy    z', 'ansi: the text without escapes or control characters: ' .. vim.inspect(l))
  ok(vim.deep_equal(m, { { 0, 0, 4, 'AicExploreDim' }, { 0, 4, 10, 'AicExploreName' }, { 0, 11, 19, 'AicExploreRef' } }),
    'ansi: each coloured run its group, columns in bytes of the clean text: ' .. vim.inspect(m))
  ok(vim.fn.hlexists('AicExploreHead') == 1 and vim.api.nvim_get_hl(0, { name = 'AicExploreBad' }).link == 'DiagnosticError',
    'explore highlight groups are linked to standard ones')

  -- a template's piece: its id goes on after a space when the index has it (`block content`), else not
  do
    local ipath = proj .. '/.aic/concepts/app.index.json'
    local saved = table.concat(vim.fn.readfile(ipath, 'b'), '\n')
    write(proj .. '/templates/base.html', '<html>\n<body>\n{% block content %}\n<p>x</p>\n{% endblock %}\n</body>\n</html>\n')
    local idx = vim.json.decode(saved)
    table.insert(idx.symbols, { id = 'templates/base.html:block content', file = 'templates/base.html',
      symbol = 'block content', start = 3, ['end'] = 5, kind = 'block', test = false, what = '' })
    write(ipath, vim.json.encode(idx))
    local ts = explore.tokens({ root = proj }, '  calls: templates/base.html:block content, templates/base.html:nav x')
    ok(#ts == 2 and ts[1].id == 'templates/base.html:block content' and ts[1].symbol == 'block content'
      and ts[1].s == 9 and ts[1].e == 42 and ts[2].id == 'templates/base.html:nav' and ts[2].e == 67,
      'a template piece with a space in its id is one token: ' .. vim.inspect(ts))
    write(ipath, saved)
    os.remove(proj .. '/templates/base.html')
  end

  -- touch from a doc line: the key from the buffer (an unsaved line above it does not matter)
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/.aic/docs/app.aic'))
  local docbuf = vim.api.nvim_get_current_buf()
  vim.api.nvim_buf_set_lines(docbuf, 1, 1, false, { '    brand_new // a _new_ idea' })
  vim.api.nvim_win_set_cursor(0, { 4, 8 }) -- count_failures (line 3 when saved)
  vim.cmd('Aic touch')
  local fl = float_lines() or {}
  ok((fl[1] or ''):find('server_app/log_in/count_failures', 1, true) and table.concat(fl, '\n'):find('server.py:11-12  failures', 1, true),
    'touch from a doc line, unsaved line above it: ' .. vim.inspect(fl[1]))
  local fb = vim.api.nvim_get_current_buf()
  ok(#vim.api.nvim_buf_get_extmarks(fb, -1, 0, -1, { details = true }) > 5, 'its ANSI colours are highlights')
  ok(fl[#fl]:find('<CR> go', 1, true) ~= nil, 'the keys in the footer: ' .. fl[#fl])
  -- t / r / gt replace the content; <BS> goes back to it with its cursor; Q fills the quickfix list
  vim.api.nvim_win_set_cursor(0, { 3, 4 }) -- "  server.py:11-12  failures"
  feed('r')
  ok(wait(5000, function() return (vim.api.nvim_buf_get_lines(fb, 0, 1, false)[1] or ''):find('^server.py:failures') end),
    'r: the graph of the unit under the cursor, in the same float')
  feed('<BS>')
  ok(vim.api.nvim_buf_get_lines(fb, 0, 1, false)[1]:find('count_failures', 1, true)
    and vim.deep_equal(vim.api.nvim_win_get_cursor(0), { 3, 4 }), '<BS>: the previous content, cursor where it was')
  local qf0 = vim.fn.getqflist({ winid = 0 }).winid
  feed('Q')
  ok(#vim.fn.getqflist() >= 2 and vim.fn.getqflist({ winid = 0 }).winid == qf0, 'Q: the locations in the quickfix list, never opened')
  feed('gt')
  ok(wait(5000, function() return (vim.api.nvim_buf_get_lines(fb, 0, 1, false)[1] or ''):find('^tests reaching server.py:failures') end),
    'gt in the float: the tests of what is under the cursor')
  ok((vim.api.nvim_buf_get_lines(fb, 1, 2, false)[1] or ''):find('test_login  (2 hops)', 1, true), 'nearest first, with hops')
  feed('<BS>')
  vim.api.nvim_win_set_cursor(0, { 3, 4 })
  feed('<CR>')
  ok(not is_float() and vim.api.nvim_buf_get_name(0) == proj .. '/server.py' and vim.api.nvim_win_get_cursor(0)[1] == 11,
    '<CR>: the float closes, the code opens at its line in this window')
  single('explore <CR>')
  feed('<C-o>')
  ok(vim.api.nvim_get_current_buf() == docbuf, '<C-o> comes back to the doc')

  -- a new (unsaved) line: not indexed yet, no float; a `{ fields }` line is its concept's
  vim.api.nvim_win_set_cursor(0, { 2, 6 })
  local n0 = #notes
  vim.cmd('Aic touch')
  ok(last_note():find('server_app/brand_new is not in the index yet: :w indexes it', 1, true) and not is_float()
    and #notes == n0 + 1, 'touch on a new line: one line says so: ' .. last_note())
  vim.api.nvim_buf_set_lines(docbuf, 1, 2, false, {})
  vim.api.nvim_win_set_cursor(0, { 7, 9 })
  vim.cmd('Aic graph')
  float_lines()
  ok(vim.api.nvim_win_get_config(0).title[1][1]:find('server_app/export_notes', 1, true), 'graph on a { fields } line: its concept')
  close_float()
  vim.api.nvim_buf_set_lines(docbuf, 3, 3, false, { '' })
  vim.api.nvim_win_set_cursor(0, { 4, 0 })
  vim.cmd('Aic graph')
  fl = float_lines() or {}
  ok(table.concat(fl, '\n'):find('units, %d+ call edges'), 'graph on a blank line: the whole graph')
  close_float()
  vim.api.nvim_buf_set_lines(docbuf, 3, 4, false, {})
  ok(not vim.bo[docbuf].modified or vim.api.nvim_buf_get_lines(docbuf, 0, -1, false)[4] == '            // per `user`', 'doc back as it was')

  -- from code: one concept, several (a chooser), none
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/server.py'))
  vim.api.nvim_win_set_cursor(0, { 12, 4 })
  vim.cmd('Aic touch')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('count_failures', 1, true), 'touch from code: the one concept covering the line')
  close_float()
  local offered
  vim.ui.select = function(items, o, pick)
    offered = vim.tbl_map(o.format_item, items)
    pick(items[2])
  end
  vim.api.nvim_win_set_cursor(0, { 6, 4 })
  vim.cmd('Aic touch')
  fl = float_lines() or {}
  ok(vim.deep_equal(offered, { 'L2 server_app/log_in', 'L5 server_app/lock_screen' }) and (fl[1] or ''):find('lock_screen', 1, true),
    'several concepts: a chooser, then the one picked: ' .. vim.inspect(offered))
  close_float()
  vim.ui.select = select0
  vim.api.nvim_win_set_cursor(0, { 16, 4 })
  n0 = #notes
  vim.cmd('Aic touch')
  ok(wait(5000, function() return #notes > n0 end) and last_note():find('no concept covers server.py:16 (server.py:', 1, true)
    and not is_float(), 'no concept: one line naming the unit: ' .. last_note())
  -- graph / gt at a code line
  vim.api.nvim_win_set_cursor(0, { 12, 4 })
  vim.cmd('Aic graph')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('^server.py:failures') and vim.api.nvim_win_get_config(0).title[1][1]:find('server.py:failures', 1, true),
    'graph at a code line: its unit')
  close_float()
  ok(vim.fn.maparg('gt', 'n') ~= '' and vim.fn.maparg('K', 'n') == '', 'gt mapped in a project file, K is not (the LSP keeps it)')
  feed('gt')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('tests reaching server.py:failures', 1, true), 'gt in code: the tests reaching the unit')
  close_float()
  vim.api.nvim_win_set_cursor(0, { 2, 0 })
  vim.cmd('Aic graph')
  fl = float_lines() or {}
  ok(table.concat(fl, '\n'):find('call edges', 1, true) and notes[#notes]:find('no unit of code at server.py:2', 1, true),
    'graph between definitions: says so, then the whole graph')
  close_float()
  -- a count: Neovim's own gt
  vim.cmd('tabnew')
  vim.cmd('tabprevious')
  feed('2gt')
  ok(vim.fn.tabpagenr() == 2 and not is_float(), '2gt: the next tab page, as without aic')
  vim.cmd('tabclose')
  -- a test: what it reaches
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/tests/test_server.py'))
  vim.api.nvim_win_set_cursor(0, { 5, 4 })
  feed('gt')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('test_login reaches:', 1, true) and (fl[2] or ''):find('login  (1 hop)', 1, true), 'gt on a test: what it reaches')
  close_float()
  -- arguments and completion (from the index and graph files, no subprocess)
  vim.cmd('Aic graph count_failures')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('count_failures (line 3)', 1, true), ':Aic graph NAME: the concept')
  close_float()
  vim.cmd('Aic tests server.py:login')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('tests reaching server.py:login', 1, true), ':Aic tests UNIT')
  close_float()
  ok(vim.deep_equal(explore.complete_concepts('count'), { 'count_failures' }), 'touch completes concept names')
  ok(vim.tbl_contains(explore.complete_code('server.py:'), 'server.py:failures'), 'graph completes unit ids')
  ok(vim.deep_equal(vim.fn.getcompletion('Aic touch lock', 'cmdline'), { 'lock_screen' }), ':Aic touch <Tab>')

  -- not an aic project: one line, no float, and no gt there
  local outside = vim.fn.resolve(vim.fn.tempname())
  write(outside .. '/x.py', 'x = 1\n')
  vim.cmd.edit(vim.fn.fnameescape(outside .. '/x.py'))
  ok(vim.fn.maparg('gt', 'n') == '', 'gt is not mapped outside an aic project')
  n0 = #notes
  vim.cmd('Aic touch')
  ok(last_note():find('no .aic/ here', 1, true) and not is_float(), 'no project: one line: ' .. last_note())
  -- the user's own gt / K, and keymaps = false
  write(proj .. '/other.py', 'y = 2\n')
  vim.keymap.set('n', 'gt', '<Cmd>let g:my_gt = 1<CR>')
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/other.py'))
  ok(vim.fn.maparg('gt', 'n') == '<Cmd>let g:my_gt = 1<CR>', "the user's own gt is kept")
  vim.keymap.del('n', 'gt')
  cfg.keymaps = false
  write(proj .. '/third.py', 'z = 3\n')
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/third.py'))
  ok(vim.fn.maparg('gt', 'n') == '', 'keymaps = false: no gt')
  vim.cmd('bwipeout! ' .. vim.fn.fnameescape(proj .. '/.aic/docs/app.aic'))
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/.aic/docs/app.aic'))
  ok(vim.fn.maparg('K', 'n') == '' and vim.fn.maparg('gt', 'n') == '', 'keymaps = false: no K in a concept doc either')
  cfg.keymaps = true
  vim.cmd('bwipeout!')
  vim.keymap.set('x', 'K', '<Cmd>let g:my_vk = 1<CR>')
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/.aic/docs/app.aic'))
  docbuf = vim.api.nvim_get_current_buf()
  ok(vim.fn.maparg('K', 'n') ~= '' and vim.fn.maparg('K', 'x') == '<Cmd>let g:my_vk = 1<CR>', "K in a concept doc; the user's visual K kept")

  -- hover: beside the cursor (the cursor stays), a second K enters, a move closes it
  vim.api.nvim_win_set_cursor(0, { 3, 8 })
  feed('K')
  ok(#other_wins() == 1, 'K: a hover opens at once (from the index)')
  local hw = other_wins()[1]
  local function tick() -- (what closes a hover is set up on the next tick)
    wait(20, function() return false end)
  end
  local function hover_now()
    return hw and vim.api.nvim_win_is_valid(hw) and vim.api.nvim_buf_get_lines(vim.api.nvim_win_get_buf(hw), 0, -1, false) or {}
  end
  local first = hover_now()
  ok(first[1] == 'server_app/log_in/count_failures  mismatch' and vim.tbl_contains(first, '  server.py:11-12  failures')
    and not vim.tbl_contains(first, 'server.py:failures'), 'with status and code, no graph yet: ' .. vim.inspect(first))
  ok(wait(5000, function() return vim.tbl_contains(hover_now(), 'server.py:failures') end) and vim.deep_equal(other_wins(), { hw }),
    'the CLI\'s answer adds the graph in the same window')
  local hov = hover_now()
  local ht = table.concat(hov, '\n')
  ok(vim.api.nvim_get_current_buf() == docbuf, 'the cursor stays in the doc')
  ok(hov[1] == 'server_app/log_in/count_failures  mismatch' and hov[2] == 'pending build' and hov[3] == 'per `user`'
    and ht:find('counts **all** users, see `failures`', 1, true), 'hover: the concept, status, comment and message: ' .. vim.inspect(vim.list_slice(hov, 1, 3)))
  ok(ht:find('\ncode:\n  server.py:11-12  failures', 1, true) and not ht:find('count_failures (line 3)', 1, true)
    and ht:find('\nserver.py:failures\n', 1, true), 'then touch and graph, without their header lines')
  ok(ht:find('───', 1, true) ~= nil, 'sections ruled')
  local hc = hw and vim.api.nvim_win_get_config(hw) or {}
  ok(hc.footer and hc.footer[2][1] == 'λ aic' and hc.footer_pos == 'right' and vim.wo[hw].conceallevel == 3 and vim.wo[hw].wrap,
    'its footer, conceal and wrap')
  local concealed = vim.tbl_filter(function(x) return x[4].conceal == '' end,
    vim.api.nvim_buf_get_extmarks(vim.api.nvim_win_get_buf(hw), -1, 0, -1, { details = true }))
  ok(#concealed >= 4, 'markdown markers concealed (`code`, **bold**): ' .. #concealed)
  feed('K')
  ok(vim.api.nvim_get_current_win() == hw, 'a second K enters it')
  vim.cmd('wincmd p')
  wait(200, function() return false end)
  vim.api.nvim_exec_autocmds('CursorMoved', {})
  ok(wait(1000, function() return #other_wins() == 0 end), 'moving the cursor in the doc closes it')
  -- a stale result is dropped
  vim.api.nvim_win_set_cursor(0, { 2, 8 })
  feed('K')
  tick()
  vim.api.nvim_win_set_cursor(0, { 5, 4 })
  vim.api.nvim_exec_autocmds('CursorMoved', {})
  ok(wait(1000, function() return #other_wins() == 0 end), 'the cursor moved meanwhile: its hover closes')
  wait(3000, function() return #other_wins() > 0 end)
  ok(#other_wins() == 0, 'and the CLI\'s answer does not open it again')
  -- no code yet: comment, status, nothing else
  vim.api.nvim_win_set_cursor(0, { 6, 4 })
  feed('K')
  ok(wait(5000, function() return #other_wins() == 1 end), 'K on a concept with no code')
  hov = vim.api.nvim_buf_get_lines(vim.api.nvim_win_get_buf(other_wins()[1]), 0, -1, false)
  ok(vim.deep_equal(hov, { 'server_app/export_notes  to build', 'pending build', 'to come' }),
    'no code yet: status, pending build (the CLI\'s words) and comment only: ' .. vim.inspect(hov))
  tick()
  vim.api.nvim_exec_autocmds('BufEnter', {})
  wait(500, function() return #other_wins() == 0 end)
  -- a new, unsaved line: its comment, and "not indexed yet"
  vim.api.nvim_buf_set_lines(docbuf, 4, 4, false, { '    fresh // **bold** idea' })
  vim.api.nvim_win_set_cursor(0, { 5, 5 })
  feed('K')
  ok(wait(2000, function() return #other_wins() == 1 end), 'K on a new line')
  hov = vim.api.nvim_buf_get_lines(vim.api.nvim_win_get_buf(other_wins()[1]), 0, -1, false)
  ok(vim.deep_equal(hov, { 'server_app/fresh', '**bold** idea', 'not indexed yet, :w' }), 'new line: its comment, not indexed yet: ' .. vim.inspect(hov))
  feed('K')
  feed('q')
  ok(#other_wins() == 0 and vim.api.nvim_get_current_buf() == docbuf, 'q closes it')
  vim.api.nvim_buf_set_lines(docbuf, 4, 5, false, {})
  -- K in the explore float, on a concept
  vim.api.nvim_win_set_cursor(0, { 2, 4 })
  vim.cmd('Aic touch')
  fl = float_lines() or {}
  local frow
  for i, x in ipairs(fl) do
    if x:find('L5 server_app/lock_screen', 1, true) then frow = i end
  end
  vim.api.nvim_win_set_cursor(0, { frow or 1, 4 })
  feed('K')
  ok(wait(5000, function() return #other_wins() == 1 end), 'K in the float on a concept: its hover')
  local kw = other_wins()[1]
  feed('K')
  ok(vim.api.nvim_get_current_win() == kw and #vim.tbl_filter(is_float, vim.api.nvim_list_wins()) == 2,
    'a second K in the float enters that hover (no new one)')
  for _, w in ipairs(vim.api.nvim_list_wins()) do
    if is_float(w) then vim.api.nvim_win_close(w, true) end
  end
  wait(500, function() return #other_wins() == 0 end)
  for _, w in ipairs(other_wins()) do vim.api.nvim_win_close(w, true) end

  -- find: async, live progress, a second one refused, ! shows it again, an empty question asks nothing
  local asked = 0
  vim.ui.input = function(_, answer)
    asked = asked + 1
    answer('  ')
  end
  vim.cmd('Aic find')
  ok(asked == 1 and read(fakebin .. '/claude.log') == nil, 'find with no question asks for one; an empty one asks the model nothing')
  vim.ui.input = input0
  local t0 = vim.uv.hrtime()
  vim.cmd('Aic find where are failures counted')
  ok((vim.uv.hrtime() - t0) / 1e6 < 500 and not is_float(), 'find returns at once (async)')
  vim.cmd('Aic find something else')
  ok(last_note():find('a find is running', 1, true), 'a second find while one runs: refused, says so: ' .. last_note())
  ok(wait(5000, function() return require('aic').status():find('finding app', 1, true) ~= nil end),
    'the statusline shows the running find: ' .. require('aic').status())
  fl = float_lines() or {}
  ok((fl[1] or ''):find('1. L3 server_app/log_in/count_failures — counts them', 1, true), 'its result in the float: ' .. vim.inspect(fl[1]))
  ok(#vim.split(read(fakebin .. '/claude.log') or '', '\n', { trimempty = true }) == 1, 'one model call (the fake claude)')
  close_float()
  vim.cmd('Aic find!')
  ok(is_float() and vim.api.nvim_buf_get_lines(0, 0, 1, false)[1]:find('counts them', 1, true), 'find! shows it again, no call')
  close_float()
  ok(#vim.split(read(fakebin .. '/claude.log') or '', '\n', { trimempty = true }) == 1, 'still one model call')
  single('explore')

  -- review fixes ----------------------------------------------------------
  vim.cmd('silent! %bwipeout!')
  for _, w in ipairs(vim.api.nvim_list_wins()) do
    if is_float(w) then vim.api.nvim_win_close(w, true) end
  end
  -- a `//` line belongs to the concept it is under by indentation, not to the line above it
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/.aic/docs/app.aic'))
  docbuf = vim.api.nvim_get_current_buf()
  vim.api.nvim_buf_set_lines(docbuf, 4, 4, false, { '      // about log_in' }) -- (under count_failures' note)
  vim.api.nvim_win_set_cursor(0, { 5, 8 })
  vim.cmd('Aic touch')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('^server_app/log_in '), 'a // line less indented than the line above: its own concept: ' .. tostring(fl[1]))
  close_float()
  vim.cmd('silent edit!')
  -- K: a message with newlines and control characters; a link keeps its target, dimmed
  local diag = vim.json.decode(read(proj .. '/.aic/concepts/diagnostics.app.json'))
  table.insert(diag.items, { file = 'doc', line = 5, message = 'first\nsecond `x`\r\nthird\27]52;c;SGk=\7' })
  write(proj .. '/.aic/concepts/diagnostics.app.json', vim.json.encode(diag))
  local nbufs = #vim.api.nvim_list_bufs()
  vim.api.nvim_win_set_cursor(0, { 5, 4 })
  feed('K')
  ok(wait(5000, function() return #other_wins() == 1 end), 'K: a message with newlines does not stop the hover')
  hov = #other_wins() == 1 and vim.api.nvim_buf_get_lines(vim.api.nvim_win_get_buf(other_wins()[1]), 0, 4, false) or {}
  ok(vim.deep_equal(hov, { 'server_app/lock_screen  ok', 'first', 'second `x`', 'third]52;c;SGk=' }),
    'each line of it a line, control characters gone: ' .. vim.inspect(hov))
  tick()
  vim.api.nvim_exec_autocmds('BufEnter', {})
  wait(500, function() return #other_wins() == 0 end)
  ok(#vim.api.nvim_list_bufs() == nbufs, 'no buffer left behind')
  vim.api.nvim_buf_set_lines(docbuf, 5, 5, false, { '    linked // see [the docs](https://example.com/x)' })
  vim.api.nvim_win_set_cursor(0, { 6, 5 })
  feed('K')
  ok(wait(2000, function() return #other_wins() == 1 end), 'K on a line with a link')
  local hb = vim.api.nvim_win_get_buf(other_wins()[1])
  local link = vim.api.nvim_buf_get_lines(hb, 1, 2, false)[1]
  local url, gap
  for _, x in ipairs(vim.api.nvim_buf_get_extmarks(hb, -1, { 1, 0 }, { 1, -1 }, { details = true })) do
    local txt = link:sub(x[3] + 1, x[4].end_col)
    if x[4].hl_group == 'AicHoverUrl' then url = txt end
    if x[4].conceal == ' ' then gap = txt end
  end
  ok(url == 'https://example.com/x' and gap == '](', 'a link shows its target, dimmed: ' .. tostring(url))
  tick()
  vim.api.nvim_exec_autocmds('BufEnter', {})
  wait(500, function() return #other_wins() == 0 end)
  vim.cmd('silent edit!')
  -- async results: a newer request wins, a closed float is not reopened, typing is not interrupted
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/server.py'))
  local code = vim.api.nvim_get_current_buf()
  vim.api.nvim_win_set_cursor(0, { 12, 4 })
  vim.cmd('Aic touch')
  vim.cmd('Aic graph')
  wait(3000, function() return false end)
  ok(#other_wins() + (is_float() and 1 or 0) == 1 and vim.api.nvim_win_get_config(0).title[1][1]:find('aic graph', 1, true),
    'touch then graph: one float, the graph')
  feed('r')
  feed('q')
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/tests/test_server.py'))
  wait(3000, function() return false end)
  ok(not is_float() and #other_wins() == 0, 'r then q: the result never pops up over another file')
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/server.py'))
  vim.cmd('Aic touch')
  local away = vim.api.nvim_get_current_buf()
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/tests/test_server.py'))
  wait(3000, function() return false end)
  ok(not is_float() and vim.api.nvim_get_current_buf() ~= away, 'went to another buffer meanwhile: dropped')
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/server.py'))
  local mode0 = vim.api.nvim_get_mode
  vim.api.nvim_get_mode = function() return { mode = 'i', blocking = false } end
  n0 = #notes
  vim.cmd('Aic touch')
  wait(5000, function() return #notes > n0 end)
  vim.api.nvim_get_mode = mode0
  ok(not is_float() and last_note():find('touch is ready, but you are typing', 1, true), 'typing: announced, not shown: ' .. last_note())
  vim.cmd('Aic graph')
  float_lines()
  local fwin = vim.api.nvim_get_current_win()
  vim.cmd('wincmd p') -- (the float stays open)
  vim.cmd('Aic touch')
  ok(wait(5000, function()
    return (vim.api.nvim_buf_get_lines(vim.api.nvim_win_get_buf(fwin), 0, 1, false)[1] or ''):find('count_failures', 1, true)
  end) and vim.api.nvim_get_current_win() == fwin and #other_wins() == 0, 'a new result reuses the open float')
  vim.cmd('Aic graph lock_screen') -- (typed in the float: its project, in its place)
  ok(wait(5000, function() return (vim.api.nvim_buf_get_lines(0, 0, 1, false)[1] or ''):find('lock_screen', 1, true) end)
    and vim.api.nvim_get_current_win() == fwin, ':Aic graph NAME in the float: in it')
  feed('<BS>')
  feed('<BS>')
  ok((vim.api.nvim_buf_get_lines(0, 0, 1, false)[1] or ''):find('^server.py:failures'), '<BS> to what it showed')
  close_float()
  -- unsaved lines above: the line as the file on disk has it
  vim.api.nvim_buf_set_lines(code, 0, 0, false, vim.split(('# new\n'):rep(30), '\n', { trimempty = true }))
  vim.api.nvim_win_set_cursor(0, { 42, 4 }) -- failures' body (line 12 on disk)
  n0 = #notes
  feed('gt')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('tests reaching server.py:failures', 1, true) and #notes == n0,
    'unsaved lines above: the unit as on disk: ' .. tostring(fl[1]))
  close_float()
  vim.api.nvim_win_set_cursor(0, { 10, 0 }) -- a line only the buffer has
  vim.cmd('Aic graph')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('^server.py:LIMIT') and table.concat(notes, '\n'):find('unsaved changes: showing what is on disk', 1, true),
    'on a line only the buffer has: the nearest disk line above, and it says so: ' .. tostring(fl[1]))
  close_float()
  vim.cmd('silent edit!')
  -- the file changed on disk (the worker's edit), not reloaded: the line as on disk too
  local server0 = read(proj .. '/server.py')
  write(proj .. '/server.py', ('# worker\n'):rep(30) .. server0:gsub('^LIMIT = 5', 'LIMIT = 6'))
  vim.api.nvim_win_set_cursor(0, { 12, 4 }) -- failures' body here; line 42 on disk
  n0 = #notes
  feed('gt')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('tests reaching server.py:failures', 1, true) and #notes == n0,
    'file changed on disk, buffer as read: the unit as on disk: ' .. tostring(fl[1]))
  close_float()
  vim.api.nvim_win_set_cursor(0, { 1, 0 }) -- a line the disk has changed
  vim.cmd('Aic graph')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('^server.py:LIMIT') and last_note():find('the file changed on disk: showing what is on disk', 1, true),
    'on a line the disk changed: says the file changed on disk: ' .. last_note())
  close_float()
  ok(vim.api.nvim_buf_get_lines(code, 0, 1, false)[1] == 'LIMIT = 5' and not vim.bo[code].modified, 'the buffer is not reloaded')
  write(proj .. '/server.py', server0)
  vim.cmd('silent edit!')
  -- a name starting with -
  write(proj .. '/-r.py', 'def f():\n    return 1\n')
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/-r.py'))
  vim.api.nvim_win_set_cursor(0, { 2, 4 })
  feed('gt')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('no test reaches -r.py:f', 1, true), 'gt in a file named -r.py: ' .. tostring(fl[1]))
  close_float()
  vim.cmd('Aic graph -r.py:f')
  fl = float_lines() or {}
  ok((fl[1] or ''):find('^%-r.py:f'), ':Aic graph -r.py:f: ' .. tostring(fl[1]))
  close_float()
  -- aic's floats are forgotten when they close
  local open = 0
  for w in pairs(require('aic.util').floats) do
    open = open + 1
    ok(vim.api.nvim_win_is_valid(w), 'util.floats holds only open windows')
  end
  ok(open == 0, 'util.floats is empty once its floats closed: ' .. open)

  vim.keymap.del('x', 'K')
  vim.cmd('silent! %bwipeout!')
  cfg.bin, vim.env.PATH = bin0, path0
  vim.ui.select, vim.ui.input = select0, input0
end

-- :Aic expand (the real aic, a fake `claude`): the proposal in the fix float, accept/reject, quick,
-- the cache, a conflict, refusals; a doc rewritten on disk reloads (or warns); the turn-end notice
do
  local cfg = require('aic.config').options
  local bin0, path0 = cfg.bin, vim.env.PATH
  local root0 = require('aic.state').root
  cfg.bin = vim.fn.fnamemodify(plugin_dir, ':h') .. '/bin/aic'
  local proj = vim.fn.resolve(vim.fn.tempname())
  local fakebin = proj .. '-bin'
  local result = '{"type":"result","subtype":"success","is_error":false,"result":"","total_cost_usd":0,'
    .. '"session_id":"f","usage":{"input_tokens":1,"output_tokens":1},"structured_output":%s}'
  local children = '{"why":"its code","children":[{"text":"read_attempts // last 10 min","more":false},'
    .. '{"text":"reset_on_success","more":true}]}'
  local index = '{"summary":"s","concepts":[{"line":1,"code":[],"status":"ok"},'
    .. '{"line":2,"code":["server.py:login","server.py:LIMIT"],"status":"ok"},'
    .. '{"line":3,"code":["server.py:failures"],"status":"ok"},{"line":5,"code":["server.py:login"],"status":"ok"},'
    .. '{"line":6,"code":[],"status":"to-build","message":"nothing exports notes"},'
    .. '{"line":7,"code":[],"status":"to-build","message":"no shape"}],"symbols":['
    .. '{"id":"server.py:LIMIT","what":"limit","concepts":[2]},{"id":"server.py:login","what":"logs in","concepts":[2,5]},'
    .. '{"id":"server.py:failures","what":"counts","concepts":[3]},{"id":"server.py:health","what":"ok","concepts":[]}]}'
  write(fakebin .. '/claude', ([[#!/bin/sh
p=$(cat)
echo called >> '%s/claude.log'
echo '{"type":"system","subtype":"init","model":"claude-sonnet-5-5","session_id":"f"}'
case "$p" in
*"EXPAND THIS CONCEPT"*) sleep 1; echo '%s' ;;
*) echo '%s' ;;
esac
]]):format(fakebin, result:format(children), result:format(index)))
  vim.fn.setfperm(fakebin .. '/claude', 'rwxr-xr-x')
  vim.env.PATH = fakebin .. ':' .. path0
  local DOC = 'server_app\n    log_in // lock after 5 failures\n        count_failures\n            // per user\n'
    .. '    lock_screen\n    export_notes // to come\n        { title, body }\n'
  local docfile = proj .. '/.aic/docs/app.aic'
  write(docfile, DOC)
  write(proj .. '/server.py', 'LIMIT = 5\n\n\n@route("/login")\ndef login(user, pw):\n    if failures(user) >= LIMIT:\n'
    .. '        return 429\n    return 200\n\n\ndef failures(user):\n    return 0\n\n\ndef health():\n    return "ok"\n')
  local r0 = vim.system({ cfg.bin, 'compile', '-q', '--doc', 'app' }, { cwd = proj, text = true, env = { AIC_PROGRESS = '1' } }):wait()
  ok(r0.code == 0, 'the copy compiles with the fake model: ' .. (r0.stderr or ''))
  local function calls()
    return #vim.split(read(fakebin .. '/claude.log') or '', '\n', { trimempty = true })
  end
  local function is_float(w)
    return vim.api.nvim_win_get_config(w or 0).relative ~= ''
  end
  local function last_note()
    return notes[#notes] or ''
  end
  local function feed(keys)
    vim.api.nvim_feedkeys(vim.keycode(keys), 'x', false)
  end
  local function screen(title)
    io.stdout:write('---- screen: ' .. title .. '\n')
    for _, w in ipairs(vim.api.nvim_tabpage_list_wins(0)) do
      local b = vim.api.nvim_win_get_buf(w)
      local c = vim.api.nvim_win_get_config(w)
      io.stdout:write(('  [%s%s]\n'):format(is_float(w) and 'float ' or 'window ',
        c.title and c.title[1] and c.title[1][1] or vim.fn.fnamemodify(vim.api.nvim_buf_get_name(b), ':t')))
      for i, l in ipairs(vim.api.nvim_buf_get_lines(b, 0, -1, false)) do
        io.stdout:write(('  %3d| %s\n'):format(i, l))
      end
    end
  end

  ok(vim.fn.maparg('<leader>zx', 'n') ~= '' and vim.fn.maparg('<leader>zX', 'n') ~= '',
    '<prefix>x and <prefix>X are mapped')
  ok(vim.fn.maparg('<Plug>(aic-expand)', 'n') ~= '' and vim.fn.maparg('<Plug>(aic-expand-quick)', 'n') ~= '',
    '<Plug>(aic-expand) and <Plug>(aic-expand-quick)')
  require('aic.state').activate(proj)
  wait(5000, function() return require('aic.state').root == proj end)
  vim.cmd.edit(vim.fn.fnameescape(docfile))
  local docbuf = vim.api.nvim_get_current_buf()
  local function on_concept()
    vim.api.nvim_set_current_buf(docbuf)
    vim.api.nvim_win_set_cursor(0, { 3, 8 })
  end
  ok(vim.deep_equal(vim.fn.getcompletion('Aic expand count', 'cmdline'), { 'count_failures' })
    and vim.tbl_contains(vim.fn.getcompletion('Aic expand --', 'cmdline'), '--fresh'), ':Aic expand <Tab>: concepts, --fresh')

  -- the float: async, live progress, then the proposal; q changes nothing
  vim.api.nvim_win_set_cursor(0, { 3, 8 })
  local t0 = vim.uv.hrtime()
  vim.cmd('Aic expand')
  ok((vim.uv.hrtime() - t0) / 1e6 < 800 and not is_float(), 'expand returns at once (async)')
  ok(wait(5000, function() return require('aic').status():find('expanding app', 1, true) ~= nil end),
    'the statusline shows it running: ' .. require('aic').status())
  vim.cmd('Aic expand')
  wait(3000, function() return last_note():find('already running', 1, true) ~= nil end)
  ok(last_note():find('an expand of server_app/log_in/count_failures is already running', 1, true),
    'a second expand of the same concept: refused: ' .. last_note())
  ok(wait(8000, function() return is_float() end), 'the proposal opens in a float')
  local fl = vim.api.nvim_buf_get_lines(0, 0, -1, false)
  ok(vim.api.nvim_win_get_config(0).title[1][1] == ' aic expand: server_app/log_in/count_failures '
    and fl[1]:find('(•) 1. Expand count_failures', 1, true) and fl[#fl]:find('<CR> insert them', 1, true),
    'the fix float, the proposal picked: ' .. vim.inspect(fl))
  feed('<Tab>')
  screen(':Aic expand on count_failures (float, <Tab> shows the lines)')
  ok(table.concat(vim.api.nvim_buf_get_lines(0, 0, -1, false), '\n'):find('+             read_attempts // last 10 min', 1, true),
    '<Tab>: the lines it inserts, at the doc\'s indent unit')
  feed('q')
  ok(not is_float() and not vim.bo[docbuf].modified and calls() == 2, 'q: closed, the doc unchanged (one model call)')

  -- again: from the cache, no call; <CR> inserts, one undo step
  on_concept()
  vim.cmd('Aic expand')
  ok(wait(5000, function() return is_float() end), 'again: the float')
  fl = vim.api.nvim_buf_get_lines(0, 0, -1, false)
  ok(calls() == 2 and table.concat(fl, '\n'):find('The proposal from %d%d:%d%d, no model call'), 'from the cache: no call, and it says so')
  feed('<CR>')
  local want = { '            // per user', '            read_attempts // last 10 min', '            reset_on_success >' }
  ok(not is_float() and vim.deep_equal(vim.api.nvim_buf_get_lines(docbuf, 3, 6, false), want) and vim.bo[docbuf].modified,
    '<CR>: inserted under the concept, after its note line, buffer modified: ' .. vim.inspect(vim.api.nvim_buf_get_lines(docbuf, 3, 6, false)))
  ok(last_note():find('2 lines inserted in app, from the last proposal (unsaved: :w compiles; u undoes them)', 1, true), last_note())
  ok(vim.api.nvim_buf_get_lines(docbuf, 2, 3, false)[1] == '        count_failures', "the parent's line unchanged (a `>` stays: the human's)")
  screen('after <CR>')
  vim.cmd('silent undo')
  ok(vim.api.nvim_buf_get_lines(docbuf, 0, -1, false)[5] == '    lock_screen' and not vim.bo[docbuf].modified, 'u: one undo step')

  -- quick: no float, inserted at once
  on_concept()
  vim.cmd('Aic expand!')
  ok(wait(5000, function() return vim.bo[docbuf].modified end) and not is_float(), ':Aic expand!: inserted, no float')
  ok(last_note():find('2 lines inserted', 1, true) and calls() == 2, 'its notice; from the cache: ' .. last_note())
  screen(':Aic expand! (quick)')
  vim.cmd('silent undo')

  -- quick with a conflict: the lines it goes under changed meanwhile -> the float, nothing inserted
  on_concept()
  vim.cmd('Aic expand! --fresh')
  vim.api.nvim_buf_set_lines(docbuf, 3, 4, false, { '            // per user, per ip' })
  ok(wait(8000, function() return is_float() end), 'conflict: the float opens instead')
  fl = vim.api.nvim_buf_get_lines(0, 0, -1, false)
  ok(calls() == 3 and fl[1]:find('stale: its text is no longer in the doc', 1, true)
    and vim.api.nvim_buf_line_count(docbuf) == 7, '--fresh asks again; stale, nothing inserted: ' .. fl[1])
  screen(':Aic expand! --fresh, line changed meanwhile')
  feed('q')
  vim.cmd('silent undo')

  -- typing when it arrives: a notice, nothing inserted
  local mode0 = vim.api.nvim_get_mode
  vim.api.nvim_get_mode = function() return { mode = 'i', blocking = false } end
  local n0 = #notes
  on_concept()
  vim.cmd('Aic expand!')
  wait(5000, function() return #notes > n0 and last_note():find('you are typing', 1, true) ~= nil end)
  vim.api.nvim_get_mode = mode0
  ok(last_note():find('ready, but you are typing: :Aic expand! server_app/log_in/count_failures inserts them', 1, true)
    and not vim.bo[docbuf].modified, 'typing: announced, not inserted: ' .. last_note())

  -- refusals, one line each, no float
  local function refused(line, col, pat, what)
    vim.api.nvim_win_set_cursor(0, { line, col })
    n0 = #notes
    vim.cmd('Aic expand')
    wait(3000, function() return #notes > n0 end)
    ok(#notes == n0 + 1 and last_note():find(pat, 1, true) and not is_float(), what .. ': ' .. last_note())
  end
  vim.cmd('Aic expand export_notes')
  ok(wait(5000, function() return last_note():find('nothing to expand', 1, true) ~= nil end)
    and last_note():find('server_app/export_notes has no code; build it first', 1, true) and not is_float(),
    'no code: one line: ' .. last_note())
  vim.api.nvim_buf_set_lines(docbuf, 4, 4, false, { '    log_out' })
  refused(5, 4, 'server_app/log_out is not in the index yet: :w first', 'a new line')
  vim.api.nvim_buf_set_lines(docbuf, 4, 5, false, {})
  vim.api.nvim_buf_set_lines(docbuf, 2, 3, false, { '        count_failures // all of them' })
  refused(3, 8, 'count_failures changed since it was saved: :w first', 'an unsaved edit of its line')
  vim.api.nvim_buf_set_lines(docbuf, 2, 3, false, { '        count_failures' })
  vim.api.nvim_buf_set_lines(docbuf, 4, 4, false, { '' })
  refused(5, 0, 'no concept on this line', 'a blank line')
  vim.api.nvim_buf_call(docbuf, function() vim.cmd('silent edit!') end)
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/server.py'))
  refused(1, 0, 'not in a concept doc: put the cursor on a concept there, or name one', 'not in a concept doc')
  vim.cmd.edit(vim.fn.fnameescape(docfile))

  -- the worker rewrites the doc on disk: an unmodified buffer reloads; a modified one is warned about once
  local doc = require('aic.doc')
  -- the same text written again (or a hook that already put it in the buffer): no reload, no undo step
  local seq0 = vim.api.nvim_buf_call(docbuf, function() return vim.fn.undotree().seq_last end)
  vim.uv.sleep(20)
  write(docfile, DOC)
  doc.check_disk(docbuf)
  ok(vim.api.nvim_buf_call(docbuf, function() return vim.fn.undotree().seq_last end) == seq0 and not vim.bo[docbuf].modified,
    'the same text on disk: no reload, no undo step')
  local ur0 = vim.o.undoreload
  vim.o.undoreload = 0 -- (a setting that would make a reload wipe the undo history)
  write(docfile, DOC .. '    log_out // by the worker\n')
  ok(wait(3000, function() return vim.api.nvim_buf_line_count(docbuf) == 8 end) and not vim.bo[docbuf].modified,
    'rewritten on disk, buffer unmodified: reloaded')
  ok(table.concat(notes, '\n'):find('app.aic changed on disk (the worker?): reloaded', 1, true), 'and it says so')
  vim.cmd('silent undo')
  ok(vim.api.nvim_buf_line_count(docbuf) == 7, 'the reload is an undo step, even with undoreload=0')
  ok(vim.o.undoreload == 0, 'undoreload is restored after the reload')
  vim.o.undoreload = ur0
  vim.cmd('silent redo')
  vim.api.nvim_buf_set_lines(docbuf, 0, 0, false, { '// mine, unsaved' })
  write(docfile, DOC .. '    log_out // again\n')
  wait(3000, function() return last_note():find('not reloaded', 1, true) ~= nil end)
  local warned = #vim.tbl_filter(function(m) return m:find('not reloaded', 1, true) ~= nil end, notes)
  doc.check_disk(docbuf)
  ok(warned == 1 and #vim.tbl_filter(function(m) return m:find('not reloaded', 1, true) ~= nil end, notes) == 1
    and vim.api.nvim_buf_get_lines(docbuf, 0, 1, false)[1] == '// mine, unsaved',
    'modified buffer: never overwritten, warned once: ' .. last_note())

  -- after a worker's turn: one notice from the diagnostics' `turn`, saying the buffer differs
  local d = vim.json.decode(read(proj .. '/.aic/concepts/diagnostics.app.json'))
  d.compiled_at, d.turn = d.compiled_at + 1, { built = 2, pending = 1, at = os.time() }
  d.index.calls = 1
  write(proj .. '/.aic/concepts/diagnostics.app.json', vim.json.encode(d))
  ok(wait(3000, function() return last_note():find("after the worker's turn", 1, true) ~= nil end)
    and last_note():find("after the worker's turn, app: 2 built, 1 still to build · compiled from the saved file", 1, true),
    'the turn notice: ' .. last_note())
  vim.cmd('silent edit!')

  -- a writes_doc send: the preview says so; an unsaved doc refuses it
  local sub = require('aic.submit')
  local pb = sub.preview({ header = '[aic] Plan this', body = 'b', receipt = { writes_doc = true, doc = 'app', sid = 'S1', prompt = 'plan' } }, {})
  local vl = ''
  for _, m in ipairs(vim.api.nvim_buf_get_extmarks(pb, -1, 0, -1, { details = true })) do
    for _, ch in ipairs(m[4].virt_lines and m[4].virt_lines[1] or {}) do vl = vl .. ch[1] end
  end
  ok(vl:find('the worker may rewrite app.aic for this request', 1, true) and not vl:find('template `', 1, true),
    'the preview says the worker may rewrite the doc: ' .. vl)
  local pb2 = sub.preview({ header = '[aic] Plan this', body = 'b', receipt = { writes_doc = true, doc = 'app', sid = 'S1',
    prompt = 'review', source = 'project', shadows = { 'built-in' } } }, {})
  vl = ''
  for _, m in ipairs(vim.api.nvim_buf_get_extmarks(pb2, -1, 0, -1, { details = true })) do
    for _, ch in ipairs(m[4].virt_lines and m[4].virt_lines[1] or {}) do vl = vl .. ch[1] end
  end
  ok(vl:find('(project template `review`, shadows the built-in)', 1, true), 'a template not built-in is named: ' .. vl)
  pb = pb2
  vim.api.nvim_buf_set_lines(docbuf, 0, 0, false, { '// unsaved' })
  vim.api.nvim_set_current_buf(pb)
  vim.cmd('silent write')
  ok(last_note():find('not sent: app has unsaved changes, and this lets the worker rewrite it', 1, true), last_note())
  vim.cmd('silent! bwipeout!')
  vim.api.nvim_buf_call(docbuf, function() vim.cmd('silent edit!') end)

  vim.cmd('silent! %bwipeout!')
  cfg.bin, vim.env.PATH = bin0, path0
  if root0 then
    require('aic.state').activate(root0)
    wait(3000, function() return require('aic.state').root == root0 end)
  end
end

-- :Aic concepts (the real aic, a fake `claude`): async, the new doc in this window, refusals; then :Aic help
do
  local cfg = require('aic.config').options
  local bin0, path0 = cfg.bin, vim.env.PATH
  local root0 = require('aic.state').root
  cfg.bin = vim.fn.fnamemodify(plugin_dir, ':h') .. '/bin/aic'
  local proj = vim.fn.resolve(vim.fn.tempname())
  local fakebin = proj .. '-bin'
  local tree = 'notes_app\n    log_in\n        check_password\n'
  write(fakebin .. '/claude', ([[#!/bin/sh
cat > /dev/null
sleep 1
printf '%%s\n' '{"type":"system","subtype":"init","model":"claude-opus-5-5","session_id":"o"}'
printf '%%s\n' '%s'
]]):format(vim.json.encode({ type = 'result', subtype = 'success', is_error = false, result = '', total_cost_usd = 0,
    session_id = 'o', usage = { input_tokens = 1, output_tokens = 1 }, structured_output = { tree = tree } })))
  vim.fn.setfperm(fakebin .. '/claude', 'rwxr-xr-x')
  vim.env.PATH = fakebin .. ':' .. path0
  vim.fn.mkdir(proj .. '/.aic', 'p')
  write(proj .. '/server.py', 'def login(user, pw):\n    return pw == "x"\n')
  require('aic.state').activate(proj)
  wait(5000, function() return require('aic.state').root == proj end)
  vim.cmd('silent! %bwipeout!')
  vim.cmd.edit(vim.fn.fnameescape(proj .. '/server.py'))
  local code = vim.api.nvim_get_current_buf()
  local function one_window()
    return #vim.api.nvim_tabpage_list_wins(0) == 1 and #vim.api.nvim_list_tabpages() == 1
  end
  local docfile = proj .. '/.aic/docs/app.aic'
  local function said(n, pat) -- (a notice since notes[n]: others, scheduled earlier, may come after it)
    for i = n + 1, #notes do
      if notes[i]:find(pat, 1, true) then
        return notes[i]
      end
    end
  end
  local n0, t0 = #notes, vim.uv.hrtime()
  vim.cmd('Aic concepts')
  ok((vim.uv.hrtime() - t0) / 1e6 < 800 and vim.api.nvim_get_current_buf() == code
    and wait(3000, function() return said(n0, 'writing app.aic from the code') ~= nil end),
    ':Aic concepts returns at once, says it is writing app.aic')
  n0 = #notes
  vim.cmd('Aic concepts')
  ok(wait(3000, function() return said(n0, 'app.aic is being written') ~= nil end), 'a second one while it runs: refused')
  ok(wait(15000, function() return vim.api.nvim_buf_get_name(0) == docfile end) and one_window(),
    'when done the doc shows in this window, no split')
  ok(vim.deep_equal(vim.api.nvim_buf_get_lines(0, 0, -1, false), vim.split(vim.trim(tree), '\n'))
    and vim.bo.filetype == 'aic' and not vim.bo.modified, 'it is the tree the model wrote, a concept doc')
  ok(said(n0, 'wrote app.aic: it is yours now; :w indexes the code against it'), 'and says :w indexes it')
  n0 = #notes
  vim.cmd('Aic concepts')
  ok(wait(3000, function() return said(n0, 'there is a concept doc already (app): :Aic doc app opens it') ~= nil end),
    'no name, a concept doc there: says so')
  n0 = #notes
  vim.cmd('Aic concepts app')
  ok(wait(5000, function() return said(n0, 'exists: it is yours now') ~= nil end)
    and vim.api.nvim_buf_get_name(0) == docfile, 'the doc exists: the CLI refuses, in one line: '
    .. tostring(said(n0, 'exists')))
  n0 = #notes
  vim.cmd('Aic concepts bad/name')
  ok(wait(3000, function() return said(n0, 'bad doc name') ~= nil end), 'a bad name')

  -- :Aic help: the manual in this window (never a split), <C-^> back, topics complete
  local docbuf = vim.api.nvim_get_current_buf()
  vim.cmd('Aic help concepts')
  ok(one_window() and vim.bo.buftype == 'help' and vim.fn.getline('.'):find('*aic-concepts*', 1, true) ~= nil,
    ':Aic help concepts: the help in this window: ' .. vim.fn.getline('.'))
  vim.cmd('Aic help')
  ok(one_window() and vim.fn.getline('.'):find('*aic.txt*', 1, true) ~= nil, ':Aic help: its top')
  vim.cmd('help aic-loop')
  ok(one_window() and vim.fn.getline('.'):find('*aic-loop*', 1, true) ~= nil, ':help from there stays here')
  vim.cmd('execute "normal! \\<C-^>"')
  ok(vim.api.nvim_get_current_buf() == docbuf, '<C-^> goes back to the doc')
  n0 = #notes
  vim.cmd('Aic help nosuch')
  ok(one_window() and vim.api.nvim_get_current_buf() == docbuf and said(n0, 'E149: Sorry, no help for aic-nosuch'),
    'an unknown topic: an error, the doc stays')
  ok(vim.tbl_contains(vim.fn.getcompletion('Aic help ', 'cmdline'), 'workflow')
    and vim.deep_equal(vim.fn.getcompletion('Aic help lo', 'cmdline'), { 'loop' }), ':Aic help <Tab>: the topics')

  vim.cmd('silent! %bwipeout!')
  cfg.bin, vim.env.PATH = bin0, path0
  if root0 then
    require('aic.state').activate(root0)
    wait(3000, function() return require('aic.state').root == root0 end)
  end
end

-- `aic watch` per project root; all stopped on exit
do
  local backend = require('aic.backend')
  local root2 = vim.fn.resolve(vim.fn.tempname())
  vim.fn.mkdir(root2 .. '/.aic', 'p')
  ok(backend.watch_jobs[root] ~= nil, 'watcher running for the first root')
  backend.ensure_watch(root2)
  local j1, j2 = backend.watch_jobs[root], backend.watch_jobs[root2]
  ok(j2 ~= nil and j1 ~= nil and j1 ~= j2, 'a second root gets its own watcher')
  backend.ensure_watch(root2)
  ok(backend.watch_jobs[root2] == j2, 'ensure_watch is idempotent per root')
  vim.api.nvim_exec_autocmds('VimLeavePre', {})
  ok(next(backend.watch_jobs) == nil and wait(3000, function()
    return j1:is_closing() and j2:is_closing()
  end), 'VimLeavePre stops every watcher')
end

-- the fake aigource servers this test started
for _, p in ipairs(vim.split(read(fake_dir .. '/pids') or '', '\n', { trimempty = true })) do
  if (read('/proc/' .. p .. '/cmdline') or ''):find('fake_aigource.py', 1, true) then
    vim.uv.kill(tonumber(p), 'sigterm')
  end
end

io.stdout:write(('\n%d failure(s)\n'):format(failures))
if failures > 0 then
  vim.cmd('cquit 1')
else
  vim.cmd('qa!')
end
