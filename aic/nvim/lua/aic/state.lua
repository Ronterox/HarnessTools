-- Project/session state: root + session dir resolution, file watching and
-- cached contents of the session files. Other modules subscribe via M.on().
local backend = require('aic.backend')
local config = require('aic.config')
local util = require('aic.util')

local uv = vim.uv or vim.loop

local M = {
  root = nil, -- project root (contains .aic/)
  dir = nil, -- absolute session dir
  sid = nil,
  status = nil, -- last `aic status --json`
  events = {}, -- trace events in file order
  by_id = {},
  touched = {},
  agents = {}, -- agents.json: trace id of an Agent call -> its subagent (PROTOCOL)
  subs = {}, -- subagent id -> { events, by_id } from agents/<id>.jsonl
  diagnostics = {}, -- doc name -> last compile (diagnostics.<doc>.json)
  seen = {}, -- set: id -> true
  hold = false,
  compiling = false, -- `compiling` file exists
  local_compiling = false, -- a compile we started is running
  compile_queued = false, -- backend queued one more pass after the running one
  asking = 0,
  usage = nil, -- usage.json of the session
  titles = {}, -- session id -> its title, of those listed so far
  quota = nil, -- account quota from `aic usage --json` (nil when unknown)
}

local listeners = {}
local stats = {}
local trace_offset = 0
local trace_ino = nil -- the watcher rebuilds trace.jsonl as a new file (new inode)
local handles = {} -- fs_event / timer handles for the session dir
local others = {} -- the other live sessions' traces (M.other): session id -> { events, by_id, agents, subs, ... }
local root_handles = {}
-- debounce/throttle closures own a uv timer: create them once and reuse them
-- across sessions and roots instead of leaking one per set_dir/activate
local refresh_soon, resolve_soon, concepts_soon, others_soon
local concept_stats = {} -- diagnostics.<doc>.json in .aic/concepts -> stat signature
local concepts_watched = false

function M.on(name, fn)
  listeners[name] = listeners[name] or {}
  table.insert(listeners[name], fn)
end

function M.emit(name, ...)
  for _, fn in ipairs(listeners[name] or {}) do
    local ok, err = pcall(fn, ...)
    if not ok then
      util.notify(('aic: %s handler failed: %s'):format(name, err), vim.log.levels.WARN)
    end
  end
end

-- Nearest ancestor of `path` (default cwd) containing .aic/.
function M.find_root(path)
  return vim.fs.root(path or vim.fn.getcwd(), '.aic')
end

function M.fallback_root(path)
  return vim.fs.root(path or vim.fn.getcwd(), '.git') or vim.fn.getcwd()
end

function M.active()
  return M.root ~= nil and M.dir ~= nil
end

local function close_handles(list)
  for _, h in ipairs(list) do
    if not h:is_closing() then
      h:stop()
      h:close()
    end
  end
  for i = #list, 1, -1 do
    list[i] = nil
  end
end

-- Watch `path` with fs_event; fall back to a polling timer calling `on_poll`.
local function watch(path, list, cb, poll_cb)
  local h = uv.new_fs_event()
  local ok = h and h:start(path, {}, function(err)
    if not err then
      cb()
    end
  end)
  if ok then
    table.insert(list, h)
    return
  end
  if h then
    h:close()
  end
  if poll_cb then
    local t = uv.new_timer()
    t:start(config.options.poll_interval, config.options.poll_interval, function()
      vim.schedule(poll_cb)
    end)
    table.insert(list, t)
  end
end

local function reset_cache()
  M.events, M.by_id, M.touched, M.diagnostics, M.seen = {}, {}, {}, {}, {}
  M.agents, M.subs = {}, {}
  others = {} -- (their watches are in `handles`)
  M.usage = nil
  M.hold, M.compiling = false, false
  stats = {}
  trace_offset = 0
end

local function set_dir(dir)
  close_handles(handles)
  reset_cache()
  M.dir = dir
  if dir then
    refresh_soon = refresh_soon or util.debounce(config.options.debounce, function()
      M.refresh()
    end)
    watch(dir, handles, refresh_soon, function()
      M.refresh()
    end)
    M.refresh(true)
  end
  concept_stats = {}
  M.refresh_concepts(true)
  M.emit('session')
  M.emit('refresh')
end

-- Run `aic status --json` and (re)point at the session dir it names.
function M.resolve(cb)
  if not M.root then
    if cb then
      cb()
    end
    return
  end
  backend.run({ 'status', '--json' }, M.root, function(ok, out, err)
    local st = ok and util.decode(out)
    if type(st) ~= 'table' then
      if not M.status_warned then
        M.status_warned = true
        util.notify('aic status failed: ' .. util.cli_err(out, err), vim.log.levels.WARN)
      end
      if cb then
        cb()
      end
      return
    end
    M.status_warned = false
    M.status = st
    if not concepts_watched then
      M.refresh_concepts(true)
    end
    if type(st.root) == 'string' and st.root ~= '' then
      M.root = st.root
    end
    local dir = type(st.dir) == 'string' and st.dir ~= '' and util.abs(M.root, st.dir) or nil
    M.sid = st.session_id
    if dir ~= M.dir then
      set_dir(dir)
    else
      M.emit('refresh')
    end
    if cb then
      cb()
    end
  end)
end

function M.deactivate()
  pcall(function()
    require('aic.live').stop()
  end)
  close_handles(handles)
  close_handles(root_handles)
  reset_cache()
  concept_stats = {}
  M.root, M.dir, M.sid, M.status = nil, nil, nil, nil
end

-- Activate aic for `root` (no-op if already active there).
function M.activate(root, cb)
  if M.root == root and M.dir then
    if cb then
      cb()
    end
    return
  end
  if M.root ~= root then
    M.deactivate()
    M.root = root
    -- attachment changes (.aic/current, new workers) => re-resolve the session
    resolve_soon = resolve_soon or util.throttle(1000, function()
      M.resolve()
    end)
    watch(root .. '/.aic', root_handles, resolve_soon)
    watch(root .. '/.aic/workers', root_handles, resolve_soon)
    concepts_watched = false
  end
  M.resolve(cb)
end

---------------------------------------------------------------------------
-- loading session files

-- Read the complete new lines of the trace file `path` (fs_stat `st`) into
-- `t` = { events, by_id, offset, ino }. Starts over when the file shrank or
-- was replaced (the watcher rebuilds a trace as a new file).
-- `max`: at most about that many bytes now. -> how many it read, and whether the file has more.
local function read_trace(t, path, st, max)
  if st.size < t.offset or (t.ino and st.ino ~= t.ino) then
    t.events, t.by_id, t.offset = {}, {}, 0
  end
  t.ino = st.ino
  local f = io.open(path, 'rb')
  if not f then
    return 0, false
  end
  f:seek('set', t.offset)
  local data = f:read(max or '*a') or ''
  while max and #data >= max and not data:find('\n', 1, true) do -- (a line longer than that)
    max = max * 2
    data = data .. (f:read(max - #data) or '')
  end
  f:close()
  local more = t.offset + #data < st.size and #data > 0
  local last_nl = data:find('\n[^\n]*$') -- linear, unlike '.*()\n'
  if not last_nl then
    return #data, false -- no complete line yet
  end
  t.offset = t.offset + last_nl
  for line in data:sub(1, last_nl):gmatch('[^\n]+') do
    local ev = util.decode(line)
    if type(ev) == 'table' and ev.id then
      ev.id = tostring(ev.id)
      local old = t.by_id[ev.id]
      if old then
        for k in pairs(old) do
          old[k] = nil
        end
        for k, v in pairs(ev) do
          old[k] = v
        end
      else
        table.insert(t.events, ev)
        t.by_id[ev.id] = ev
      end
    end
  end
  return #data, more
end

local function load_trace(st)
  if not st then
    M.events, M.by_id, trace_offset = {}, {}, 0
    return
  end
  local t = { events = M.events, by_id = M.by_id, offset = trace_offset, ino = trace_ino }
  read_trace(t, M.dir .. '/trace.jsonl', st)
  M.events, M.by_id, trace_offset, trace_ino = t.events, t.by_id, t.offset, t.ino
end

-- agents.json of session dir `dir`, and the trace of every subagent it names (incrementally), into `into`.
-- `max`: at most about that many bytes of them now. -> whether there is more.
local function load_agents(into, dir, max)
  local more = false
  local a = util.read_json(dir .. '/agents.json')
  into.agents = type(a) == 'table' and a or {}
  local keep = {}
  for _, e in pairs(into.agents) do
    local id = type(e) == 'table' and e.agent
    if type(id) == 'string' and id:match('^[%w_-]+$') then
      keep[id] = true
      local t = into.subs[id] or { events = {}, by_id = {}, offset = 0 }
      into.subs[id] = t
      local path = dir .. '/agents/' .. id .. '.jsonl'
      local st = uv.fs_stat(path)
      if st and max and max <= 0 then
        more = more or st.size > t.offset
      elseif st then
        local n, rest = read_trace(t, path, st, max)
        max, more = max and max - n, more or rest
      else
        t.events, t.by_id, t.offset, t.ino = {}, {}, 0, nil
      end
    end
  end
  for id in pairs(into.subs) do
    if not keep[id] then
      into.subs[id] = nil
    end
  end
  return more
end

-- The sessions of `root` whose Claude Code still runs, by their record (.aic/workers/<sid>.json): ids, sorted.
function M.live_sessions(root)
  local out, dir = {}, root .. '/.aic/workers'
  for name in vim.fs.dir(dir) do
    local sid = name:match('^([%w_-]+)%.json$')
    local w = sid and util.read_json(dir .. '/' .. name)
    if type(w) == 'table' and w.state ~= 'ended' and util.pid_alive(w.pid) then
      table.insert(out, sid)
    end
  end
  table.sort(out)
  return out
end

-- What is new of another session's files, into `t`: some of it now, the rest a bit at a time (a trace can be long,
-- and reading it all at once would hold the editor), then 'turn' is emitted.
local CHUNK = 32 * 1024 -- (a few ms)
local function read_other(t, dir)
  local st, n, more = uv.fs_stat(dir .. '/trace.jsonl'), 0, false
  if st then
    n, more = read_trace(t, dir .. '/trace.jsonl', st, CHUNK)
  end
  more = load_agents(t, dir, CHUNK - n) or more
  if more then
    vim.defer_fn(function()
      if others[t.sid] == t and not read_other(t, dir) then
        t.reading = false
        M.emit('turn')
      end
    end, 5)
  end
  return more
end

-- Session `sid`'s trace: { events, by_id, agents, subs }. The attached one's is M itself; another one's is read here,
-- what is new each time (`reading`: there is more to come), and a change in its dir emits 'turn' from then on.
function M.other(sid)
  if sid == M.sid then
    return M
  end
  local dir = M.root .. '/.aic/sessions/' .. sid
  local t = others[sid] or { sid = sid, events = {}, by_id = {}, offset = 0, agents = {}, subs = {} }
  others[sid] = t
  if not t.watched and util.exists(dir) then
    t.watched = true
    others_soon = others_soon or util.debounce(config.options.debounce, function()
      M.emit('turn')
    end)
    watch(dir, handles, others_soon, others_soon)
  end
  if not t.reading then
    t.reading = read_other(t, dir)
  end
  return t
end

local function load_seen()
  local s = util.read_json(M.dir .. '/seen.json')
  M.seen = {}
  if type(s) == 'table' and type(s.seen) == 'table' then
    for _, id in ipairs(s.seen) do
      M.seen[tostring(id)] = true
    end
  end
end

local files = { 'trace.jsonl', 'seen.json', 'touched.json', 'agents.json', 'chat.md', 'hold', 'compiling', 'usage.json',
  'scopes.json', 'reviews.json' }

-- The session files to stat: the fixed ones, every diagnostics.<doc>.json on
-- disk, and those seen before (so a removed one is noticed).
local function session_files()
  local names, seen = vim.list_extend({}, files), {}
  for name, t in vim.fs.dir(M.dir) do
    if t == 'file' and name:match('^diagnostics%..+%.json$') then
      table.insert(names, name)
      seen[name] = true
    end
  end
  for name in pairs(stats) do
    if name:match('^diagnostics%..+%.json$') and not seen[name] then
      table.insert(names, name)
    end
  end
  return names
end

-- Re-stat the session files and reload the ones that changed.
-- `initial` is passed to listeners (true on the first load of a session).
function M.refresh(initial)
  if not M.dir then
    return
  end
  local changed = {}
  for _, name in ipairs(session_files()) do
    local st = uv.fs_stat(M.dir .. '/' .. name)
    local sig = st and (st.mtime.sec .. '.' .. st.mtime.nsec .. ':' .. st.size) or 'none'
    if initial or sig ~= stats[name] then
      stats[name] = sig
      changed[name] = st or false
    end
  end
  if next(changed) == nil then
    return
  end
  if changed['trace.jsonl'] ~= nil then
    load_trace(changed['trace.jsonl'])
  end
  if changed['seen.json'] ~= nil then
    load_seen()
  end
  if changed['agents.json'] ~= nil then
    load_agents(M, M.dir) -- (the watcher rewrites it whenever a subagent's trace grows)
  end
  if changed['trace.jsonl'] ~= nil or changed['seen.json'] ~= nil or changed['agents.json'] ~= nil then
    M.emit('trace')
  end
  local decided = changed['scopes.json'] ~= nil or changed['reviews.json'] ~= nil
  if decided or changed['trace.jsonl'] ~= nil or changed['agents.json'] ~= nil then
    M.emit('turn', decided)
  end
  if changed['touched.json'] ~= nil then
    local t = util.read_json(M.dir .. '/touched.json')
    M.touched = type(t) == 'table' and t or {}
    M.emit('touched')
  end
  local changed_docs = {}
  for name, st in pairs(changed) do
    local doc = name:match('^diagnostics%.(.+)%.json$')
    -- (a concept doc's diagnostics come from .aic/concepts/ only)
    if doc and require('aic.doc').valid(doc) and not require('aic.doc').is_concept(doc) then
      M.diagnostics[doc] = st and util.read_json(M.dir .. '/' .. name) or nil
      table.insert(changed_docs, doc)
    end
  end
  table.sort(changed_docs) -- a stable order (the last one fills the quickfix list)
  for _, doc in ipairs(changed_docs) do
    M.emit('diagnostics', doc, M.diagnostics[doc], initial)
  end
  if changed['chat.md'] ~= nil then
    M.emit('chat')
  end
  if changed['usage.json'] ~= nil then
    local u = util.read_json(M.dir .. '/usage.json')
    M.usage = type(u) == 'table' and u or nil
    M.emit('usage', initial)
  end
  if changed['hold'] ~= nil then
    M.hold = changed['hold'] ~= false
  end
  if changed['compiling'] ~= nil then
    M.compiling = changed['compiling'] ~= false
    if not M.compiling then
      M.compile_queued = false
    end
  end
  M.emit('refresh')
end

-- A concept doc's diagnostics are the project's, not a worker's: they live in
-- .aic/concepts/ and load whether or not a worker is attached (DESIGN.md
-- "Concept programming").
function M.refresh_concepts(initial)
  if not M.root then
    return
  end
  local d, now = M.root .. '/.aic/concepts', {}
  -- watched once it exists (a new .aic/concepts/ wakes the .aic watcher, which re-resolves)
  if not concepts_watched and vim.fn.isdirectory(d) == 1 then
    concepts_watched = true
    concepts_soon = concepts_soon or util.debounce(config.options.debounce, function()
      M.refresh_concepts()
    end)
    watch(d, root_handles, concepts_soon, function()
      M.refresh_concepts()
    end)
  end
  if vim.fn.isdirectory(d) == 1 then
    for name, t in vim.fs.dir(d) do
      if t == 'file' and name:match('^diagnostics%..+%.json$') then
        now[name] = true
      end
    end
  end
  for name in pairs(concept_stats) do
    now[name] = true -- (a removed one is noticed)
  end
  local changed = {}
  for name in pairs(now) do
    local st = uv.fs_stat(d .. '/' .. name)
    local sig = st and (st.mtime.sec .. '.' .. st.mtime.nsec .. ':' .. st.size) or 'none'
    local doc = name:match('^diagnostics%.(.+)%.json$')
    -- only a concept doc's (any other doc's come from the worker's session), or one loaded before and gone now
    local doc_mod = require('aic.doc')
    local ours = doc_mod.valid(doc) and (doc_mod.is_concept(doc) or (not st and concept_stats[name] ~= nil))
    if (initial or sig ~= concept_stats[name]) and ours then
      concept_stats[name] = sig
      M.diagnostics[doc] = st and util.read_json(d .. '/' .. name) or nil
      table.insert(changed, doc)
    end
  end
  table.sort(changed)
  for _, doc in ipairs(changed) do
    M.emit('diagnostics', doc, M.diagnostics[doc], initial)
  end
  if #changed > 0 then
    M.emit('refresh')
  end
end

---------------------------------------------------------------------------
-- seen state

-- Events that count as inbox items (worker activity).
function M.seenable(ev)
  return ev and (ev.kind == 'tool' or ev.kind == 'text')
end

function M.is_unseen(ev)
  return M.seenable(ev) and not M.seen[ev.id]
end

function M.unseen_count()
  local n = 0
  for _, ev in ipairs(M.events) do
    if M.is_unseen(ev) then
      n = n + 1
    end
  end
  return n
end

local function save_seen()
  if not M.dir then
    return
  end
  local ids = vim.tbl_keys(M.seen)
  table.sort(ids)
  vim.fn.mkdir(M.dir, 'p')
  local ok, err = pcall(util.write_atomic, M.dir .. '/seen.json', vim.json.encode({ seen = ids }))
  if not ok then
    util.notify('aic: cannot write seen.json: ' .. tostring(err), vim.log.levels.ERROR)
  end
end

-- Mark event ids seen (val=true) or unseen (val=false).
function M.set_seen(ids, val)
  local changed = false
  for _, id in ipairs(ids) do
    if (M.seen[id] or false) ~= val then
      M.seen[id] = val or nil
      changed = true
    end
  end
  if changed then
    save_seen()
    M.emit('trace')
    M.emit('refresh')
  end
end

function M.set_local_compiling(v)
  M.local_compiling = v
  M.emit('refresh')
end

return M
