-- :Aic fix: the compiler proposes edits to the current doc that fix its
-- diagnostics (`aic fix`). A float lists them: <Space> picks (fixes that touch
-- the same text act like radio buttons: picking one unpicks the others), <Tab>
-- shows the edits, <CR> applies the picked ones to the doc buffer in one undo
-- step. Nothing is saved: review, then :w (or u). An applied fix stays marked
-- applied, even when undone (it is never applied twice): :Aic fix asks again.
-- :Aic expand shows its proposal (a concept's children, `aic expand`) in the
-- same float; :Aic expand! inserts it without one.
local backend = require('aic.backend')
local state = require('aic.state')
local util = require('aic.util')

local api = vim.api
local M = {
  last = nil, -- the last proposal shown
  by_doc = {}, -- doc -> its last proposal (reopened by :Aic fix!)
  expanding = {}, -- "doc\0key" -> true: an expand of that concept is running
}
local ns = api.nvim_create_namespace('aic-fix')

local MARKER = '^%s*<!%-%-%s*aic:.-%-%->%s*$'

-- The doc's text as its buffer (or file) has it now, plus its lines.
local function doc_text(name)
  local doc = require('aic.doc')
  local b = doc.bufnr(name)
  local lines = b and api.nvim_buf_get_lines(b, 0, -1, false) or vim.tbl_map(function(l)
    return (l:gsub('\r$', '')) -- (a CRLF file, as its buffer will show it)
  end, util.read_lines(doc.path(name)) or {})
  return table.concat(lines, '\n') .. '\n', lines
end

-- 1-based line of 0-based byte offset `off` in `text`.
local function line_of(text, off)
  local _, n = text:sub(1, off):gsub('\n', '')
  return n + 1
end

-- Where fix `f`'s edits are in `text` now: { s, e (0-based bytes, end
-- exclusive), new, line }, or nil + why it can't be applied.
local function locate(f, text, lines)
  local protect = (lines[1] or ''):match(MARKER) and #lines[1] or -1
  local out = {}
  for _, e in ipairs(f.edits) do
    local s = text:find(e.old, 1, true)
    if not s then
      return nil, 'stale: its text is no longer in the doc'
    elseif text:find(e.old, s + 1, true) then
      return nil, 'stale: its text now occurs more than once'
    elseif s - 1 <= protect then
      return nil, 'it changes the aic marker line'
    end
    -- (an old text that starts with a line break, as expand's do, is about the line after it)
    local line = line_of(text, s - 1) + (e.old:sub(1, 1) == '\n' and 1 or 0)
    table.insert(out, { s = s - 1, e = s - 1 + #e.old, new = e.new, line = line })
  end
  return out
end

-- Every edit's new text is in `text` already, around the text it replaces:
-- an applied insertion (or a new text that contains the old) still finds its
-- old text, and must not be applied twice.
local function in_doc(f, ranges, text)
  for i, e in ipairs(f.edits) do
    local r, found, from = ranges[i], false, 1
    while #e.new > #e.old and not found do
      local p = text:find(e.new, from, true)
      if not p then
        break
      end
      found = p - 1 <= r.s and p - 1 + #e.new >= r.e
      from = p + 1
    end
    if not found then
      return false
    end
  end
  return true
end

-- `text` with the (non-overlapping) byte ranges `edits` replaced.
local function splice(text, edits)
  table.sort(edits, function(x, y)
    return x.s > y.s
  end)
  for _, e in ipairs(edits) do
    text = text:sub(1, e.s) .. e.new .. text:sub(e.e + 1)
  end
  return text
end

---------------------------------------------------------------------------
-- the float

-- What can't be picked: applied, stale, already in the doc, or an
-- alternative of an applied fix. f.ranges = where its edits are now.
local function refresh_stale(entry)
  local text, lines = doc_text(entry.doc)
  for _, f in ipairs(entry.fixes) do
    f.stale, f.ranges = nil, nil
    if not f.applied then
      local ranges, why = locate(f, text, lines)
      if ranges and in_doc(f, ranges, text) then
        why = 'its text is already in the doc'
      end
      for _, id in ipairs(f.conflicts or {}) do
        if not why and (entry.fixes[id] or {}).applied then
          why = ('its alternative %d is applied'):format(id)
        end
      end
      f.stale, f.ranges = why, ranges
      if why then
        f.picked = false
      end
    end
  end
end

local function oneline(s)
  return (tostring(s or ''):gsub('%s+', ' '))
end

-- An edit's text as lines: without the line breaks around whole lines (expand's edits have them).
local function shown(t)
  return (t:gsub('^\n', ''):gsub('\n$', ''))
end

function M.render(entry)
  local buf = entry.buf
  if not (buf and api.nvim_buf_is_valid(buf)) then
    return
  end
  refresh_stale(entry)
  local lines, marks, at = {}, {}, {}
  local function add(s, group, s_col, e_col)
    table.insert(lines, s)
    if group then
      table.insert(marks, { #lines - 1, group, s_col, e_col })
    end
  end
  for _, f in ipairs(entry.fixes) do
    local box = f.applied and '(✓)' or f.picked and '(•)' or '( )'
    local where = 'doc:' .. ((f.ranges or f.edits)[1] or {}).line
    local note = f.applied and '  applied' or f.stale and ('  ' .. f.stale)
      or (#(f.conflicts or {}) > 0 and ('  overlaps ' .. table.concat(f.conflicts, ', ')) or '')
    at[#lines + 1] = f
    add(('%s %d. %s  %s%s'):format(box, f.id, oneline(f.title), where, note),
      (f.applied or f.stale) and 'Comment' or f.picked and 'Title' or nil)
    if f.picked then
      table.insert(marks, { #lines - 1, 'Special', 0, #box })
    end
    local first = #lines + 1
    if f.message then
      add(('      [%s] %s'):format(f.kind or '?', oneline(f.message)), 'Comment')
    end
    if f.why ~= nil and f.why ~= '' then
      add('      why: ' .. oneline(f.why), 'Comment')
    end
    if entry.open[f.id] then
      for i, e in ipairs(f.edits) do
        add(('      @@ line %d'):format(((f.ranges or f.edits)[i] or e).line), 'Identifier')
        for _, l in ipairs(vim.split(shown(e.old), '\n', { plain = true })) do
          add('      - ' .. l, 'Removed')
        end
        for _, l in ipairs(vim.split(shown(e.new), '\n', { plain = true })) do
          add('      + ' .. l, 'Added')
        end
      end
    end
    for i = first, #lines do
      at[i] = f
    end
  end
  if #entry.fixes == 0 then
    add(entry.expand and 'No children proposed.' or 'No fixes proposed.', 'Comment')
  end
  if #(entry.rejected or {}) + #(entry.skipped or {}) > 0 then
    add('')
  end
  for _, r in ipairs(entry.rejected or {}) do
    add(('✗ unusable: %s (%s)'):format(oneline(r.title), oneline(r.reason)), 'Comment')
  end
  for _, s in ipairs(entry.skipped or {}) do
    add(('– not a doc fix: #%s %s — %s'):format(s.item or '?', oneline(s.message), oneline(s.reason)), 'Comment')
  end
  add('')
  if entry.cached_at then
    add(('The proposal from %s, no model call (:Aic expand --fresh asks again).'):format(
      os.date('%H:%M', math.floor(tonumber(entry.cached_at) or 0))), 'Comment')
  end
  add(entry.expand and '<CR> insert them · <Tab> show the lines · q close (nothing changes)'
    or '<Space> pick · <Tab> show edits · a pick all/none · <CR> apply picked · q close', 'Comment')
  entry.at = at
  util.set_lines(buf, lines)
  api.nvim_buf_clear_namespace(buf, ns, 0, -1)
  for _, m in ipairs(marks) do
    api.nvim_buf_set_extmark(buf, ns, m[1], m[3] or 0, { end_col = m[4] or #lines[m[1] + 1], hl_group = m[2] })
  end
end

local function fix_at_cursor(entry)
  return entry.at and entry.at[api.nvim_win_get_cursor(0)[1]]
end

-- Keep the cursor on fix `f`'s first line after a re-render.
local function cursor_to(entry, f)
  for l = 1, api.nvim_buf_line_count(entry.buf) do
    if entry.at[l] == f then
      pcall(api.nvim_win_set_cursor, 0, { l, 0 })
      return
    end
  end
end

-- Pick/unpick `f`. Fixes that change the same text are alternatives: picking
-- one unpicks the others (radio buttons).
local function toggle(entry, f)
  if f.applied or f.stale then
    util.notify(('aic: fix %d: %s'):format(f.id, f.applied and 'already applied' or f.stale))
    return
  end
  f.picked = not f.picked
  if f.picked then
    for _, id in ipairs(f.conflicts or {}) do
      local g = entry.fixes[id]
      if g and g.picked then
        g.picked = false
        util.notify(('aic: fix %d unpicked (it changes the same text as %d)'):format(id, f.id))
      end
    end
  end
end

local function pick_all(entry)
  local any = false
  for _, f in ipairs(entry.fixes) do
    any = any or f.picked
  end
  for _, f in ipairs(entry.fixes) do
    f.picked = false
  end
  if any then
    return
  end
  for _, f in ipairs(entry.fixes) do
    if not (f.applied or f.stale) then
      local free = true
      for _, id in ipairs(f.conflicts or {}) do
        free = free and not (entry.fixes[id] or {}).picked
      end
      f.picked = free
    end
  end
end

-- Apply the picked fixes to the doc buffer: all or none, one undo step.
function M.apply(entry)
  refresh_stale(entry) -- (unpicks what can't be applied any more)
  local picked = vim.tbl_filter(function(f)
    return f.picked and not f.applied
  end, entry.fixes)
  if #picked == 0 then
    util.notify('aic: pick fixes with <Space> first')
    return M.render(entry)
  end
  local doc = require('aic.doc')
  local b = doc.get_buf(entry.doc)
  if not b then
    return
  end
  local text, lines = doc_text(entry.doc)
  local edits = {}
  for _, f in ipairs(picked) do
    local ranges, why = locate(f, text, lines)
    if not ranges then
      util.notify(('aic: fix %d: %s; nothing applied'):format(f.id, why), vim.log.levels.WARN)
      return M.render(entry)
    end
    vim.list_extend(edits, ranges)
  end
  table.sort(edits, function(x, y)
    return x.s < y.s
  end)
  for i = 2, #edits do
    if edits[i - 1].e > edits[i].s then
      util.notify('aic: two picked fixes change the same text; pick one', vim.log.levels.WARN)
      return
    end
  end
  local new = splice(text, edits)
  if not (lines[1] or ''):match(MARKER) and new:match('^[^\n]*'):match(MARKER) then
    util.notify('aic: these fixes would add an aic marker line; nothing applied', vim.log.levels.WARN)
    return
  end
  if not vim.bo[b].modifiable then
    util.notify('aic: ' .. entry.doc .. ' is not modifiable', vim.log.levels.WARN)
    return
  end
  -- one set_lines over the changed lines only: one undo step, and marks
  -- (diagnostics, signs) outside them stay where they are
  local new_lines = vim.split((new:gsub('\n$', '')), '\n', { plain = true })
  local p, q = 0, 0
  while p < #lines and p < #new_lines and lines[p + 1] == new_lines[p + 1] do
    p = p + 1
  end
  while q < #lines - p and q < #new_lines - p and lines[#lines - q] == new_lines[#new_lines - q] do
    q = q + 1
  end
  local items = {}
  for _, f in ipairs(picked) do
    table.insert(items, f.item)
  end
  if p == #lines - q and p == #new_lines - q then
    util.notify('aic: the picked fixes change no lines; nothing applied')
    return
  end
  doc.resolve_items(entry.doc, entry.compiled_at, items) -- (before the change: the rest keep following their lines)
  local ok, err = pcall(api.nvim_buf_call, b, function()
    vim.cmd('let &g:undolevels = &g:undolevels') -- its own undo step, never joined to an earlier API change
    api.nvim_buf_set_lines(b, p, #lines - q, false, vim.list_slice(new_lines, p + 1, #new_lines - q))
  end)
  if not ok then
    doc.resolve_items(entry.doc, entry.compiled_at, items, true)
    util.notify('aic: applying failed: ' .. tostring(err), vim.log.levels.ERROR)
    return
  end
  for _, f in ipairs(picked) do
    f.applied, f.picked = true, false
  end
  if entry.win and api.nvim_win_is_valid(entry.win) then
    api.nvim_win_close(entry.win, true)
  end
  if not entry.quick then -- (quick: inserted where it belongs; the cursor stays where the human is)
    local win = require('aic.view').show_buf(b)
    if win and api.nvim_win_get_buf(win) == b then
      pcall(api.nvim_win_set_cursor, win, { math.min(p + 1, api.nvim_buf_line_count(b)), 0 })
    end
  end
  if entry.expand then
    local n = #new_lines - #lines
    return util.notify(('aic: %s: %d line%s inserted in %s%s (unsaved: :w compiles; u undoes them)'):format(
      entry.expand, n, n == 1 and '' or 's', entry.doc, entry.cached_at and ', from the last proposal' or ''))
  end
  util.notify(('aic: applied %d fix%s to %s (unsaved; u undoes them all)'):format(
    #picked, #picked == 1 and '' or 'es', entry.doc))
end

function M.show(entry)
  local title = entry.expand and (' aic expand: %s '):format(entry.expand) or (' aic fix: ' .. entry.doc .. ' ')
  local buf, win = util.float({ '' }, { title = title, width = 100, height = 24 })
  vim.bo[buf].modifiable = false
  vim.wo[win].cursorline = true
  entry.buf, entry.win = buf, win
  local function on(key, fn, desc)
    vim.keymap.set('n', key, function()
      if not entry.fixes then
        util.notify('aic: no fixes yet')
        return
      end
      fn()
    end, { buffer = buf, nowait = true, desc = 'aic: ' .. desc })
  end
  local function pick()
    local f = fix_at_cursor(entry)
    if f then
      toggle(entry, f)
      M.render(entry)
      cursor_to(entry, f)
    end
  end
  on('<Space>', pick, 'pick fix')
  on('x', pick, 'pick fix')
  on('<Tab>', function()
    local f = fix_at_cursor(entry)
    if f then
      entry.open[f.id] = not entry.open[f.id]
      M.render(entry)
      cursor_to(entry, f)
    end
  end, 'show edits')
  on('a', function()
    pick_all(entry)
    M.render(entry)
  end, 'pick all/none')
  on('<CR>', function()
    M.apply(entry)
  end, 'apply picked fixes')
  if entry.fixes then
    M.render(entry)
  else
    util.set_lines(buf, { '_asking the compiler for fixes to ' .. entry.doc .. '…_' })
  end
end

-- Proposal `res` (`aic fix --json` / fixes.<doc>.json) into `entry`.
local function fill(entry, res)
  entry.doc = res.doc or entry.doc
  entry.compiled_at = res.compiled_at
  entry.created_at = res.created_at
  entry.rejected = res.rejected or {}
  entry.skipped = res.skipped or {}
  entry.fixes = res.fixes or {}
  entry.open = entry.open or {}
  entry.cached_at = res.cached_at ~= vim.NIL and res.cached_at or nil
  return entry
end

-- :Aic fix [range]: ask for fixes to the current doc (range: only the items
-- about those lines). The doc's unsaved text is what the compiler sees.
function M.start(o)
  o = o or {}
  local doc = require('aic.doc')
  local name = doc.current()
  if not util.exists(doc.path(name)) then
    util.notify('aic: no doc ' .. name, vim.log.levels.WARN)
    return
  end
  local args = { 'fix', '--doc', name, '--json' }
  if o.range and o.range > 0 then
    if doc.name_of(api.nvim_get_current_buf()) ~= name then
      util.notify('aic: a range must be lines of a doc', vim.log.levels.WARN)
      return
    end
    vim.list_extend(args, { '--from', tostring(o.line1), '--to', tostring(o.line2) })
  end
  local tmp
  if doc.bufnr(name) then
    tmp = vim.fn.tempname() .. '.md'
    util.write_file(tmp, (doc_text(name)))
    vim.list_extend(args, { '--content-file', tmp })
  end
  local entry = { doc = name, open = {} }
  M.show(entry)
  backend.run(args, state.root, function(ok, out, err, code)
    if tmp then
      os.remove(tmp)
    end
    state.refresh()
    local res = ok and util.decode(out)
    if type(res) ~= 'table' then
      local msg = ('aic fix failed (%s): %s'):format(code, vim.trim(err ~= '' and err or out))
      if api.nvim_buf_is_valid(entry.buf) then
        util.set_lines(entry.buf, util.split(msg))
      else
        util.notify(util.oneline(msg), vim.log.levels.ERROR)
      end
      return
    end
    M.last = fill(entry, res)
    M.by_doc[entry.doc] = entry
    if api.nvim_buf_is_valid(entry.buf) then
      M.render(entry)
    else
      util.notify(('aic: %d fix%s for %s ready: :Aic fix! shows them'):format(
        #entry.fixes, #entry.fixes == 1 and '' or 'es', entry.doc))
    end
  end)
end

-- :Aic fix!: the current doc's last proposal again (what was applied stays marked).
function M.reopen()
  local name = require('aic.doc').current()
  local entry = M.by_doc[name]
  if not (entry and entry.fixes) then
    local res = state.dir and util.read_json(state.dir .. '/fixes.' .. name .. '.json')
    if type(res) ~= 'table' then
      util.notify('aic: no fixes proposed for ' .. name .. ' yet (:Aic fix asks for them)')
      return
    end
    entry = fill({ doc = name }, res)
    M.by_doc[name] = entry
  end
  M.last = entry
  M.show(entry)
end

---------------------------------------------------------------------------
-- :Aic expand

local function typing()
  local m = api.nvim_get_mode().mode:sub(1, 1)
  return m == 'i' or m == 'R' or m == 'c'
end

-- The concept to expand: (root, doc, key) or nil + why. The named one (in the doc shown, or the only
-- concept doc), else the one on the cursor line of a concept doc, which must be in the index and saved.
local function target(name)
  local explore = require('aic.explore')
  local c = explore.here()
  if not c.root then
    return nil, 'no .aic/ here or above (:Aic initializes one)'
  end
  if name ~= '' then
    local doc = explore.pick_doc(c)
    if not doc then
      return nil, 'which concept doc? open it, then :Aic expand ' .. name
    end
    return c.root, doc, name
  end
  if not c.doc then
    return nil, 'not in a concept doc: put the cursor on a concept there, or name one (:Aic expand NAME)'
  end
  local lines = api.nvim_buf_get_lines(c.buf, 0, -1, false)
  local n = explore.node_at(lines, c.lnum)
  if not n then
    return nil, 'no concept on this line'
  elseif not explore.indexed(c.root, c.doc, n.key) then
    return nil, ('%s is not in the index yet: :w first (it compiles), then expand'):format(n.key)
  end
  local saved = vim.tbl_map(function(l)
    return (l:gsub('\r$', ''))
  end, util.read_lines(api.nvim_buf_get_name(c.buf)) or {})
  for _, m in ipairs(explore.tree(saved)) do
    if m.key == n.key and vim.trim(saved[m.line]) == vim.trim(lines[n.line]) then
      return c.root, c.doc, n.key
    end
  end
  return nil, ('%s changed since it was saved: :w first (it compiles), then expand'):format(n.key)
end

-- :Aic expand[!] [--fresh] [CONCEPT], <prefix>x / <prefix>X (o.quick): the model proposes the concept's
-- children from its code (`aic expand`, async, its progress in the statusline). The proposal opens in the
-- fix float (<CR> inserts the lines under the concept, one undo step, unsaved); quick: inserted at once,
-- unless the lines it goes under changed meanwhile (then the float), the doc is not open or you are typing
-- (then a notice). A proposal still holding for the concept's line and code comes from the cache with no
-- model call; --fresh asks again. o = { args, quick }
function M.expand(o)
  o = o or {}
  local fresh, words = false, {}
  for w in (o.args or ''):gmatch('%S+') do
    if w == '--fresh' then
      fresh = true
    else
      table.insert(words, w)
    end
  end
  local root, doc, key = target(table.concat(words, ' '))
  if not root then
    return util.notify('aic: ' .. doc, vim.log.levels.WARN) -- (short: never cut, as oneline would)
  end
  if state.root ~= root then -- (the concept doc's project, as everything after this reads it)
    return state.activate(root, function()
      if state.root == root then
        M.expand(o)
      end
    end)
  end
  local id = doc .. '\0' .. key
  if M.expanding[id] then
    return util.notify(('aic: an expand of %s is already running: its proposal comes when it is done'):format(key))
  end
  M.expanding[id] = true
  local live = require('aic.live')
  if live.root ~= root then
    live.start(root)
  end
  local args = { 'expand', '--json', '-q', '--doc=' .. doc }
  if fresh then
    table.insert(args, '--fresh')
  end
  vim.list_extend(args, { '--', key })
  backend.run(args, root, function(ok, out, err)
    M.expanding[id] = nil
    local res = ok and util.decode(out)
    if type(res) ~= 'table' then
      local msg = vim.trim(err ~= '' and err or out):gsub('^aic: ', ''):gsub('%s*\n%s*', ' · ')
      return util.notify('aic: ' .. (msg ~= '' and msg or 'aic expand failed'), vim.log.levels.WARN)
    end
    key = type(res.concept) == 'string' and res.concept or key
    local entry = fill({ doc = doc, open = {}, expand = key }, res)
    if #entry.fixes == 0 then
      local why = (entry.rejected[1] or {}).reason
      return util.notify(('aic: %s: no children proposed%s'):format(key, why and (' (' .. why .. ')') or ''))
    end
    entry.fixes[1].picked = true -- (one proposal: <CR> inserts it)
    M.last = entry
    local again = (':Aic expand%s %s'):format(o.quick and '!' or '', key)
    if typing() then
      return util.notify(('aic: the children of %s are ready, but you are typing: %s %s them (no model call)'):format(
        key, again, o.quick and 'inserts' or 'shows'))
    end
    if not o.quick then
      return M.show(entry)
    end
    if not require('aic.doc').bufnr(doc) then
      return util.notify(('aic: the children of %s are ready, but %s is not open: %s inserts them (no model call)')
        :format(key, doc, again))
    end
    refresh_stale(entry)
    if entry.fixes[1].stale then
      util.notify(('aic: %s: not inserted, %s'):format(key, entry.fixes[1].stale), vim.log.levels.WARN)
      return M.show(entry)
    end
    entry.quick = true
    M.apply(entry)
  end)
end

return M
