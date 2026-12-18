-- :Aic run: what the project's `start` file can run (`aic run --json`), in a
-- float; picking one runs it in a background tmux window named after it (or,
-- outside tmux, in a :terminal buffer in the current window). Needs no .aic/.
local backend = require('aic.backend')
local config = require('aic.config')
local util = require('aic.util')

local api = vim.api
local M = {
  last = {}, -- start file -> name of the last command run from it (this session)
  terms = {}, -- start file .. '\n' .. name -> { buf, job }: the :terminal it runs in (outside tmux)
}
local ns = api.nvim_create_namespace('aic-run')
local KINDS = { punct = 'AicRunDesc', arg = 'AicRunArg', flag = 'AicRunArg', required = 'AicRunName',
  default = 'AicRunDefault', choice = 'AicRunChoice' }
local MAX_SIG = 40
local FOOTER = '<CR> start (or go to it) · o start+go · a args · <Tab> mark · gd open · q close'

-- Where `start` is looked for: the current file's dir, else the cwd.
local function from()
  local name = api.nvim_buf_get_name(0)
  local d = (vim.bo.buftype == '' and name ~= '') and vim.fs.dirname(name) or nil
  return (d and vim.fn.isdirectory(d) == 1) and d or vim.fn.getcwd()
end

-- `s` split as a shell would (quotes, backslashes), never run: { words } or nil, error.
function M.split(s)
  local out, cur, i, q, any = {}, {}, 1, nil, false
  while i <= #s do
    local c = s:sub(i, i)
    if q == "'" then
      if c == "'" then q = nil else table.insert(cur, c) end
    elseif q == '"' then
      if c == '"' then
        q = nil
      elseif c == '\\' and s:sub(i + 1, i + 1):match('^[\\"$`]$') then
        i = i + 1
        table.insert(cur, s:sub(i, i))
      else
        table.insert(cur, c)
      end
    elseif c:match('%s') then
      if any then
        table.insert(out, table.concat(cur))
        cur, any = {}, false
      end
    elseif c == "'" or c == '"' then
      q, any = c, true
    elseif c == '\\' and i < #s then
      i = i + 1
      table.insert(cur, s:sub(i, i))
      any = true
    else
      table.insert(cur, c)
      any = true
    end
    i = i + 1
  end
  if q then
    return nil, 'unclosed ' .. q
  end
  if any then
    table.insert(out, table.concat(cur))
  end
  return out
end

local function err_of(out, err, code)
  return util.oneline(vim.trim(err ~= '' and err or out) ~= '' and vim.trim(err ~= '' and err or out) or ('exit ' .. code))
end

-- No start file: in an aic project, offer the `start` template (its preview; :w sends it as always).
local function offer(dir, msg)
  local state = require('aic.state')
  local root = state.find_root(dir)
  if not root then
    return util.notify('aic: ' .. msg, vim.log.levels.WARN)
  end
  vim.ui.select({ 'Yes', 'No' }, { prompt = 'aic: No start file here. Ask the worker to write one?' }, function(c)
    if c == 'Yes' then
      state.activate(root, function()
        require('aic.submit').render({ prompt = 'start', doc = require('aic.doc').current() })
      end)
    end
  end)
end

-- `aic run --json` from `dir`: cb(listing) on success; errors notified (or the offer above).
function M.list(dir, cb)
  backend.run({ 'run', '--json' }, dir, function(ok, out, err, code)
    local l = ok and util.decode(out)
    if type(l) == 'table' and type(l.commands) == 'table' then
      return cb(l)
    end
    local msg = err_of(out, err, code)
    if msg:find('no start file', 1, true) then
      return offer(dir, (msg:gsub('^aic: ', '')))
    end
    -- (whole: a refused start file's message ends with how to fix it)
    util.notify('aic run failed: ' .. vim.trim(err ~= '' and err or out), vim.log.levels.ERROR)
  end)
end

---------------------------------------------------------------------------
-- running

-- The :terminal buffer still running command `name` of start file `l`, or nil.
local function term_of(l, name)
  local t = M.terms[l.start .. '\n' .. name]
  if t and api.nvim_buf_is_valid(t.buf) and vim.fn.jobwait({ t.job }, 0)[1] == -1 then
    return t.buf
  end
end

-- Is `e` running (a tmux window, or a :terminal of ours)?
local function running(l, e)
  return e.running or term_of(l, e.name) ~= nil
end

-- Outside tmux: each in a :terminal buffer, the first shown in the current window.
local function in_terminals(l, runs)
  local first
  for i = #runs, 1, -1 do
    local b = api.nvim_create_buf(true, false)
    vim.bo[b].bufhidden = 'hide'
    local cmd = { config.options.bin, 'run', '--' } -- (`--`: a NAME like -h is a command's, not aic's)
    vim.list_extend(cmd, runs[i].words)
    api.nvim_win_set_buf(0, b) -- (each in this window in turn: the terminal gets its size)
    local job
    if vim.fn.has('nvim-0.11') == 1 then
      job = vim.fn.jobstart(cmd, { term = true, cwd = l.dir })
    else
      job = vim.fn.termopen(cmd, { cwd = l.dir })
    end
    M.terms[l.start .. '\n' .. runs[i].name] = { buf = b, job = job }
    first = b
  end
  if first then
    require('aic.view').show_buf(first)
  end
end

-- Start `runs` ({ name, words }) in background tmux windows; go = show the (last) one.
local function in_tmux(l, runs, go)
  local left, started, failed = #runs, {}, {}
  for i, r in ipairs(runs) do
    local args = { 'run', '--json', '--tmux' }
    if go and i == #runs then
      table.insert(args, '--goto')
    end
    table.insert(args, '--')
    vim.list_extend(args, r.words)
    backend.run(args, l.dir, function(ok, out, err, code)
      local res = ok and util.decode(out)
      if type(res) == 'table' and res.window then
        table.insert(started, ('%s (%s)'):format(r.name, res.window))
      else
        table.insert(failed, r.name .. ': ' .. err_of(out, err, code))
      end
      left = left - 1
      if left == 0 then
        if #started > 0 then
          util.notify(util.oneline('aic: started ' .. table.concat(started, ', ') .. ' in tmux'))
        end
        if #failed > 0 then
          util.notify(util.oneline('aic run failed: ' .. table.concat(failed, '; ')), vim.log.levels.ERROR)
        end
      end
    end)
  end
end

local function run_all(l, runs, go)
  if #runs == 0 then
    return
  end
  M.last[l.start] = runs[#runs].entry and runs[#runs].entry.name or runs[#runs].name
  if vim.env.TMUX and vim.env.TMUX ~= '' then
    in_tmux(l, runs, go)
  else
    in_terminals(l, runs)
  end
end

local function go_to(l, e)
  local term = term_of(l, e.name)
  if term then
    return require('aic.view').show_buf(term)
  end
  local args = { 'run', '--goto', '--' }
  vim.list_extend(args, vim.split(e.name, ' ', { plain = true }))
  backend.run(args, l.dir, function(ok, out, err, code)
    if not ok then
      util.notify('aic run --goto failed: ' .. err_of(out, err, code), vim.log.levels.ERROR)
    end
  end)
end

-- Ask for `e`'s arguments: cb(words) (nil: cancelled).
local function ask_args(e, cb)
  vim.ui.input({ prompt = ('aic run %s %s: '):format(e.label or e.name, e.signature) }, function(text)
    if text == nil then
      return cb(nil)
    end
    local words, why = M.split(text)
    if not words then
      util.notify('aic: arguments: ' .. why, vim.log.levels.ERROR)
      return cb(nil)
    end
    cb(words)
  end)
end

-- Run entries `es` (asking arguments where `ask`, or where they are required), one after the other.
local function start(l, es, o)
  local runs = {}
  local function step(i)
    local e = es[i]
    if not e then
      return run_all(l, runs, o.go)
    end
    local function add(words)
      if words then
        local w = vim.split(e.name, ' ', { plain = true })
        vim.list_extend(w, words)
        table.insert(runs, { name = e.name, words = w, entry = e })
      end
      step(i + 1)
    end
    if o.ask or e.required then
      ask_args(e, add)
    else
      add({})
    end
  end
  step(1)
end

---------------------------------------------------------------------------
-- the float

local function width(s)
  return vim.fn.strdisplaywidth(s)
end

local function render(st)
  local l, lines, marks = st.l, {}, {}
  local nw, sw = 1, 0
  for _, e in ipairs(l.commands) do
    e.label = tostring(e.label or e.name):gsub('%c', '?') -- (what is shown; e.name is what runs)
    nw = math.max(nw, width(e.label))
    sw = math.max(sw, math.min(width(e.signature), MAX_SIG))
  end
  st.at, st.first = {}, nil
  local function add(s, hl)
    table.insert(lines, s)
    if hl then
      table.insert(marks, { #lines - 1, 0, #s, hl })
    end
  end
  if l.error and l.error ~= '' then
    add('⚠ ' .. l.error, 'AicError')
  end
  for _, e in ipairs(l.commands) do
    local mark = st.marked[e.name] and '+' or ' '
    local live = running(l, e)
    local dot = live and '●' or (e.window ~= vim.NIL and e.window) and '○' or ' '
    local sig = e.signature
    if width(sig) > MAX_SIG then
      sig = vim.fn.strcharpart(sig, 0, MAX_SIG - 1) .. '…'
    end
    local head = ('%s %s %s'):format(mark, dot, e.label)
    local s = head .. (' '):rep(nw - width(e.label) + 2) .. sig .. (' '):rep(sw - width(sig) + 2)
    local dcol = #s
    local desc = e.description .. (#(e.aliases or {}) > 0 and (' (' .. table.concat(e.aliases, ', ') .. ')') or '')
      .. ((not live and type(e.exit) == 'number') and ('  exit ' .. e.exit) or '')
    s = s .. desc
    table.insert(lines, s)
    local row = #lines - 1
    st.at[#lines] = e
    st.first = st.first or #lines
    local p = 0
    if mark ~= ' ' then
      table.insert(marks, { row, 0, 1, 'AicRunMark' })
    end
    p = #mark + 1
    if dot ~= ' ' then
      table.insert(marks, { row, p, p + #dot, live and 'AicRunRunning' or 'AicRunDesc' })
    end
    p = p + #dot + 1
    table.insert(marks, { row, p, p + #e.label, e.whole and 'AicRunDesc' or 'AicRunName' })
    local c = #head + nw - width(e.label) + 2
    if sig == e.signature then
      for _, part in ipairs(e.parts or {}) do
        table.insert(marks, { row, c, c + #part[1], KINDS[part[2]] or 'AicRunArg' })
        c = c + #part[1]
      end
    else
      table.insert(marks, { row, c, c + #sig, 'AicRunArg' })
    end
    table.insert(marks, { row, dcol, #s, 'AicRunDesc' })
  end
  add('')
  add(FOOTER, 'Comment')
  util.set_lines(st.buf, lines)
  api.nvim_buf_clear_namespace(st.buf, ns, 0, -1)
  for _, m in ipairs(marks) do
    pcall(api.nvim_buf_set_extmark, st.buf, ns, m[1], m[2], { end_col = m[3], hl_group = m[4] })
  end
  return lines
end

local function at_cursor(st)
  return st.at[api.nvim_win_get_cursor(st.win)[1]]
end

local function close(st)
  if api.nvim_win_is_valid(st.win) then
    api.nvim_win_close(st.win, true)
  end
end

-- The marked entries (in list order), else the one under the cursor.
local function targets(st)
  local out = {}
  for _, e in ipairs(st.l.commands) do
    if st.marked[e.name] then
      table.insert(out, e)
    end
  end
  if #out == 0 then
    out = { at_cursor(st) }
  end
  return out
end

-- <CR> / o / :Aic run NAME: start them; one that runs already is shown instead (several: it is skipped).
-- `a` (o.ask) always starts a new copy: other arguments (another port) are what it is for.
local function act(l, es, o)
  if not o.ask then
    if #es == 1 and running(l, es[1]) then
      M.last[l.start] = es[1].name
      return go_to(l, es[1])
    end
    local skip = vim.tbl_filter(function(e)
      return running(l, e)
    end, es)
    if #skip > 0 then
      util.notify(util.oneline('aic: already running: ' .. table.concat(vim.tbl_map(function(e)
        return e.label or e.name
      end, skip), ', ')))
      es = vim.tbl_filter(function(e)
        return not running(l, e)
      end, es)
    end
  end
  start(l, es, o)
end

local function act_float(st, o)
  local es = targets(st)
  if #es == 0 then
    return
  end
  close(st)
  act(st.l, es, o)
end

function M.show(l)
  local st = { l = l, marked = {} }
  local home = vim.env.HOME or ''
  local where = l.start:sub(1, #home + 1) == home .. '/' and ('~' .. l.start:sub(#home + 1)) or l.start
  where = where:gsub('%c', '?')
  st.buf, st.win = util.float({ '' }, { title = ' aic run: ' .. where .. ' ', width = 110,
    height = #l.commands + 3 })
  vim.bo[st.buf].modifiable = false
  vim.wo[st.win].cursorline = true
  vim.wo[st.win].wrap = false
  local lines = render(st)
  local w = 20
  for _, s in ipairs(lines) do
    w = math.max(w, width(s) + 1)
  end
  api.nvim_win_set_config(st.win, { relative = 'editor', width = math.min(w, vim.o.columns - 6),
    height = math.min(#lines, vim.o.lines - 6), row = math.max(0, math.floor((vim.o.lines - #lines) / 2) - 1),
    col = math.max(0, math.floor((vim.o.columns - math.min(w, vim.o.columns - 6)) / 2)) })
  local row = st.first or 1
  for r, e in pairs(st.at) do
    if e.name == M.last[l.start] then
      row = r
    end
  end
  api.nvim_win_set_cursor(st.win, { row, 0 })
  local function key(lhs, fn, desc)
    vim.keymap.set('n', lhs, function()
      if at_cursor(st) then
        fn()
      end
    end, { buffer = st.buf, nowait = true, desc = 'aic run: ' .. desc })
  end
  key('<CR>', function() act_float(st, {}) end, 'start (or go to it)')
  key('o', function() act_float(st, { go = true }) end, 'start and go to it')
  key('a', function() act_float(st, { ask = true }) end, 'start with arguments')
  key('<Tab>', function()
    local e = at_cursor(st)
    st.marked[e.name] = not st.marked[e.name] or nil
    local r = api.nvim_win_get_cursor(st.win)[1]
    render(st)
    if st.at[r + 1] then
      api.nvim_win_set_cursor(st.win, { r + 1, 0 })
    end
  end, 'mark')
  local function open()
    local e = at_cursor(st)
    close(st)
    require('aic.view').open_code(l.start, e.line or 1)
  end
  key('gd', open, 'open the start file at it')
  key('e', open, 'open the start file at it')
  return st
end

---------------------------------------------------------------------------
-- entry points

-- The entry `words` (NAME [ARGS...]) runs, as `aic run` resolves it: the longest name path, an alias
-- allowed at every level; `.` the whole file. nil: unknown.
function M.resolve(l, words)
  if words[1] == '.' then
    return l.commands[#l.commands]
  end
  local function at(path, i, w) -- word `w` names the command path[1..i] (its name or an alias)?
    if path[i] == w then
      return true
    end
    for _, x in ipairs(l.commands) do
      if #(x.path or {}) == i and vim.deep_equal(x.path, vim.list_slice(path, 1, i))
        and vim.tbl_contains(x.aliases or {}, w) then
        return true
      end
    end
    return false
  end
  local best
  for _, e in ipairs(l.commands) do
    local path = e.path or {}
    if not e.whole and #path > 0 and #path <= #words and (not best or #path > #best.path) then
      local match = true
      for i = 1, #path do
        match = match and at(path, i, words[i])
      end
      if match then
        best = e
      end
    end
  end
  return best
end

-- :Aic run [NAME ARGS...]: the float, or run NAME directly (args split like a shell's).
function M.open(args)
  local dir = from()
  local words, why = M.split(args or '')
  if not words then
    return util.notify('aic run: ' .. why, vim.log.levels.ERROR)
  end
  M.list(dir, function(l)
    if #words == 0 then
      return M.show(l)
    end
    local e = M.resolve(l, words)
    if e and #words == math.max(#e.path, 1) then -- (NAME alone: like <CR> on it; with arguments: a new copy)
      return act(l, { e }, {})
    end
    -- (remembered under the entry's real name, however it was typed; unknown: `aic run` says so)
    run_all(l, { { name = e and e.name or words[1], words = words, entry = e } })
  end)
end

-- Completion of NAME (cmdline completion is synchronous: this one call waits, at most 3 s).
function M.complete(lead, rest)
  if rest:match('%S%s') then
    return {}
  end
  local ok, res = pcall(function()
    return vim.system({ config.options.bin, 'run', '--json' }, { cwd = from(), text = true, env = { NO_COLOR = '1' } })
      :wait(3000)
  end)
  local l = ok and res.code == 0 and util.decode(res.stdout)
  local out = {}
  for _, e in ipairs(type(l) == 'table' and l.commands or {}) do
    for _, n in ipairs(vim.list_extend({ e.path and e.path[1] or e.name }, e.aliases or {})) do
      if n:sub(1, #lead) == lead and not vim.tbl_contains(out, n) then
        table.insert(out, n)
      end
    end
  end
  return out
end

return M
