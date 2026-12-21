-- What the AI did in its last turn, by concept (`aic turn`): a mark at the end of each touched concept's line, an
-- INFO diagnostic on each edit outside what was asked, and the decisions on a change: accept, put back, ask a
-- separate AI, see the diff. Never in the worker's way: nothing is sent or asked until you pick it.
local backend = require('aic.backend')
local config = require('aic.config')
local explore = require('aic.explore')
local state = require('aic.state')
local util = require('aic.util')

local api = vim.api
local M = {
  data = nil, -- the last turn, as read() leaves it (nil: nothing loaded shows it, or not known yet)
  words = '', -- for the statusline
}

local ns = api.nvim_create_namespace('aic_turn')
vim.diagnostic.config({ underline = false }, ns) -- (an edit can be a whole function)

-- An entry's place in what was asked. `unsure`: the turn has a scope, but aic can't tell; `none`: it has none.
local VERDICTS = { outside = { 1, 'AicTurnOutside', ' outside' }, unsure = { 2, 'AicTurnUnsure', " ? can't tell" },
  near = { 3, 'AicTurnNear', ' near' }, ['in'] = { 4, 'AicTurnIn', '' }, none = { 5, 'AicTurnNone', '' } }

-- `aic turn --json` decoded, with `list`: its concepts and uncovered code, outside ones first, each also with
-- name, verdict (of VERDICTS), turn and dir (the session it is of).
local function read(d)
  d.list = vim.list_extend(vim.list_extend({}, d.concepts or {}), d.uncovered or {})
  for i, x in ipairs(d.list) do
    x.name = x.key and x.key:match('[^/]+$') or x.unit
    x.verdict = VERDICTS[x.scope] and x.scope or d.scope and 'unsure' or 'none'
    x.turn, x.dir, x.at = d.turn, state.dir, VERDICTS[x.verdict][1] * 1e6 + i
  end
  table.sort(d.list, function(a, b)
    return a.at < b.at
  end)
  return d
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

-- Show the last turn in `buf`: the marks of a concept doc (by key: its lines may have moved since), or the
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
      by_key[x.doc == doc and x.key or 0] = x
    end
    by_key[0] = nil
    for _, n in ipairs(next(by_key) and explore.tree(api.nvim_buf_get_lines(buf, 0, -1, false)) or {}) do
      local x = by_key[n.key]
      if x then
        local v = VERDICTS[x.verdict]
        api.nvim_buf_set_extmark(buf, ns, n.line - 1, 0, { hl_mode = 'combine', invalidate = true, undo_restore = false,
          virt_text = { { ' ' .. counts(x) .. v[3], v[2] }, x.review == 'accepted' and { ' ✓', 'AicTurnDone' }
            or x.review == 'sent-back' and { ' ↩ sent back', 'AicTurnNone' } or nil } })
      end
    end
  elseif rel then
    local diags, seen, edited, line = {}, {}, false, nil
    for _, x in ipairs(list) do
      for _, e in ipairs(x.edits or {}) do
        local at = e.file == rel and ('%s:%s:%s'):format(e.event, e.start, e.unit)
        edited = edited or at ~= false
        if at and e.scope == 'outside' and not seen[at] then -- (one edit may be of several concepts)
          seen[at] = true
          line = line or explore.disk_map(buf, api.nvim_buf_get_name(buf), true)
          local last = api.nvim_buf_line_count(buf)
          local first = math.min(line(e.start), last)
          table.insert(diags, { lnum = first - 1, end_lnum = math.max(first, math.min(line(e['end']), last)) - 1, col = 0,
            severity = vim.diagnostic.severity.INFO, source = 'aic turn',
            message = ('outside what was asked: %s%s %s, by %s%s'):format(e.unit, e.deleted and ' (deleted)' or '',
              counts(e), table.concat(x.by or {}, ', '), x.review == 'sent-back' and ' (sent back)' or '') })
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
  local n = { outside = 0, unsure = 0 }
  for _, x in ipairs(d and d.list or {}) do
    n[x.verdict] = (n[x.verdict] or 0) + 1
  end
  if d and #d.list > 0 then
    M.words = ('%d concept%s'):format(#d.concepts, #d.concepts == 1 and '' or 's')
      .. (n.outside > 0 and (' · %d outside'):format(n.outside) or '')
      .. (n.unsure > 0 and (' · %d unsure'):format(n.unsure) or '')
  end
  for _, b in ipairs(api.nvim_list_bufs()) do
    M.draw(b)
  end
  require('aic.status').update()
end

---------------------------------------------------------------------------
-- following the worker

local soon, running, again, shown

-- What the trace has so far, as a string that changes with each prompt and each edit, and the files the AI
-- edited since the last prompt (a subagent's: all of its).
local function trace()
  local n, prompt, files = 0, '', {}
  local function add(events)
    for _, ev in ipairs(events) do
      if ev.kind == 'prompt' and not ev.midturn then
        prompt, files = ev.id, {}
      elseif ev.hunks then
        n = n + 1
        if ev.kind == 'tool' and ev.file then
          files[ev.file] = true
        end
      end
    end
  end
  add(state.events)
  for _, sub in pairs(state.subs) do
    for _, ev in ipairs(sub.events) do
      if ev.hunks and ev.file then
        n, files[ev.file] = n + 1, true
      end
    end
  end
  return prompt .. ':' .. n, files
end

-- Ask `aic turn`, one at a time, if there is something new and a buffer that would show it.
local function fetch()
  if running then
    again = true
    return
  end
  local now, files = trace()
  local wanted = state.dir and vim.iter(api.nvim_list_bufs()):any(function(b)
    local doc, rel = nil, nil
    if api.nvim_buf_is_loaded(b) then
      doc, rel = what(b)
    end
    return doc ~= nil or files[rel or 0] == true
  end)
  if not wanted or now:sub(1, 1) == ':' then
    shown = nil
    return M.data and set(nil)
  elseif now == shown then
    return
  end
  local dir = state.dir
  running, again, shown = true, false, now
  backend.run({ 'turn', '--json' }, state.root, function(ok, out)
    running = false
    local d = ok and util.decode(out)
    if state.dir ~= dir then
      again = true -- (of a session that is not shown any more)
    elseif type(d) == 'table' and d.turn then
      set(read(d))
    else
      shown = nil -- (asked again at the next change)
    end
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

-- Run `aic <cmd...> --turn N (--concept KEY --doc D | --unit ID) <more...>`, then cb(its output).
local function args_of(cmd, x, more)
  vim.list_extend(cmd, { '--turn', tostring(x.turn) })
  vim.list_extend(cmd, x.key and { '--concept=' .. x.key, '--doc', x.doc } or { '--unit=' .. x.unit })
  return vim.list_extend(cmd, more or {})
end
local function call(cmd, x, more, cb)
  if state.dir ~= x.dir then
    return util.notify('aic: that turn is another session\'s: nothing done', vim.log.levels.WARN)
  end
  backend.run(args_of(cmd, x, more), state.root, function(ok, out, err)
    if not ok then
      return util.notify(util.oneline(util.cli_err(out, err)), vim.log.levels.ERROR)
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

local function put_back(x)
  vim.ui.input({ prompt = ('aic: put back %s: why? '):format(x.name) }, function(why)
    if not why or vim.trim(why) == '' then
      return util.notify('aic: nothing sent (putting back needs a reason)')
    end
    call({ 'review', 'back' }, x, { seen(x), '--reason=' .. why, '--json' }, function(out)
      local r = util.decode(out)
      if type(r) ~= 'table' or type(r.receipt) ~= 'table' then
        return util.notify('aic review back: no prompt came back', vim.log.levels.ERROR)
      end
      require('aic.submit').preview(r, {}) -- (`:w` there sends it, queued)
    end)
  end)
end

local function ask(x)
  call({ 'ask', '--fork', '--json' }, x, { '--dry-run', '--', '?' }, function(out) -- (no model call: what asking would load)
    local d = util.decode(out) or {}
    local size = tonumber(d.context_tokens)
    if util.typing() then
      return util.notify('aic: not asked: you were typing; pick it again')
    end
    vim.ui.input({ prompt = ("aic: ask a separate AI with the worker's context about %s%s: "):format(x.name,
      d.new == false and ' (reuses it)' or size and (' (loads ~%dk tokens)'):format(math.max(1, math.floor(size / 1000 + 0.5)))
      or ' (loads its context)') }, function(q)
      if not q or vim.trim(q) == '' then
        return
      end
      require('aic.ask').run(args_of({ '--fork', '--json' }, x, { '--', q }), nil, q, 'aic: ' .. x.name .. ': ' .. q, {
        A = { 'accept', function() accept(x) end },
        B = { 'put back...', function() put_back(x) end },
        F = { 'ask more', function() ask(x) end },
      })
    end)
  end)
end

-- Every edit of `x` as it was made, with who made it, in this window.
local function show_diff(x)
  local lines = { ('%s, turn %s: %s'):format(x.key or x.unit, x.turn, counts(x)) }
  local done = {}
  for _, e in ipairs(x.edits) do
    local sub = e.agent and state.subs[e.agent]
    local ev = (sub and sub.by_id or not e.agent and state.by_id or {})[e.event]
    if not done[e.event] then
      done[e.event] = true
      local who = 'the worker'
      for _, a in pairs(e.agent and state.agents or {}) do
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
        table.insert(lines, "(not in aic's trace any more)")
      end
    end
  end
  require('aic.anchors').scratch(lines, 'diff')
end

-- What can be done with `x`: { title, run }.
local function decisions(x)
  local accepted = x.review == 'accepted'
  return {
    { title = ('%s %s (%s%s)'):format(accepted and 'Undo accepting' or 'Accept', x.name, counts(x), VERDICTS[x.verdict][3]),
      run = function() accept(x, accepted) end },
    { title = ('Put back %s... (asks the reason, then the preview)'):format(x.name), run = function() put_back(x) end },
    { title = ('Ask about this change to %s (separate AI)'):format(x.name), run = function() ask(x) end },
    { title = ('Show the diff of %s'):format(x.name), run = function() show_diff(x) end },
  }
end

-- The decisions on what the last turn changed on lines line1..line2 of `buf`: { { title, run }, ... }.
function M.actions(buf, line1, line2)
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
  return vim.iter(M.data.list):filter(hit):map(decisions):flatten():totable()
end

---------------------------------------------------------------------------
-- code actions (lsp.lua adds them to a concept doc's; a code file gets a server that has only these)

function M.code_actions(out, buf, line1, line2)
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
      math.max(r.start.line, r['end'].line - (r['end'].character == 0 and 1 or 0)) + 1))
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

-- What turn `n` (default: the last) did: pick a concept or code no concept has, go there, decide on it.
function M.pick(n)
  n = n and vim.trim(n) or ''
  backend.run({ 'turn', '--json', n ~= '' and n or 'last' }, state.root, function(ok, out, err)
    local d = ok and util.decode(out)
    if type(d) ~= 'table' or not d.turn then
      return util.notify(util.oneline(util.cli_err(out, err)), vim.log.levels.ERROR)
    end
    read(d)
    local notes = d.notes or {}
    if notes[1] then
      util.notify(util.oneline(('aic: %s%s'):format(#notes > 1 and ('(1 of %d notes, `aic turn` has them all) '):format(#notes)
        or '', notes[1])))
    end
    local title = ('aic: turn %d%s: %s'):format(d.turn, d.running and ' (running)' or '', util.oneline(d.prompt))
    if #d.list == 0 then
      return util.notify(title .. ': no edits to the code')
    end
    vim.ui.select(d.list, {
      prompt = title .. (d.scope and '' or ' (nothing was sent through aic to judge it by)'),
      format_item = function(x)
        return ('%s%s  %s%s, by %s%s'):format(counts(x), VERDICTS[x.verdict][3], x.key or x.unit,
          x.key and '' or x.test and ' (a test)' or x.new and ' (new, no concept yet)' or ' (no concept)',
          table.concat(x.by or {}, ', '), x.review ~= 'pending' and '  [' .. x.review .. ']' or '')
      end,
    }, function(x)
      if not x then
        return
      end
      go(x)
      vim.schedule(function()
        vim.ui.select(decisions(x), { prompt = 'aic: ' .. x.name, format_item = function(a) return a.title end },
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
