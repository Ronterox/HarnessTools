-- Submit through a prompt template: pick a template, answer its input, edit
-- the rendered prompt in a preview buffer (`aic://preview`, current window)
-- and `:w` to send exactly that. Leaving the preview sends nothing.
local backend = require('aic.backend')
local state = require('aic.state')
local util = require('aic.util')

local api = vim.api
local M = {
  last_prompt = {}, -- doc -> template last sent for it (this nvim session)
  last_build = nil, -- the build template last used (this nvim session)
  buf = nil, -- the preview buffer
}

local ns = api.nvim_create_namespace('aic_preview')
local MAX_HEADER = 300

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

local function mark(buf, ctx)
  if not api.nvim_buf_is_valid(buf) then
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
    virt_lines = { { { ('── pasted below (%s)%s · :w sends · leave to cancel ──'):format(ctx.now and 'send now' or 'queued',
      tests), 'Comment' } } },
  })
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

local function send(buf, ctx)
  if ctx.sending then
    util.notify('aic: already sending this prompt')
    return
  end
  local lines = api.nvim_buf_get_lines(buf, 0, -1, false)
  local header = lines[1] or ''
  local problems = header_problems(header)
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
  ctx.sending = true
  -- (on stdin: no file between here and the CLI that anything else could swap)
  local rendered = vim.json.encode({
    header = header,
    body = table.concat(vim.list_slice(lines, 2), '\n'),
    receipt = ctx.receipt,
  })
  local args = { 'submit', '--rendered', '-' }
  if ctx.now then
    table.insert(args, '--now')
  end
  backend.run(args, state.root, function(ok, out, err, code)
    ctx.sending = false
    out, err = vim.trim(out), vim.trim(err)
    if not ok then -- the preview stays (if still open): fix it and :w again
      util.notify(util.oneline(('aic submit failed (%s): %s'):format(code, err ~= '' and err or out)), vim.log.levels.ERROR)
      return
    end
    util.notify(util.oneline(out ~= '' and out or 'aic submit: ok'))
    M.last_prompt[ctx.receipt.doc] = ctx.receipt.prompt
    ctx.sent = true
    if api.nvim_buf_is_valid(buf) then
      if api.nvim_get_current_buf() == buf and ctx.back and api.nvim_buf_is_valid(ctx.back) then
        api.nvim_win_set_buf(0, ctx.back)
      end
      pcall(api.nvim_buf_delete, buf, { force = true })
    end
    state.refresh()
    state.resolve() -- (a write grant shows in the statusline)
    backend.ensure_watch(state.root) -- (it recompiles the concept docs when the worker's turn ends)
  end, nil, rendered)
end

-- <C-t> in the preview: swap {{tests}}'s sentence for the other one where it still reads as rendered (the
-- rest of the preview, edited or not, stays); the receipt then says which went out.
local function toggle_tests(buf, ctx)
  local from, to = ctx.forms.on, ctx.forms.off
  if not ctx.receipt.tests then
    from, to = to, from
  end
  for i, l in ipairs(api.nvim_buf_get_lines(buf, 0, -1, false)) do
    local a, b = l:find(from, 1, true)
    if a then
      api.nvim_buf_set_lines(buf, i - 1, i, false, { l:sub(1, a - 1) .. to .. l:sub(b + 1) })
      ctx.receipt.tests = not ctx.receipt.tests
      return mark(buf, ctx)
    end
  end
  util.notify(('aic: "%s" is not in the preview any more (edited?): nothing toggled'):format(from),
    vim.log.levels.WARN)
end

-- Show rendered prompt `r` ({header, body, receipt[, tests_forms]}) for editing in the
-- current window. ctx = { now = bool }.
function M.preview(r, ctx)
  if M.buf and api.nvim_buf_is_valid(M.buf) then
    pcall(api.nvim_buf_delete, M.buf, { force = true })
  end
  ctx = vim.tbl_extend('force', ctx or {}, { receipt = r.receipt,
    forms = type(r.tests_forms) == 'table' and type(r.receipt.tests) == 'boolean' and r.tests_forms or nil })
  local view = require('aic.view')
  local b = api.nvim_create_buf(false, true)
  M.buf = b
  pcall(api.nvim_buf_set_name, b, 'aic://preview')
  vim.bo[b].buftype = 'acwrite' -- :w runs BufWriteCmd: send
  vim.bo[b].bufhidden = 'wipe' -- leaving it cancels
  vim.bo[b].swapfile = false
  vim.bo[b].filetype = 'markdown'
  local lines = { r.header or '' }
  vim.list_extend(lines, util.split(r.body or ''))
  api.nvim_buf_set_lines(b, 0, -1, false, lines)
  vim.bo[b].modified = false
  local group = api.nvim_create_augroup('aic_preview_' .. b, { clear = true })
  api.nvim_create_autocmd('BufWriteCmd', {
    group = group,
    buffer = b,
    callback = function()
      send(b, ctx)
    end,
  })
  api.nvim_buf_attach(b, false, {
    on_lines = function() -- any edit (typed or not): re-check the header
      vim.schedule(function()
        if api.nvim_buf_is_valid(b) then
          vim.bo[b].modified = false -- never blocks leaving ('nohidden'): leaving = cancel
          mark(b, ctx)
        end
      end)
    end,
  })
  api.nvim_create_autocmd('BufWipeout', {
    group = group,
    buffer = b,
    callback = function()
      if ctx.sending then
        util.notify('aic: preview closed while sending; the send goes on')
      elseif not ctx.sent then
        util.notify('aic: preview closed, nothing sent')
      end
      pcall(api.nvim_del_augroup_by_id, group)
    end,
  })
  ctx.back = api.nvim_get_current_buf()
  local win = view.show_buf(b)
  if not (win and api.nvim_win_is_valid(win) and api.nvim_win_get_buf(win) == b) then
    ctx.sent = true -- (no "nothing sent" notice: the refusal was notified already)
    pcall(api.nvim_buf_delete, b, { force = true })
    return nil
  end
  ctx.back = vim.fn.bufnr('#') > 0 and vim.fn.bufnr('#') or ctx.back
  if ctx.forms then
    vim.keymap.set('n', '<C-t>', function() toggle_tests(b, ctx) end,
      { buffer = b, desc = 'aic: tests on/off in this prompt' })
  end
  mark(b, ctx)
  api.nvim_win_set_cursor(win, { 1, 0 })
  return b
end

---------------------------------------------------------------------------
-- render

-- Render template `o.prompt` for doc `o.doc` and open the preview.
-- o = { prompt, doc, line1, line2, input, now, concepts (a template that takes concepts, as build) }
function M.render(o)
  if o.prompt == 'build' or o.concepts then -- (built from the saved doc's index, and only a worker can take it)
    local w = state.status and state.status.worker
    if not (state.sid and type(w) == 'table' and type(w.pane) == 'string') then
      util.notify('aic: no worker to build with: run `aic init` in the project once, then start `claude` there '
        .. 'inside tmux', vim.log.levels.ERROR)
      return
    end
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
      util.notify(util.oneline(('aic render failed (%s): %s'):format(code, vim.trim(err ~= '' and err or out))),
        vim.log.levels.ERROR)
      return
    end
    for _, w in ipairs(type(r.warnings) == 'table' and r.warnings or {}) do
      util.notify('aic: ' .. util.oneline(tostring(w)), vim.log.levels.WARN)
    end
    M.preview(r, { now = o.now })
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
      util.notify(util.oneline('aic prompts failed: ' .. vim.trim(err ~= '' and err or out)), vim.log.levels.ERROR)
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
        return util.notify(util.oneline('aic prompts failed: ' .. vim.trim(err ~= '' and err or out)),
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

-- :Aic build <Tab>: the templates that take concepts (`aic prompts --json`, waited for at most 3 s).
function M.complete_build(lead)
  local root = state.root or state.find_root()
  local ok, r = pcall(function()
    return vim.system({ require('aic.config').options.bin, 'prompts', '--json' }, { cwd = root, text = true }):wait(3000)
  end)
  local list = ok and r and r.code == 0 and util.decode(r.stdout) or {}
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
      util.notify(util.oneline('aic prompts failed: ' .. vim.trim(err ~= '' and err or out)), vim.log.levels.ERROR)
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
