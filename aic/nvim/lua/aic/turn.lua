-- What the AI did in its last turn, and in earlier ones where that is still to be decided, by concept (`aic turn`), in
-- every live session of the project: a mark at the end of each touched concept's line, an INFO diagnostic on each edit outside what was asked, and the decisions on a
-- change: accept, put back, ask a separate AI, see the diff. Never in the worker's way: nothing is sent or asked
-- until you pick it.
local backend = require('aic.backend')
local config = require('aic.config')
local explore = require('aic.explore')
local state = require('aic.state')
local util = require('aic.util')

local api = vim.api
local M = {
  data = nil, -- those turns, as read() leaves them (nil: nothing loaded shows it, or not known yet)
  words = '', -- for the statusline
}

local ns = api.nvim_create_namespace('aic_turn')
vim.diagnostic.config({ underline = false }, ns) -- (an edit can be a whole function)

-- An entry's place in what was asked. `unsure`: the turn has a scope, but aic can't tell; `none`: it has none.
local VERDICTS = { outside = { 1, 'AicTurnOutside', ' outside' }, unsure = { 2, 'AicTurnUnsure', " ? can't tell" },
  near = { 3, 'AicTurnNear', ' near' }, ['in'] = { 4, 'AicTurnIn', '' }, none = { 5, 'AicTurnNone', '' } }

-- What tells the sessions of `turns` apart: session id -> { its title, a tag of at most 12 cells: whole words of the
-- title, else (two alike, none) the start of the id }. Empty when there is one.
local function names(turns)
  local out, same, alike, ended = {}, {}, {}, {}
  for _, d in ipairs(turns) do
    ended[d.session_id] = d.ended
    if not out[d.session_id] then
      local title = util.oneline(d.title or '')
      local tag = ''
      for w in title:gsub('^%[aic%]%s*', ''):gmatch('%S+') do
        local more = tag == '' and util.trunc(w, 12) or tag .. ' ' .. w
        if vim.fn.strdisplaywidth(more) > 12 then
          break
        end
        tag = more
      end
      out[d.session_id] = { title, tag }
      same[title], alike[tag] = (same[title] or 0) + 1, (alike[tag] or 0) + 1
    end
  end
  for sid, x in pairs(out) do
    local id = sid:sub(1, 8)
    x[2] = (x[2] == '' or alike[x[2]] > 1) and id or x[2]
    x[1] = (x[1] == '' and id or same[x[1]] > 1 and x[1] .. ' ' .. id or x[1]) .. (ended[sid] and ', ended' or '')
  end
  return vim.tbl_count(out) > 1 and out or {}
end

-- `turns` (of `aic turn --json --all`: every session's last one, and earlier ones with what is still to be decided)
-- with `list`: their concepts and uncovered code, outside ones first, each also with id (as reviews.json has it),
-- name, verdict (of VERDICTS), turn, last (of its session), sid (the session it is of), who (' [its title]' when
-- there are several, and its turn when that session has another entry of it) and tag (the same, shorter, for marks).
local function read(turns)
  local list, name, n = {}, names(turns), {}
  for _, d in ipairs(turns) do
    state.titles[d.session_id] = d.title or state.titles[d.session_id]
    for _, x in ipairs(vim.list_extend(vim.list_extend({}, d.concepts or {}), d.uncovered or {})) do
      x.id = x.key and ('concept:%s:%s'):format(x.doc, x.key) or 'unit:' .. x.unit
      x.name = x.key and x.key:match('[^/]+$') or x.unit
      x.verdict = VERDICTS[x.scope] and x.scope or d.scope and 'unsure' or 'none'
      x.turn, x.last, x.ended, x.sid = d.turn, d.last ~= false, d.ended, d.session_id
      table.insert(list, x)
      x.at = VERDICTS[x.verdict][1] * 1e6 + #list
      n[x.sid .. x.id] = (n[x.sid .. x.id] or 0) + 1
    end
  end
  for _, x in ipairs(list) do
    local who, nth = name[x.sid], n[x.sid .. x.id] > 1 and ' t' .. x.turn or ''
    x.who, x.tag = (who and ' [' .. who[1] .. ']' or '') .. nth, (who and ' [' .. who[2] .. ']' or '') .. nth
  end
  table.sort(list, function(a, b)
    return a.at < b.at
  end)
  return { turns = turns, list = list, names = name }
end

-- Its place in what was asked, in words, and whether the worker left it when asked to put it back.
local function verdict(x)
  return VERDICTS[x.verdict][3] .. (x.declined and ', put back declined' or '')
end

local function counts(x)
  return ('+%d -%d'):format(x.added or 0, x.removed or 0)
end

-- The concept doc `buf` is, or nil; else the project file it is, or nil.
local function what(buf)
  local file = api.nvim_buf_get_name(buf)
  if vim.bo[buf].buftype ~= '' or file == '' or not state.root then
    return nil, nil
  end
  local doc = file:sub(-4) == '.aic' and require('aic.doc').name_of(buf) or nil
  return doc, not doc and util.rel(state.root, file) or nil
end

---------------------------------------------------------------------------
-- showing it

-- Show the turns in `buf`: the marks of a concept doc (by key: its lines may have moved since), or the
-- diagnostics of a code file.
function M.draw(buf)
  if not api.nvim_buf_is_loaded(buf) then
    return
  end
  local doc, rel = what(buf)
  local list = M.data and M.data.list or {}
  if doc then
    api.nvim_buf_clear_namespace(buf, ns, 0, -1)
    local by_key = {}
    for _, x in ipairs(list) do
      if x.doc == doc and x.key then
        by_key[x.key] = by_key[x.key] or {}
        table.insert(by_key[x.key], x)
      end
    end
    for _, n in ipairs(next(by_key) and explore.tree(api.nvim_buf_get_lines(buf, 0, -1, false)) or {}) do
      local text = {}
      for _, x in ipairs(by_key[n.key] or {}) do -- (one per session and turn)
        local v = VERDICTS[x.verdict]
        vim.list_extend(text, { { ' ' .. counts(x) .. verdict(x) .. x.tag, v[2] }, x.review == 'accepted'
          and { ' ✓', 'AicTurnDone' } or x.review == 'sent-back' and { ' ↩ sent back', 'AicTurnNone' } or nil })
      end
      if #text > 0 then
        api.nvim_buf_set_extmark(buf, ns, n.line - 1, 0, { hl_mode = 'combine', invalidate = true, undo_restore = false,
          virt_text = text })
      end
    end
  elseif rel then
    local diags, seen, edited, line = {}, {}, false, nil
    for _, x in ipairs(list) do
      for _, e in ipairs(x.edits or {}) do
        local at = e.file == rel and ('%s:%s:%s:%s'):format(x.sid, e.event, e.start, e.unit)
        edited = edited or at ~= false
        if at and e.scope == 'outside' and not seen[at] then -- (one edit may be of several concepts)
          seen[at] = true
          line = line or explore.disk_map(buf, api.nvim_buf_get_name(buf), true)
          local last = api.nvim_buf_line_count(buf)
          local first = math.min(line(e.start), last)
          table.insert(diags, { lnum = first - 1, end_lnum = math.max(first, math.min(line(e['end']), last)) - 1, col = 0,
            severity = vim.diagnostic.severity.INFO, source = 'aic turn',
            message = ('outside what was asked: %s%s %s, by %s%s%s'):format(e.unit, e.deleted and ' (deleted)' or '',
              counts(e), table.concat(x.by or {}, ', '), x.tag, x.review == 'sent-back' and ' (sent back)' or '') })
        end
      end
    end
    if #diags > 0 or #vim.diagnostic.get(buf, { namespace = ns }) > 0 then
      vim.diagnostic.set(ns, buf, diags)
    end
    if edited and config.options.lsp then
      M.attach(buf)
    end
  end
end

local function set(d)
  M.data, M.words = d, ''
  local n, keys = { outside = 0, unsure = 0 }, {}
  for _, x in ipairs(d and d.list or {}) do
    n[x.verdict] = (n[x.verdict] or 0) + 1
    keys[x.key and x.id or 0] = true
  end
  keys[0] = nil
  local k = vim.tbl_count(keys)
  if d and #d.list > 0 then
    M.words = ('%d concept%s'):format(k, k == 1 and '' or 's')
      .. (n.outside > 0 and (' · %d outside'):format(n.outside) or '')
      .. (n.unsure > 0 and (' · %d unsure'):format(n.unsure) or '')
  end
  for _, b in ipairs(api.nvim_list_bufs()) do
    M.draw(b)
  end
  require('aic.status').update()
end

---------------------------------------------------------------------------
-- following the workers

local soon, running, again, shown
local gone = { sig = '', files = {} } -- the sessions that ended: what their traces were when last asked, and the files
-- where something of theirs is still to be decided

-- The sessions that ended in the last days, as a string that changes when there is another one.
local RECENT = 7 * 86400 -- (s: `aic turn --all` names no older ones)
local function ended()
  local sigs, live = {}, state.live_sessions(state.root)
  for sid, kind in vim.fs.dir(state.root .. '/.aic/sessions') do
    local at = kind == 'directory' and sid ~= state.sid and not vim.tbl_contains(live, sid)
      and util.disk_sig(state.root .. '/.aic/sessions/' .. sid .. '/trace.jsonl')
    if at and os.time() - at[1] < RECENT then
      table.insert(sigs, sid .. ':' .. at[1])
    end
  end
  table.sort(sigs)
  return table.concat(sigs, ' ')
end

-- What the traces of the live sessions have so far, as a string that changes with each prompt, each edit and each
-- decision ('': nothing was asked yet), and the files the AI edited (in any turn: it may be still to be decided).
local function trace()
  local sigs, all = {}, {}
  local sids = vim.tbl_filter(function(s) return s ~= state.sid end, state.live_sessions(state.root))
  for i, sid in ipairs(vim.list_extend({ state.sid or false }, sids)) do
    local t = sid and state.other(sid) or { events = {}, subs = {} }
    local n, prompt, files = 0, nil, {}
    for _, ev in ipairs(t.events) do
      if ev.kind == 'prompt' and not ev.midturn then
        prompt = ev.id
      elseif ev.hunks then
        n = n + 1
        if ev.kind == 'tool' and ev.file then
          files[ev.file] = true
        end
      end
    end
    for _, sub in pairs(t.subs) do
      for _, ev in ipairs(sub.events) do
        if ev.hunks and ev.file then
          n, files[ev.file] = n + 1, true
        end
      end
    end
    if prompt then
      local dir = state.root .. '/.aic/sessions/' .. sid
      table.insert(sigs, ('%s:%s:%d'):format(sid, prompt, n) .. (i == 1 and '' -- (the attached one's decisions: `force`)
        or vim.inspect({ util.disk_sig(dir .. '/scopes.json') or 0, util.disk_sig(dir .. '/reviews.json') or 0 })))
      all = vim.tbl_extend('force', all, files)
    end
  end
  return table.concat(sigs, ' '), all
end

-- Ask `aic turn`, one at a time, if there is something new and a buffer that would show it.
local function fetch()
  if running then
    again = true
    return
  end
  if not state.root then
    return
  end
  -- (an open concept doc shows what live sessions do, so somebody has to follow them; a code file alone starts
  -- nothing: the watcher compiles after a turn)
  if #state.live_sessions(state.root) > 0 and vim.iter(api.nvim_list_bufs()):any(function(b)
    return api.nvim_buf_is_loaded(b) and what(b) ~= nil
  end) then
    backend.ensure_watch(state.root)
  end
  local now, files = trace()
  local before = ended()
  now = now .. '|' .. before
  local wanted = now ~= '|' and vim.iter(api.nvim_list_bufs()):any(function(b)
    local doc, rel = nil, nil
    if api.nvim_buf_is_loaded(b) then
      doc, rel = what(b)
    end
    return doc ~= nil or rel ~= nil and (files[rel] or gone.files[rel] or gone.sig ~= before) or false
  end)
  if not wanted then
    shown = nil
    return M.data and set(nil)
  elseif now == shown then
    return
  end
  local dir = state.dir
  running, again, shown = true, false, now
  backend.run({ 'turn', '--json', '--all' }, state.root, function(ok, out)
    running = false
    local d = ok and util.decode(out)
    if state.dir ~= dir then
      again = true -- (of a session that is not shown any more)
    elseif type(d) == 'table' and d.turns then
      gone = { sig = before, files = {} }
      for _, t in ipairs(d.turns) do
        for _, x in ipairs(t.ended and vim.list_extend(vim.list_extend({}, t.concepts or {}), t.uncovered or {}) or {}) do
          for _, e in ipairs(x.edits or {}) do
            gone.files[e.file] = true
          end
        end
      end
      set(read(d.turns))
    end -- (failed: asked again at the next change)
    if again then
      soon()
    end
  end)
end

-- Something may have changed (`force`: something the trace does not tell: a decision, an index, a buffer).
function M.refresh(force)
  if force then
    shown = nil
  end
  soon = soon or util.throttle(300, fetch)
  soon()
end

function M.reset()
  set(nil)
  M.refresh(true)
end

-- `buf` was read (again).
function M.on_buf(buf)
  vim.schedule(function()
    if M.data then
      M.draw(buf)
    else
      M.refresh(true)
    end
  end)
end

---------------------------------------------------------------------------
-- decisions

-- Run `aic <cmd...> --session SID --turn N (--concept KEY --doc D | --unit ID) <more...>`, then cb(its output)
-- (it fails: failed(why), else a notice).
local function args_of(cmd, x, more)
  vim.list_extend(cmd, { '--session', x.sid, '--turn', tostring(x.turn) })
  vim.list_extend(cmd, x.key and { '--concept=' .. x.key, '--doc', x.doc } or { '--unit=' .. x.unit })
  return vim.list_extend(cmd, more or {})
end
local function call(cmd, x, more, cb, failed)
  backend.run(args_of(cmd, x, more), state.root, function(ok, out, err)
    if not ok then
      out = util.cli_err(out, err)
      return failed and failed((out:gsub('^aic: ', ''))) or not failed and util.notify(util.oneline(out), vim.log.levels.ERROR)
    end
    cb(out)
  end)
end

-- The last edit that was on screen: a later one stays pending.
local function seen(x)
  return '--seen=' .. x.edits[#x.edits].event
end

local function accept(x, undo)
  call({ 'review', 'accept' }, x, { undo and '--undo' or seen(x) }, function(out)
    util.notify(util.oneline(vim.trim(out)))
    M.refresh(true)
  end)
end

-- Accept every one of `list` (all in scope; `all`: every one that was listed), as it was on screen: what moved since is skipped.
local function accept_all(list, all)
  local turns, order, left = {}, {}, 0 -- (a call for each session's each turn)
  local done, declined = { accepted = {}, skipped = {} }, {} -- (declined: left out on purpose, not moved)
  for _, x in ipairs(all) do
    declined[x.key or x.unit] = x.declined
  end
  for _, x in ipairs(list) do
    local k = x.sid .. ' ' .. x.turn
    if not turns[k] then
      turns[k], left = { sid = x.sid, n = tostring(x.turn), seen = {} }, left + 1
      table.insert(order, turns[k])
    end
    turns[k].seen[x.id] = x.edits[#x.edits].event
  end
  for _, t in ipairs(order) do
    backend.run({ 'review', 'accept', '--in-scope', '--session', t.sid, '--turn', t.n,
      '--seen=' .. vim.json.encode(t.seen), '--json' }, state.root, function(ok, out, err)
        local r = ok and util.decode(out)
        if type(r) ~= 'table' then
          util.notify(util.oneline(util.cli_err(out, err)), vim.log.levels.ERROR)
        else
          vim.list_extend(done.accepted, r.accepted or {})
          vim.list_extend(done.skipped, vim.tbl_filter(function(name) return not declined[name] end, r.skipped or {}))
        end
        left = left - 1
        if left == 0 then
          if #done.accepted + #done.skipped > 0 then
            local skipped = #done.skipped > 0 and (', skipped %d (changed since you saw them): %s'):format(
              #done.skipped, table.concat(done.skipped, ', ')) or ''
            util.notify(util.oneline(('aic: accepted %d%s%s'):format(#done.accepted, skipped,
              #done.accepted > 0 and ' · accepted: ' .. table.concat(done.accepted, ', ') or '')))
          end
          M.refresh(true)
        end
      end)
  end
end

-- Those of `list` a bulk accept takes: still to be decided, and in what was asked (not one they asked to put back).
local function in_scope(list)
  return vim.tbl_filter(function(x) return x.verdict == 'in' and x.review == 'pending' and not x.declined end, list)
end

-- :Aic accept: accept what the marks show as in scope.
function M.accept()
  if not M.data then
    return util.notify('aic: nothing the AI did is shown here: :Aic turn lists it')
  end
  local list = in_scope(M.data.list)
  if #list == 0 then
    return util.notify('aic: nothing in scope is still to accept')
  end
  accept_all(list, M.data.list)
end

local function put_back(x)
  if x.ended then -- (only it has made these edits, and it is gone)
    return util.notify(util.oneline(('aic: %s can\'t be put back: %s made it, and that session has ended. Undo it yourself, or '
      .. 'ask another worker'):format(x.name, vim.trim(x.who ~= '' and x.who or 'a session'))), vim.log.levels.WARN)
  end
  vim.ui.input({ prompt = ('aic: put back %s%s: why? '):format(x.name, x.who) }, function(why)
    if not why or vim.trim(why) == '' then
      return util.notify('aic: nothing sent (putting back needs a reason)')
    end
    call({ 'review', 'back' }, x, { seen(x), '--reason=' .. why, '--json' }, function(out)
      local r = util.decode(out)
      if type(r) ~= 'table' or type(r.receipt) ~= 'table' then
        return util.notify('aic review back: no prompt came back', vim.log.levels.ERROR)
      end
      require('aic.submit').preview(r, { theirs = true }) -- (`:w` there sends it, queued)
    end)
  end)
end

-- Ask the copy of the worker about `x`. The question line opens at once (what is typed next is for it); what asking
-- loads takes aic a moment to say (no model call): it then shows over that line, in a float that takes no focus.
local function ask(x)
  local answered, float, failed
  call({ 'ask', '--fork', '--json' }, x, { '--dry-run', '--', '?' }, function(out)
    local d = util.decode(out) or {}
    local size = tonumber(d.context_tokens)
    local costs = d.new == false and 'reuses the copy made in this turn' or size and ('loads ~%dk tokens'):format(
      math.max(1, math.floor(size / 1000 + 0.5))) or 'loads its context'
    if answered then
      return answered == 'asked' and util.notify('aic: the question about ' .. x.name .. ': ' .. costs) or nil
    end
    float = util.hint(' ' .. costs .. ' ')
  end, function(why)
    failed = why
    if not answered then
      float = util.hint(' not possible: ' .. util.oneline(why) .. ' ')
    end
  end)
  vim.ui.input({ prompt = ("aic: ask a separate AI with the worker's context about %s%s: "):format(x.name, x.who) }, function(q)
    answered = q and vim.trim(q) ~= '' and 'asked' or 'dropped'
    if float then
      pcall(api.nvim_win_close, float, true)
    end
    if answered == 'dropped' then
      return
    elseif failed then
      return util.notify('aic: not asked: ' .. util.oneline(failed), vim.log.levels.ERROR)
    end
    require('aic.ask').run(args_of({ '--fork', '--json' }, x, { '--', q }), nil, q, 'aic: ' .. x.name .. ': ' .. q, {
      A = { 'accept', function() accept(x) end },
      B = { 'put back...', function() put_back(x) end },
      F = { 'ask more', function() ask(x) end },
    })
  end)
end

-- Every edit of `x` as it was made, with who made it, in this window.
local function show_diff(x)
  local lines = { ('%s%s, turn %s: %s'):format(x.key or x.unit, x.who, x.turn, counts(x)) }
  local done, src = {}, state.other(x.sid)
  for _, e in ipairs(x.edits) do
    local sub = e.agent and src.subs[e.agent]
    local ev = (sub and sub.by_id or not e.agent and src.by_id or {})[e.event]
    if not done[e.event] then
      done[e.event] = true
      local who = 'the worker'
      for _, a in pairs(e.agent and src.agents or {}) do
        who = type(a) == 'table' and a.agent == e.agent and ('%s: %s'):format(a.type or 'subagent', a.description or e.agent)
          or who
      end
      vim.list_extend(lines, { '', ('--- %s, now at line %s, by %s%s'):format(e.file, e.start, who,
        e.via and ' (seen after a Bash call)' or '') })
      for _, h in ipairs(ev and ev.hunks or {}) do
        table.insert(lines, ('@@ line %s @@'):format(h.start or '?'))
        vim.list_extend(lines, h.lines or {})
        if not (h.lines or {})[1] or (tonumber(h.count) or 0) > #h.lines then
          table.insert(lines, '(cut: the file has the rest)')
        end
      end
      if not ev then
        table.insert(lines, src.reading and '(still being read: ask again)' or "(not in aic's trace any more)")
      end
    end
  end
  require('aic.anchors').scratch(lines, 'diff')
end

-- What can be done with `x`: { title, run }.
local function decisions(x)
  local accepted = x.review == 'accepted'
  local name = x.name .. x.who
  return {
    { title = ('%s %s (%s%s)'):format(accepted and 'Undo accepting' or 'Accept', name, counts(x), verdict(x)),
      run = function() accept(x, accepted) end },
    { title = x.ended and ('No put back of %s: its session has ended'):format(name)
      or ('Put back %s... (asks the reason, then the preview)'):format(name), run = function() put_back(x) end },
    { title = ('Ask about this change to %s (separate AI)'):format(name), run = function() ask(x) end },
    { title = ('Show the diff of %s'):format(name), run = function() show_diff(x) end },
  }
end

-- What the turns changed on lines line1..line2 of `buf`: entries of M.data.list.
local function changes(buf, line1, line2)
  local doc, rel = what(buf)
  local hit
  if not (M.data and (doc or rel)) then
    return {}
  elseif doc then
    local lines, keys = api.nvim_buf_get_lines(buf, 0, -1, false), {}
    keys[(explore.node_at(lines, line1) or {}).key or 0] = true
    for _, n in ipairs(line2 > line1 and explore.tree(lines) or {}) do
      keys[n.line >= line1 and n.line <= line2 and n.key or 0] = true
    end
    hit = function(x) return x.doc == doc and keys[x.key] end
  else
    local line = explore.disk_map(buf, api.nvim_buf_get_name(buf))
    local a, b = line(line1), line(line2)
    hit = function(x)
      return vim.iter(x.edits):any(function(e) return e.file == rel and e.start <= b and a <= e['end'] end)
    end
  end
  return vim.tbl_filter(hit, M.data.list)
end

-- The decisions on them: { { title, run }, ... }.
function M.actions(buf, line1, line2)
  return vim.iter(changes(buf, line1, line2)):map(decisions):flatten():totable()
end

-- The session that made the change under the cursor, or nil.
function M.session_at_cursor()
  local line = api.nvim_win_get_cursor(0)[1]
  return (changes(0, line, line)[1] or {}).sid
end

---------------------------------------------------------------------------
-- code actions (lsp.lua adds them to a concept doc's; a code file gets a server that has only these)

-- `context`: the request's. Asked for by the human where there is nothing to decide, while there is elsewhere: it says
-- so, as an entry (else what they type next, to pick a decision, would go somewhere else).
function M.code_actions(out, buf, line1, line2, context)
  local n = M.data and #vim.tbl_filter(function(x) return x.review == 'pending' end, M.data.list) or 0
  if n > 0 and context and context.triggerKind == vim.lsp.protocol.CodeActionTriggerKind.Invoked and not context.only
    and #changes(buf, line1, line2) == 0 then
    local title = ('No AI change to decide on here (%d elsewhere: :Aic turn)'):format(n)
    table.insert(out, { title = title, command = { title = title, command = 'aic.review', arguments = { M.pick } } })
  end
  for _, a in ipairs(M.actions(buf, line1, line2)) do
    table.insert(out, { title = a.title, command = { title = a.title, command = 'aic.review', arguments = { a.run } } })
  end
  return out
end

local handlers = {
  initialize = function(_, reply)
    reply(nil, { capabilities = { positionEncoding = 'utf-8', codeActionProvider = true }, serverInfo = { name = 'aic' } })
  end,
  shutdown = function(_, reply)
    reply(nil, vim.NIL)
  end,
  ['textDocument/codeAction'] = function(p, reply)
    local r = p.range
    reply(nil, M.code_actions({}, vim.uri_to_bufnr(p.textDocument.uri), r.start.line + 1,
      math.max(r.start.line, r['end'].line - (r['end'].character == 0 and 1 or 0)) + 1, p.context))
  end,
}

-- Attach that server to code buffer `buf`. Without LspAttach: what listens to it (lsp-zero) would map a language
-- server's keys in a file that may have none.
function M.attach(buf)
  local function join(client)
    local ignored = vim.o.eventignore
    vim.opt.eventignore:append('LspAttach')
    pcall(vim.lsp.buf_attach_client, buf, client.id)
    vim.o.eventignore = ignored
  end
  local id = vim.lsp.start({ name = 'aic review', root_dir = state.root,
    cmd = function(d) return require('aic.lsp').server(d, handlers) end,
    commands = { ['aic.review'] = function(c) c.arguments[1]() end },
    on_init = function() -- (the buffers it was started for)
      for _, b in ipairs(api.nvim_list_bufs()) do
        M.draw(b)
      end
    end }, { attach = false })
  local client = id and vim.lsp.get_client_by_id(id)
  if client and client.initialized and not client.attached_buffers[buf] then
    join(client)
  end
end

---------------------------------------------------------------------------
-- :Aic turn

-- Go to `x`: its concept's line, or its code.
local function go(x)
  local view = require('aic.view')
  if x.key then
    view.open_code('.aic/docs/' .. x.doc .. '.aic', x.line)
    for _, n in ipairs(explore.tree(api.nvim_buf_get_lines(0, 0, -1, false))) do
      if n.key == x.key then
        api.nvim_win_set_cursor(0, { n.line, 0 })
      end
    end
    return
  end
  for _, e in ipairs(x.edits) do
    if util.exists(util.abs(state.root, e.file)) then
      return view.open_code(e.file, e.start)
    end
  end
end

-- What turn `n` of the attached session (default: every live session's last one, and what is still to be decided of
-- the ones before) did: pick a concept or code no concept has, go there, decide on it; or accept all that is in scope.
function M.pick(n)
  n = n and vim.trim(n) or ''
  local last, sid = n == '' or n == 'last', state.sid
  backend.run(last and { 'turn', '--json', '--all' } or { 'turn', '--json', n }, state.root, function(ok, out, err)
    local d = ok and util.decode(out)
    if type(d) ~= 'table' or not (last and d.turns or d.turn) then
      return util.notify(util.oneline(util.cli_err(out, err)), vim.log.levels.ERROR)
    elseif not last then
      d.session_id = d.session_id or sid
    end
    local turns = last and d.turns or { d }
    if #turns == 0 then
      return util.notify('aic: no session that runs here has done a turn yet')
    end
    if util.typing() then -- (it would go to the menu)
      return util.notify('aic: you were typing: :Aic turn again')
    end
    local data, told = read(turns), {}
    local list = data.list
    local notes = vim.iter(turns):map(function(t) return t.notes or {} end):flatten():filter(function(l)
      local new = not told[l] -- (two turns may have the same)
      told[l] = true
      return new
    end):totable()
    for i, l in ipairs(notes) do -- (what is not listed here at all, first)
      if l:find('undecided changes', 1, true) then
        table.insert(notes, 1, table.remove(notes, i))
      end
    end
    if notes[1] then
      util.notify(util.oneline(('aic: %s%s'):format(#notes > 1 and ('(1 of %d notes, `aic turn` has them all) '):format(#notes)
        or '', notes[1])))
    end
    local lasts = vim.tbl_filter(function(t) return t.last ~= false end, turns)
    local before = #vim.tbl_filter(function(x) return not x.last end, list)
    local title = 'aic: ' .. table.concat(vim.tbl_map(function(t)
      local name = data.names[t.session_id]
      return ('turn %d%s%s'):format(t.turn, t.running and ' (running)' or '', name and ' of [' .. name[2] .. ']'
        or ': ' .. util.oneline(t.prompt))
    end, lasts), ', ') .. (before > 0 and (', and %d from before'):format(before) or '')
    if #list == 0 then
      return util.notify(title .. ': no edits to the code')
    end
    local all = in_scope(list)
    local judged = vim.iter(turns):any(function(t) return t.scope end)
    vim.ui.select(#all > 1 and vim.list_extend({ { all = all } }, list) or list, {
      prompt = title .. (judged and '' or ' (nothing was sent through aic to judge it by)'),
      format_item = function(x)
        if x.all then
          return ('Accept all %d in scope'):format(#x.all)
        end
        return ('%s%s  %s%s, by %s%s%s%s'):format(counts(x), verdict(x), x.key or x.unit,
          x.key and '' or x.test and ' (a test)' or x.new and ' (new, no concept yet)' or ' (no concept)',
          table.concat(x.by or {}, ', '), data.names[x.sid] and ' [' .. data.names[x.sid][1] .. ']' or '',
          x.last and '' or ', turn ' .. x.turn, x.review ~= 'pending' and '  [' .. x.review .. ']' or '')
      end,
    }, function(x)
      if not x then
        return
      elseif x.all then
        return accept_all(x.all, list)
      end
      go(x)
      vim.schedule(function()
        vim.ui.select(decisions(x), { prompt = 'aic: ' .. x.name .. x.who, format_item = function(a) return a.title end },
          function(a)
            if a then
              a.run()
            end
          end)
      end)
    end)
  end)
end

return M
