-- Submit through a prompt template: pick a template, answer its input, edit
-- the rendered prompt in a preview buffer (`aic://preview`, current window)
-- and `:w` to send exactly that. Leaving the preview sends nothing and keeps
-- it as a draft; while the worker asks something, a sent one waits (M.kept).
local backend = require('aic.backend')
local state = require('aic.state')
local util = require('aic.util')

local api = vim.api
local M = {
  last_prompt = {}, -- doc -> template last sent for it (this nvim session)
  last_build = nil, -- the build template last used (this nvim session)
  buf = nil, -- the preview buffer
  shown = nil, -- the prompt last shown in it
  kept = {}, -- the prompts not sent and in no preview, oldest first: drafts, and those still being sent
}

local ns = api.nvim_create_namespace('aic_preview')
local MAX_HEADER = 300
local MAX_DRAFTS = 10

-- Would the backend refuse codepoint `c` in a typed header? (PROTOCOL "Prompt
-- templates": digits, @, \, and anything invisible: controls, zero-width,
-- bidi, Unicode tags, private use.) Tabs are fine: whitespace is collapsed.
local function bad_char(c)
  if c == 9 then
    return false
  end
  return c < 32 or c == 127 or (c >= 48 and c <= 57) or c == 64 or c == 92
    or (c >= 0x80 and c <= 0x9F) or c == 0xAD or (c >= 0x200B and c <= 0x200F) or (c >= 0x2028 and c <= 0x202E)
    or (c >= 0x2060 and c <= 0x206F) or c == 0xFEFF or (c >= 0xE000 and c <= 0xF8FF) or (c >= 0xE0000)
    or (c >= 0x80 and vim.fn.strwidth(vim.fn.nr2char(c)) == 0)
    or (c > 127 and vim.fn.nr2char(c):match('^%d$') ~= nil)
end

local function doc_mod()
  return require('aic.doc')
end

-- Templates in picker order: the doc's marker `prompt=`, then the one last
-- sent for this doc, then the rest by name.
local function ordered(list, doc_name)
  local d = doc_mod()
  local b = d.bufnr(doc_name)
  local first = b and api.nvim_buf_get_lines(b, 0, 1, false)[1] or (util.read_lines(d.path(doc_name) or '') or {})[1]
  local prefer = { d.marker(first).prompt, M.last_prompt[doc_name] }
  local rank = function(t)
    if t.error then
      return 4 -- broken ones last
    end
    for i = 1, 2 do -- (either may be nil)
      if prefer[i] and t.name == prefer[i] then
        return i
      end
    end
    return 3
  end
  table.sort(list, function(a, b)
    local ra, rb = rank(a), rank(b)
    if ra ~= rb then
      return ra < rb
    end
    return a.name < b.name
  end)
  return list
end

---------------------------------------------------------------------------
-- preview

-- Problems of header `h`: { { col = byte, len = bytes, msg } } (col nil: whole line).
local function header_problems(h)
  local out = {}
  h = h or ''
  if vim.trim(h) == '' then
    return { { msg = 'the header (line 1) is empty: it is your typed request to the worker' } }
  end
  local col = 0
  for _, c in ipairs(vim.fn.str2list(h)) do
    local ch = vim.fn.nr2char(c)
    if bad_char(c) then
      local shown = (c >= 32 and c < 127) and ("'" .. ch .. "'") or ('U+%04X'):format(c)
      table.insert(out, { col = col, len = #ch, msg = shown .. ' is typed into the worker as you: no digits, @, \\ '
        .. 'or invisible characters (move it to the body)' })
    end
    col = col + #ch
  end
  if vim.fn.strchars(h) > MAX_HEADER then
    table.insert(out, { msg = ('the header is %d characters; keep it under %d'):format(vim.fn.strchars(h), MAX_HEADER) })
  end
  return out
end

local function name_of(sid)
  local id, title = sid:sub(1, 8), state.titles[sid]
  return type(title) == 'string' and title ~= '' and title ~= id and ('"%s" (%s)'):format(util.trunc(title, 40), id)
    or 'session ' .. id
end

-- Where `:w` sends `ctx`, in words.
local function goal(ctx)
  local sid = ctx.offer or not ctx.new and ctx.receipt.sid or 'new'
  return sid ~= 'new' and name_of(sid) or ctx.putback and 'no session' or 'a new claude'
end

local function mark(ctx)
  local buf = ctx.buf
  if not (buf and api.nvim_buf_is_valid(buf)) then
    return
  end
  api.nvim_buf_clear_namespace(buf, ns, 0, -1)
  local h = api.nvim_buf_get_lines(buf, 0, 1, false)[1] or ''
  local tests = ctx.forms and (' · tests %s (<C-t>)'):format(ctx.receipt.tests and 'on' or 'off') or ''
  if ctx.receipt.writes_doc then -- (the template's own flag: the worker may rewrite the doc for this request)
    local src = ctx.receipt.source
    local sh = type(ctx.receipt.shadows) == 'table' and vim.tbl_contains(ctx.receipt.shadows, 'built-in')
    tests = tests .. (' · the worker may rewrite %s.aic for this request%s: once active it decides when, within '
      .. '3 h, until the turn that writes it ends (:Aic grant-end stops it)'):format(ctx.receipt.doc,
      (type(src) == 'string' and src ~= 'built-in') and (' (%s template `%s`%s)'):format(src,
        tostring(ctx.receipt.prompt), sh and ', shadows the built-in' or '') or '')
  end
  api.nvim_buf_set_extmark(buf, ns, 0, 0, {
    virt_lines = { { { ('── to %s, %s%s · <C-g> elsewhere · :w sends · leaving keeps it (:Aic preview) · pasted below ──')
      :format(goal(ctx), ctx.now and 'send now' or 'queued', tests), 'Comment' } } },
  })
  if ctx.note then -- (why it is not sent, and what :w does now: see offer)
    api.nvim_buf_set_extmark(buf, ns, 0, 0, { virt_lines = vim.tbl_map(function(l)
      return { { l, 'WarningMsg' } }
    end, require('aic.trace').wrap(('── not sent: %s ──'):format(ctx.note), vim.o.columns - 10)) })
  end
  local problems = header_problems(h)
  for _, p in ipairs(problems) do
    if p.col then -- the offending character itself; non-ASCII ones (maybe invisible) get a ⟨U+…⟩ label
      api.nvim_buf_set_extmark(buf, ns, 0, p.col, { end_col = p.col + p.len, hl_group = 'AicError',
        virt_text = p.msg:match('^U%+') and { { '⟨' .. p.msg:match('^%S+') .. '⟩', 'AicError' } } or nil,
        virt_text_pos = 'inline' })
    end
  end
  vim.diagnostic.set(ns, buf, vim.tbl_map(function(p)
    return { lnum = 0, col = p.col or 0, severity = vim.diagnostic.severity.ERROR, message = p.msg, source = 'aic' }
  end, problems))
end

-- What quitting would lose: the prompts being sent, and those the human wrote in or sent (`theirs`). One left as
-- it was rendered is not: it can be rendered again.
local function at_stake()
  return vim.tbl_filter(function(c)
    if c.buf and not c.sending then
      c.lines = api.nvim_buf_get_lines(c.buf, 0, -1, false)
    end
    return c.sending or c.theirs or not vim.deep_equal(c.lines, c.rendered)
  end, vim.list_extend({ M.shown and M.shown.buf and M.shown }, M.kept))
end

-- The buffer (aic://unsent) that says what is at stake. Modified, so Neovim does not quit; only until that is decided.
local function unsent_buf(list)
  local b = vim.fn.bufnr('^aic://unsent$')
  if b <= 0 then
    b = api.nvim_create_buf(false, true)
    api.nvim_buf_set_name(b, 'aic://unsent')
    vim.bo[b].buftype, vim.bo[b].bufhidden, vim.bo[b].swapfile = 'acwrite', 'wipe', false
    api.nvim_create_autocmd('BufWriteCmd', { buffer = b, command = "throw 'aic: not sent yet (:q! drops it)'" })
  end
  local lines = { 'Not sent yet. :Aic preview reopens it (:w there sends it), :q! quits and drops it.' }
  if vim.iter(list):any(function(c) return c.sending end) then
    table.insert(lines, 'What is being sent takes a moment, or waits for you in the worker\'s window (:Aic worker).')
  end
  for _, c in ipairs(list) do
    vim.list_extend(lines, { '', '── ' .. (c.asks and 'waits: ' .. c.asks or c.sending and 'being sent'
      or c.note and 'not sent: ' .. util.oneline(c.note) or 'draft') })
    vim.list_extend(lines, c.lines)
  end
  api.nvim_buf_set_lines(b, 0, -1, false, lines)
  vim.bo[b].modified = true
  vim.schedule(function()
    if api.nvim_buf_is_valid(b) then
      vim.bo[b].modified = false -- (or it could not be left)
    end
  end)
  return b
end

-- `:q`, `:x`, `ZZ`, `:wqa`... refuse while something is at stake, as for a file with unsaved changes. `:q!` and
-- `:qa!` quit: `:q!` minds hidden buffers with changes, so that buffer is shown here at once.
local exit_guard
local function guard_exit()
  exit_guard = exit_guard or api.nvim_create_autocmd('ExitPre', { nested = true, callback = function()
    local list = at_stake()
    if #list == 0 then
      return
    elseif vim.bo.modified and vim.bo.buftype == '' then
      -- (a file with changes: `:q` stops at that, `:q!` is to drop it too; only `:wqa` would go on, after writing it)
      local id = api.nvim_create_autocmd('BufWritePost', { once = true, callback = function() unsent_buf(list) end })
      return vim.schedule(function() pcall(api.nvim_del_autocmd, id) end)
    end
    pcall(api.nvim_win_set_buf, 0, unsent_buf(list))
  end })
end
-- (that buffer goes once nothing is at stake)
local function settled()
  local b = vim.fn.bufnr('^aic://unsent$')
  if b > 0 and #at_stake() == 0 then
    pcall(api.nvim_buf_delete, b, { force = true })
  end
end

---------------------------------------------------------------------------
-- sending: a prompt `ctx` goes to the session its preview names, or nowhere: the one it was written for
-- (`receipt.sid`), the one picked with <C-g>, a new claude. When that one is gone, or one turns up where there was
-- none, the preview names another (`offer`); only a second `:w` sends it there.
-- ctx = { lines, rendered (as they were), theirs (the human wrote in it or sent it), receipt, forms, now, putback,
--   root, buf (its preview, while open), note (why it was not sent), offer (sid or 'new'), new (one more claude),
--   sending (from `:w` until it is sent or not), asks (what the worker asks, while it waits for that), asks_sid, job,
--   start, taken (called instead of a notice when not sent) }

local queues = {} -- session id -> the prompts being sent to it, in order; the first has the process
local starts = {} -- project root -> { ctxs, job, asks }: the claude being started for prompts that had none

local function remove(list, x)
  for i = #list, 1, -1 do
    if list[i] == x then
      table.remove(list, i)
    end
  end
end

-- Without a preview now: it is in M.kept until it was sent. -> what that drops, to end a notice with (`all`:
-- nothing: it is about to be opened again).
local function keep(ctx, all)
  remove(M.kept, ctx)
  table.insert(M.kept, ctx)
  local drafts = vim.tbl_filter(function(c) return not c.sending end, M.kept)
  local dropped = {}
  for i = 1, all and 0 or #drafts - MAX_DRAFTS do
    remove(M.kept, drafts[i])
    table.insert(dropped, '"' .. util.trunc(drafts[i].lines[1], 40) .. '"')
  end
  require('aic.status').update()
  return #dropped > 0 and (' (%d at most: dropped %s)'):format(MAX_DRAFTS, table.concat(dropped, ', ')) or ''
end

-- How many prompts wait for an answer in the worker's window.
function M.waiting()
  return #vim.tbl_filter(function(c) return c.asks ~= nil end, M.kept)
end

-- Close the preview, back to where the human was.
local function close(ctx)
  local buf = ctx.buf
  ctx.buf = nil -- (so its BufWipeout keeps no draft)
  if buf and api.nvim_buf_is_valid(buf) then
    if api.nvim_get_current_buf() == buf and ctx.back and api.nvim_buf_is_valid(ctx.back) then
      pcall(api.nvim_win_set_buf, 0, ctx.back)
    end
    pcall(api.nvim_buf_delete, buf, { force = true })
  end
end

-- It was not sent, because of `note`: said in a notice, and whole in the preview (a notice may be cut to the
-- screen); one with no preview open is a draft now.
local function unsent(ctx, note, level)
  local taken, dropped = ctx.taken, ''
  ctx.sending, ctx.taken, ctx.asks, ctx.asks_sid, ctx.start, ctx.note = false, nil, nil, nil, nil, note
  if ctx.buf then
    vim.bo[ctx.buf].modifiable = true
    mark(ctx)
  else
    dropped = keep(ctx, taken ~= nil)
  end
  settled()
  if taken then
    return taken()
  end
  util.notify(util.oneline(('aic: not sent%s: %s'):format(ctx.buf and '' or ' (:Aic preview has it)' .. dropped, note)),
    level or vim.log.levels.ERROR)
end

-- The worker asks something first (`q`: { waiting, session_id }): out of the human's way until it was answered.
local function waits(ctx, q, behind)
  local told = ctx.asks
  ctx.asks, ctx.asks_sid = q.waiting, q.session_id
  close(ctx)
  if vim.tbl_contains(M.kept, ctx) then
    require('aic.status').update()
  else
    keep(ctx)
  end
  if not told and not ctx.taken then
    util.notify(('aic: waits%s: %s · sent after that (:Aic worker)'):format(behind and ' after another' or '',
      util.trunc(util.oneline(q.waiting), math.max(20, vim.o.columns - 90))))
  end
end

-- cb(the sessions that run in `root` and can be sent to, latest first); every session's title is remembered.
local function live(root, cb)
  backend.run({ 'sessions', '--json' }, root, function(ok, out)
    local list, up = ok and util.decode(out), state.live_sessions(root)
    list = type(list) == 'table' and list or {}
    for _, s in ipairs(list) do
      state.titles[s.session_id] = s.title
    end
    cb(vim.tbl_filter(function(s)
      if s.reachable == nil then -- (an older aic's: by its record)
        return vim.tbl_contains(up, s.session_id)
      end
      -- (false: one of Claude Code's own in the background, with no window. Not by its record when true: a session that
      -- moved to another process keeps its first id here, and that id's record is of the process that is gone)
      return s.reachable and s.state ~= 'ended'
    end, list))
  end)
end

-- Not sent, because of `why`: name, in a notice and in the preview's banner, what another `:w` does: send it to
-- session `sid`, else to another one still running here, else start one.
local function offer(ctx, why, sid)
  live(ctx.root, function(list)
    for _, s in ipairs(list) do
      sid = sid or s.session_id ~= ctx.receipt.sid and s.session_id or nil
    end
    ctx.offer = sid or 'new'
    unsent(ctx, (':w again %s (%s)'):format(sid and 'sends to ' .. name_of(sid) or 'starts a new claude and sends to it',
      why), vim.log.levels.WARN)
  end)
end

local deliver

-- The next prompt for that session, when `ctx` was the one being sent.
local function leave_queue(ctx)
  local q = queues[ctx.receipt.sid] or {}
  local first = q[1] == ctx
  remove(q, ctx)
  if #q == 0 then
    queues[ctx.receipt.sid] = nil
  elseif first then
    deliver(q[1])
  end
end

local function enqueue(ctx)
  local q = queues[ctx.receipt.sid] or {}
  queues[ctx.receipt.sid] = q
  table.insert(q, ctx)
  if #q == 1 then
    deliver(ctx)
  elseif q[1].asks then
    waits(ctx, { waiting = q[1].asks, session_id = ctx.receipt.sid }, true)
  end
end

local function sent(ctx, out)
  local got = util.decode(out)
  got = type(got) == 'table' and got or { message = out }
  ctx.sending, ctx.asks = false, nil
  remove(M.kept, ctx)
  util.notify(util.oneline((ctx.taken and 'aic: too late, it went out: ' or '') .. tostring(got.message)))
  if type(got.warning) == 'string' then -- (sent all the same)
    util.notify(util.oneline('aic: ' .. got.warning), vim.log.levels.WARN)
  end
  if not ctx.putback then -- (no template to pick: it needs a change)
    M.last_prompt[ctx.receipt.doc] = ctx.receipt.prompt
  end
  close(ctx)
  settled()
  require('aic.status').update()
  if type(got.title) == 'string' then
    state.titles[ctx.receipt.sid] = got.title
  end
  state.refresh()
  state.resolve() -- (a write grant shows in the statusline)
  backend.ensure_watch(ctx.root) -- (it recompiles the concept docs when the worker's turn ends)
end

-- What a `--wait` command said last: its result.
local function last_line(out)
  return vim.trim(out):match('[^\n]*$')
end

-- Why `aic <cmd>` failed.
local function why(cmd, err, code)
  err = vim.trim(err):gsub('^aic: ', '')
  return err ~= '' and err or ('`aic %s` ended with code %s'):format(cmd, code)
end

deliver = function(ctx)
  local args = { 'submit', '--rendered', '-' }
  if ctx.now then
    table.insert(args, '--now')
  end
  ctx.job = backend.run(vim.list_extend(args, { '--json', '--wait' }), ctx.root, function(ok, out, err, code)
    ctx.job = nil
    leave_queue(ctx)
    if ok then
      return sent(ctx, last_line(out))
    elseif ctx.taken and code == 143 then
      return unsent(ctx)
    end
    err = vim.trim(err)
    local gone = err:match('^aic: written for session (.-), which is not running')
    if gone and ctx.putback then
      return unsent(ctx, ('only session %s, which made this edit, can put it back, and it is not running'):format(gone))
    elseif gone and not ctx.bound then
      return offer(ctx, ('session %s, which it was written for, is not running'):format(gone))
    end
    ctx.bound = ctx.bound or err:find('^aic: this goes by what another session was last sent') ~= nil -- (no other will do)
    unsent(ctx, why('submit', err, code))
  end, nil, vim.json.encode({ -- (on stdin: no file between here and the CLI that anything else could swap)
    header = ctx.lines[1],
    body = table.concat(vim.list_slice(ctx.lines, 2), '\n'),
    receipt = ctx.receipt,
  }), function(line)
    local q = util.decode(line)
    if type(q) == 'table' and q.waiting then
      for i, c in ipairs(vim.list_slice(queues[ctx.receipt.sid] or {})) do
        waits(c, q, i > 1)
      end
    end
  end)
end

-- Start a worker and send to it; one that is already running here was not what `:w` meant: ask. Prompts that had
-- none share the one being started; one more (`ctx.new`) is its own.
local function launch(ctx)
  local s = not ctx.new and starts[ctx.root]
  if s then
    ctx.start = s
    table.insert(s.ctxs, ctx)
    return s.asks and waits(ctx, s.asks, true)
  end
  s = { ctxs = { ctx } }
  ctx.start = s
  local args = { 'start', '--json', '--wait' }
  if ctx.new then
    table.insert(args, '--new')
  else
    starts[ctx.root] = s
  end
  util.notify(('aic: %s in the background, then sending'):format(ctx.new and 'starting one more claude'
    or 'no worker here: starting claude'))
  s.job = backend.run(args, ctx.root, function(ok, out, err, code)
    if starts[ctx.root] == s then
      starts[ctx.root] = nil
    end
    local r = ok and util.decode(last_line(out))
    if type(r) ~= 'table' or not r.session_id then
      r = nil
    elseif r.notice then
      util.notify(util.oneline('aic: ' .. r.notice), vim.log.levels.WARN)
    end
    if r and r.started then
      util.notify(util.oneline('aic: started claude: ' .. (r.where or '')))
    end
    for _, c in ipairs(s.ctxs) do
      c.start, c.asks, c.asks_sid = nil, nil, nil
      if r and r.started then
        c.receipt.sid, c.new, c.note = r.session_id, nil, nil
      end
      if c.taken then
        unsent(c, not r and code ~= 143 and why('start', err, code) or nil)
      elseif not r then
        c.offer = not c.new and 'new' or nil
        unsent(c, why('start', err, code))
      elseif r.started then
        enqueue(c)
      else
        offer(c, 'a worker is already running here', r.session_id)
      end
    end
  end, nil, nil, function(line)
    local q = util.decode(line)
    if type(q) == 'table' and q.waiting then
      s.asks = { waiting = q.where and ('%s (%s)'):format(q.waiting, q.where) or q.waiting, session_id = q.session_id }
      for i, c in ipairs(s.ctxs) do
        waits(c, s.asks, i > 1)
      end
    end
  end)
end

-- Stop sending `ctx`; cb() once it is a draft again: when its process has ended without having sent it.
local function take(ctx, cb)
  if not ctx.sending then
    return cb()
  end
  ctx.taken = cb
  local s = ctx.start
  if ctx.job then
    backend.stop(ctx.job)
  elseif s and vim.iter(s.ctxs):any(function(c) return not c.taken end) then -- (that claude is for others too)
    remove(s.ctxs, ctx)
    unsent(ctx)
  elseif s then
    starts[ctx.root] = starts[ctx.root] ~= s and starts[ctx.root] or nil -- (a later prompt is not to join it)
    backend.stop(s.job)
  elseif vim.tbl_contains(queues[ctx.receipt.sid] or {}, ctx) then
    leave_queue(ctx)
    unsent(ctx)
  end -- (else it is being found out where it can go: that ends in unsent)
end

local function send(ctx)
  if ctx.sending then
    util.notify('aic: already sending this prompt')
    return
  end
  local lines = api.nvim_buf_get_lines(ctx.buf, 0, -1, false)
  local problems = header_problems(lines[1])
  if #problems > 0 then
    util.notify('aic: not sent: ' .. problems[1].msg, vim.log.levels.ERROR)
    return
  end
  local db = ctx.receipt.writes_doc and doc_mod().bufnr(ctx.receipt.doc)
  if db and vim.bo[db].modified then -- (the worker would write over what is not saved)
    util.notify(('aic: not sent: %s has unsaved changes, and this lets the worker rewrite it: :w it first')
      :format(ctx.receipt.doc), vim.log.levels.ERROR)
    return
  end
  ctx.sending, ctx.theirs, ctx.lines = true, true, lines
  vim.bo[ctx.buf].modifiable = false -- (what is typed now would not go out, and be lost with the preview)
  local to = ctx.offer -- (confirmed by this `:w`, for that session only)
  ctx.offer = nil
  if to and to ~= 'new' then
    ctx.receipt.sid = to
  end
  if ctx.putback and not ctx.receipt.sid then
    unsent(ctx, 'it does not say which session made this edit; render it again')
  elseif to == 'new' or ctx.new or not ctx.receipt.sid then
    launch(ctx)
  else
    enqueue(ctx)
  end
end

---------------------------------------------------------------------------
-- the preview buffer

-- <C-t> in the preview: swap {{tests}}'s sentence for the other one where it still reads as rendered (the
-- rest of the preview, edited or not, stays); the receipt then says which went out.
local function toggle_tests(ctx)
  if ctx.sending then
    return util.notify('aic: already sending this prompt')
  end
  local from, to = ctx.forms.on, ctx.forms.off
  if not ctx.receipt.tests then
    from, to = to, from
  end
  for i, l in ipairs(api.nvim_buf_get_lines(ctx.buf, 0, -1, false)) do
    local a, b = l:find(from, 1, true)
    if a then
      api.nvim_buf_set_lines(ctx.buf, i - 1, i, false, { l:sub(1, a - 1) .. to .. l:sub(b + 1) })
      ctx.receipt.tests = not ctx.receipt.tests
      return mark(ctx)
    end
  end
  util.notify(('aic: "%s" is not in the preview any more (edited?): nothing toggled'):format(from),
    vim.log.levels.WARN)
end

-- <C-g> in the preview: which session gets it, of those running here, or one more claude.
local function retarget(ctx)
  if ctx.putback then
    return util.notify(util.oneline(('aic: only %s, which made this edit, can put it back'):format(
      ctx.receipt.sid and name_of(ctx.receipt.sid) or 'the session')))
  elseif ctx.sending then
    return util.notify('aic: already sending this prompt')
  end
  live(ctx.root, function(list)
    if util.typing() then -- (it would go to the menu)
      return util.notify('aic: you were typing: <C-g> again')
    end
    table.insert(list, { new = true })
    vim.ui.select(list, {
      prompt = 'aic: send this to',
      format_item = function(s)
        return s.new and '+ a new claude' or ('%s%s  [%s]'):format(name_of(s.session_id),
          s.session_id == ctx.receipt.sid and not ctx.new and ', as now' or '', s.state or '?')
      end,
    }, function(s)
      if s and ctx.buf and not ctx.sending then
        ctx.receipt.sid, ctx.new = s.session_id, s.new
        ctx.offer, ctx.note, ctx.bound = nil, nil, nil
        mark(ctx)
      end
    end)
  end)
end

-- Show `ctx` for editing in the current window. -> its buffer, or nil (it can't: `ctx` is a draft).
local function open(ctx)
  guard_exit()
  remove(M.kept, ctx) -- (first: what is kept next counts without it)
  if M.buf and api.nvim_buf_is_valid(M.buf) then
    pcall(api.nvim_buf_delete, M.buf, { force = true }) -- (kept, as any preview left)
  end
  require('aic.status').update()
  local b = api.nvim_create_buf(false, true)
  M.buf, M.shown, ctx.buf = b, ctx, b
  pcall(api.nvim_buf_set_name, b, 'aic://preview')
  vim.bo[b].buftype = 'acwrite' -- :w runs BufWriteCmd: send
  vim.bo[b].bufhidden = 'wipe' -- (leaving it makes a draft of it)
  vim.bo[b].swapfile = false
  vim.bo[b].filetype = 'markdown'
  api.nvim_buf_set_lines(b, 0, -1, false, ctx.lines)
  vim.bo[b].modified = false
  local group = api.nvim_create_augroup('aic_preview_' .. b, { clear = true })
  api.nvim_create_autocmd('BufWriteCmd', {
    group = group,
    buffer = b,
    callback = function()
      send(ctx)
    end,
  })
  api.nvim_buf_attach(b, false, {
    on_lines = function() -- any edit (typed or not): re-check the header
      vim.schedule(function()
        if api.nvim_buf_is_valid(b) then
          vim.bo[b].modified = false -- never blocks leaving ('nohidden')
          mark(ctx)
        end
      end)
    end,
  })
  api.nvim_create_autocmd('BufWipeout', {
    group = group,
    buffer = b,
    callback = function()
      pcall(api.nvim_del_augroup_by_id, group)
      if ctx.buf ~= b then
        return
      end
      ctx.buf = nil
      if ctx.sending then
        keep(ctx)
        return util.notify('aic: preview closed while sending; the send goes on')
      end
      ctx.lines = api.nvim_buf_get_lines(b, 0, -1, false)
      util.notify('aic: not sent, kept: :Aic preview' .. keep(ctx))
      settled()
    end,
  })
  ctx.back = api.nvim_get_current_buf()
  local win = require('aic.view').show_buf(b)
  if not (win and api.nvim_win_is_valid(win) and api.nvim_win_get_buf(win) == b) then -- (why was notified)
    pcall(api.nvim_buf_delete, b, { force = true })
    return nil
  end
  ctx.back = vim.fn.bufnr('#') > 0 and vim.fn.bufnr('#') or ctx.back
  vim.keymap.set('n', '<C-g>', function() retarget(ctx) end,
    { buffer = b, desc = 'aic: which session gets this prompt' })
  if ctx.forms then
    vim.keymap.set('n', '<C-t>', function() toggle_tests(ctx) end,
      { buffer = b, desc = 'aic: tests on/off in this prompt' })
  end
  mark(ctx)
  api.nvim_win_set_cursor(win, { 1, 0 })
  if ctx.receipt.sid and not state.titles[ctx.receipt.sid] then
    live(ctx.root, function() mark(ctx) end)
  end
  return b
end

-- Show rendered prompt `r` ({header, body, receipt[, tests_forms]}) for editing in the
-- current window. o = { now = bool, theirs = bool (it has words the human typed) }.
function M.preview(r, o)
  if r.receipt.seq_of == nil then -- (no session then; the CLI tells null from absent)
    r.receipt.seq_of = vim.NIL
  end
  local lines = vim.list_extend({ r.header or '' }, util.split(r.body or ''))
  return open({ now = o and o.now, theirs = o and o.theirs, receipt = r.receipt, root = state.root,
    lines = lines, rendered = lines,
    putback = r.receipt.prompt == 'putback' or r.receipt.back ~= nil, -- (only the session that made the edit can)
    forms = type(r.tests_forms) == 'table' and type(r.receipt.tests) == 'boolean' and r.tests_forms or nil })
end

-- :Aic preview: the prompt that was not sent (several: pick one), as it was left. One that waits stops waiting.
function M.reopen()
  local function go(ctx)
    take(ctx, function()
      if util.typing() then
        return util.notify('aic: not sent any more, kept: :Aic preview (you were typing)')
      end
      open(ctx)
    end)
  end
  local list = vim.iter(M.kept):rev():totable()
  if #list == 0 then
    return util.notify('aic: no unsent prompt' .. (M.buf and api.nvim_buf_is_valid(M.buf) and ' but the one in the preview' or ''))
  elseif #list == 1 then
    return go(list[1])
  end
  vim.ui.select(list, {
    prompt = 'aic: unsent prompts',
    format_item = function(c) -- (what tells two of one template apart is in the body)
      local body = vim.iter(vim.list_slice(c.lines, 2)):find(function(l) return l:match('%S') end) or ''
      local why = c.asks and 'waits: ' .. c.asks or c.sending and 'being sent' or c.note and 'not sent: ' .. c.note
      return util.trunc(('%s %s to %s%s: %s / %s'):format(c.receipt.prompt or '', c.receipt.doc or '', goal(c),
        why and ' [' .. util.trunc(why, 50) .. ']' or '', util.trunc(c.lines[1], 40), vim.trim(body)),
        math.max(40, vim.o.columns - 10))
    end,
  }, function(c)
    if c and vim.tbl_contains(M.kept, c) then
      go(c)
    elseif c then
      util.notify('aic: that one was sent meanwhile')
    end
  end)
end

-- :Aic worker: the tmux window of the session a waiting prompt is for, else of the one whose change is under the
-- cursor, else as `aic show` picks (a claude that asks something first, then the attached one).
function M.show_worker()
  local asking = vim.iter(M.kept):find(function(c) return c.asks ~= nil end)
  local sid = asking and asking.asks_sid
  if not asking then
    sid = require('aic.turn').session_at_cursor()
  end
  backend.run(vim.list_extend({ 'show' }, sid and { '--session', sid } or {}), state.root, function(ok, out, err)
    if not ok or vim.trim(out) ~= '' then
      util.notify(util.oneline(ok and vim.trim(out) or util.cli_err(out, err)), not ok and vim.log.levels.ERROR or nil)
    end
  end)
end

---------------------------------------------------------------------------
-- render

-- Render template `o.prompt` for doc `o.doc` and open the preview.
-- o = { prompt, doc, line1, line2, input, now, concepts (a template that takes concepts, as build) }
function M.render(o)
  if o.prompt == 'build' or o.concepts then -- (built from the saved doc's index)
    local db = doc_mod().bufnr(o.doc)
    if db and vim.bo[db].modified then
      util.notify(('aic: %s has unsaved changes: :w first (it compiles), then build'):format(o.doc),
        vim.log.levels.WARN)
      return
    end
  end
  local args = { 'render', '--json', '--prompt', o.prompt, '--doc', o.doc }
  if o.line1 then
    vim.list_extend(args, { '--from', tostring(o.line1), '--to', tostring(o.line2 or o.line1) })
  end
  if o.input then
    table.insert(args, '--input=' .. o.input) -- (one argv item even when it starts with -)
  end
  backend.run(args, state.root, function(ok, out, err, code)
    local r = ok and util.decode(out)
    if type(r) ~= 'table' or type(r.receipt) ~= 'table' then
      util.notify(util.oneline(('aic render failed (%s): %s'):format(code, util.cli_err(out, err))),
        vim.log.levels.ERROR)
      return
    end
    for _, w in ipairs(type(r.warnings) == 'table' and r.warnings or {}) do
      util.notify('aic: ' .. util.oneline(tostring(w)), vim.log.levels.WARN)
    end
    M.preview(r, { now = o.now, theirs = o.input ~= nil })
  end)
end

-- Ask for the template's input (if it has one), then render.
local function with_input(t, o)
  if not (t.uses_input or t.input) then
    return M.render(o)
  end
  local label = type(t.input) == 'string' and t.input ~= '' and t.input or 'Message'
  vim.ui.input({ prompt = 'aic ' .. t.name .. ': ' .. label .. ': ' }, function(text)
    if text and vim.trim(text) ~= '' then
      o.input = text
      M.render(o)
    end
  end)
end

-- <prefix>s: pick a template, then preview. o = { range, line1, line2, now }
function M.start(o)
  o = o or {}
  local d = doc_mod()
  local buf = api.nvim_get_current_buf()
  local name = d.name_of(buf) or d.current()
  local req = { doc = name, now = o.now }
  if o.range and o.range > 0 then
    if not d.name_of(buf) then
      util.notify('aic: range submit only works in a doc buffer', vim.log.levels.WARN)
      return
    end
    req.line1, req.line2 = o.line1, o.line2
  end
  local db = d.bufnr(name)
  if db and vim.bo[db].modified then
    util.notify(('aic: %s has unsaved changes; the saved file is sent'):format(name), vim.log.levels.WARN)
  end
  backend.run({ 'prompts', '--json' }, state.root, function(ok, out, err)
    local list = ok and util.decode(out)
    if type(list) ~= 'table' then
      util.notify(util.oneline('aic prompts failed: ' .. util.cli_err(out, err)), vim.log.levels.ERROR)
      return
    end
    vim.ui.select(ordered(list, name), {
      prompt = ('aic: submit %s%s with'):format(name, req.line1 and (' lines ' .. req.line1 .. '-' .. req.line2) or ''),
      format_item = function(t)
        if t.error then
          return ('[%s] %s  (broken: %s)'):format(t.source, t.name, util.oneline(t.error))
        end
        -- source first and the description capped: a long description can't hide it
        local desc = vim.fn.strcharpart(util.oneline(t.description ~= '' and t.description or t.header), 0, 80)
        local over = (t.overrides and #t.overrides > 0) and (', overrides ' .. table.concat(t.overrides, ', ')) or ''
        return ('[%s%s] %s — %s'):format(t.source, over, t.name, desc)
      end,
    }, function(t)
      if not t then
        return
      elseif t.error then
        util.notify('aic: ' .. t.error, vim.log.levels.ERROR)
        return
      end
      req.prompt = t.name
      req.concepts = t.uses_concept
      with_input(t, req)
    end)
  end)
end

-- The templates that take concepts (`{{concept}}`: build, plan, grill, optimize, yours), in picker order:
-- the one last used, else `build`, first; then by name.
function M.build_templates(list)
  local out = vim.tbl_filter(function(t) return t.uses_concept and not t.error end, list)
  local first = M.last_build or 'build'
  table.sort(out, function(a, b)
    if (a.name == first) ~= (b.name == first) then
      return a.name == first
    end
    return a.name < b.name
  end)
  return out
end

-- :Aic build[!] [TEMPLATE] / <prefix>B (o.pick: a picker of build_templates): a template that takes concepts
-- (default `build`), through the preview (! = it sends now). In a concept doc: every pending concept, or the
-- concepts on the range. Elsewhere: the project's concept doc (the only one, else the one whose index maps
-- this file, else asked). o = { prompt, pick, range, line1, line2, bang }
function M.build(o)
  o = o or {}
  local d = doc_mod()
  local function render(doc, ranged, name)
    M.last_build = name
    M.render({ prompt = name, doc = doc, line1 = ranged and o.line1 or nil, line2 = ranged and o.line2 or nil,
      now = o.bang, concepts = true })
  end
  local function go(doc, ranged)
    if not o.pick then
      return render(doc, ranged, (o.prompt and o.prompt ~= '') and o.prompt or 'build')
    end
    backend.run({ 'prompts', '--json' }, state.root, function(ok, out, err)
      local list = ok and util.decode(out)
      if type(list) ~= 'table' then
        return util.notify(util.oneline('aic prompts failed: ' .. util.cli_err(out, err)),
          vim.log.levels.ERROR)
      end
      vim.ui.select(M.build_templates(list), {
        prompt = ('aic: build %s%s with'):format(doc, ranged and (' lines ' .. o.line1 .. '-' .. o.line2) or ''),
        format_item = function(t)
          return ('%s — %s'):format(t.name, vim.fn.strcharpart(util.oneline(t.description or ''), 0, 80))
        end,
      }, function(t)
        if t then
          render(doc, ranged, t.name)
        end
      end)
    end)
  end
  local name = d.name_of(api.nvim_get_current_buf())
  if name and d.is_concept(name) then
    return go(name, (o.range or 0) > 0)
  end
  local all = vim.tbl_filter(d.is_concept, d.names())
  if #all <= 1 then
    if #all == 0 then
      return util.notify('aic: no concept doc (.aic/docs/<name>.aic): `aic concepts` writes the first one',
        vim.log.levels.WARN)
    end
    return go(all[1])
  end
  local file = vim.fs.normalize(api.nvim_buf_get_name(0))
  local rel = file:sub(1, #state.root + 1) == state.root .. '/' and file:sub(#state.root + 2) or nil
  local hits = {}
  for _, n in ipairs(all) do
    local idx = rel and util.decode(util.read_file(state.root .. '/.aic/concepts/' .. n .. '.index.json') or '')
    for _, c in ipairs(type(idx) == 'table' and type(idx.concepts) == 'table' and idx.concepts or {}) do
      if vim.tbl_contains(vim.tbl_map(function(s) return s.file end, c.spans or {}), rel) then
        table.insert(hits, n)
        break
      end
    end
  end
  if #hits == 1 then
    return go(hits[1])
  end
  vim.ui.select(#hits > 1 and hits or all, { prompt = 'aic: build from which concept doc' }, function(n)
    if n then
      go(n)
    end
  end)
end

-- :Aic build <Tab>: the templates that take concepts (`aic prompts --json`; a cold call waits at most 3 s).
function M.complete_build(lead)
  local list = util.cli_json({ 'prompts', '--json' }, state.root or state.find_root(), 3000) or {}
  return vim.tbl_filter(function(n) return n:sub(1, #lead) == lead end,
    vim.tbl_map(function(t) return t.name end, M.build_templates(type(list) == 'table' and list or {})))
end

---------------------------------------------------------------------------
-- managing templates

local SKELETON = [[---
description: what this prompt is for (shown in the picker)
header: "Your typed request to the worker, one line (no digits, no @):"
---
{{content}}
]]

local function user_dir()
  local cfg = vim.env.XDG_CONFIG_HOME
  return ((cfg and cfg ~= '') and cfg or (vim.env.HOME .. '/.config')) .. '/aic/prompts'
end

local function edit_file(path)
  require('aic.view').open_code(path, 1)
end

-- Copy (or create) template `name` into the project or user dir (its
-- `compiler/` subdir for a compiler template), then edit it.
local function place(name, text, compiler)
  local sub = compiler and '/compiler' or ''
  vim.ui.select({ 'project (.aic/prompts' .. sub .. ')', 'user (~/.config/aic/prompts' .. sub .. ')' },
    { prompt = 'aic: put ' .. name .. ' in' }, function(choice)
      if not choice then
        return
      end
      local d = (choice:match('^project') and (state.root .. '/.aic/prompts') or user_dir()) .. sub
      local p = d .. '/' .. name .. '.md'
      if not util.exists(p) then
        vim.fn.mkdir(d, 'p')
        util.write_file(p, text)
      end
      edit_file(p)
    end)
end

local function ask_name(cb)
  vim.ui.input({ prompt = 'aic: new template name: ' }, function(n)
    n = n and vim.trim(n):gsub('%.md$', '')
    if n and n ~= '' then
      if not doc_mod().valid(n) then
        util.notify('aic: bad template name ' .. n .. ' (letters, digits, _ . -)', vim.log.levels.ERROR)
        return
      end
      cb(n)
    end
  end)
end

local RESERVED = { compile = true, ask = true, whatif = true, fix = true } -- (the built-ins' names)

-- A new compiler template starts as a copy of the built-in one for its task
-- (never of a project file: the worker can reach those). `ask`: asked with
-- :Aic ask-template; `compile`: <!-- aic: compile=NAME -->.
local function new_compiler(list)
  vim.ui.select({ 'ask', 'compile' }, { prompt = 'aic: a compiler template for' }, function(task)
    if not task then
      return
    end
    ask_name(function(n)
      if RESERVED[n] and n ~= task then
        util.notify(('aic: %s is the built-in %s template; pick another name'):format(n, n), vim.log.levels.ERROR)
        return
      end
      local base
      for _, t in ipairs(list) do
        if t.compiler and t.name == task then
          base = util.read_file(t.builtin or (t.source == 'built-in' and t.path) or '')
        end
      end
      base = base or ('---\ndescription: x\ntask: ' .. task .. '\n---\n')
      if not base:match('\ntask:') then
        base = base:gsub('^%-%-%-\n', '---\ntask: ' .. task .. '\n', 1)
      end
      place(n, (base:gsub('\ndescription:[^\n]*', '\ndescription: ' .. n, 1)), true)
    end)
  end)
end

-- <prefix>p: pick a template to edit (built-ins are copied first) or make one.
-- Lists the submit templates, then the compiler's (`compiler/NAME`).
function M.manage()
  backend.run({ 'prompts', '--json' }, state.root, function(ok, out, err)
    local list = ok and util.decode(out)
    if type(list) ~= 'table' then
      util.notify(util.oneline('aic prompts failed: ' .. util.cli_err(out, err)), vim.log.levels.ERROR)
      return
    end
    backend.run({ 'prompts', '--compiler', '--json' }, state.root, function(ok2, out2)
      for _, t in ipairs(ok2 and util.decode(out2) or {}) do
        t.compiler = true
        table.insert(list, t)
      end
      table.insert(list, { new = 'submit' })
      table.insert(list, { new = 'compiler' })
      vim.ui.select(list, {
        prompt = 'aic: prompt templates',
        format_item = function(t)
          if t.new then
            return '+ new ' .. t.new .. ' template'
          end
          return ('%s%s  [%s%s]%s'):format(t.compiler and 'compiler/' or '', t.name, t.source,
            t.task and (', ' .. t.task) or '', t.error and '  (broken)' or '')
        end,
      }, function(t)
        if not t then
          return
        elseif t.new == 'submit' then
          ask_name(function(n)
            place(n, SKELETON)
          end)
        elseif t.new then
          new_compiler(list)
        elseif t.source == 'built-in' then -- read-only: edit a copy that overrides it
          place(t.name, util.read_file(t.path) or SKELETON, t.compiler)
        else
          edit_file(t.path)
        end
      end)
    end)
  end)
end

return M
