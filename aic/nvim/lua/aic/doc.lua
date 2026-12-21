-- Docs: the human's files, <root>/.aic/docs/<name>.md, shared by every worker
-- session. A first-line marker `<!-- aic: compile prompt=x -->` makes `:w`
-- compile the doc. <name>.aic is a concept doc: `:w` always compiles it. A
-- name is one doc (<name>.md and <name>.aic both there: an error). Diagnostics
-- come per doc from the session dir. Anchors (`gd`, highlighting, omnifunc)
-- work in every doc.
local backend = require('aic.backend')
local config = require('aic.config')
local state = require('aic.state')
local util = require('aic.util')

local api = vim.api
local uv = vim.uv or vim.loop
local M = {
  DEFAULT = 'spec',
  last = nil, -- name of the last doc entered
}

M.ns = api.nvim_create_namespace('aic')
local last_compiled_at = {} -- doc -> compiled_at already reported

local NAME = '^[A-Za-z_][A-Za-z0-9_.-]*$'

function M.valid(name)
  return type(name) == 'string' and name:match(NAME) ~= nil and not name:find('..', 1, true)
end

function M.dir()
  return state.root and (state.root .. '/.aic/docs') or nil
end

-- Path of doc `name` (default: the current doc): its .md or .aic file, else
-- where a new one goes (`ext`, default .md). nil, why: a bad name, or a name
-- taken by both a .md and a .aic.
function M.path(name, ext)
  local d = M.dir()
  name = name or M.current()
  if not (d and M.valid(name)) then
    return nil, 'bad doc name ' .. tostring(name)
  end
  local md, aic = d .. '/' .. name .. '.md', d .. '/' .. name .. '.aic'
  local function isfile(p)
    local st = uv.fs_stat(p)
    return st ~= nil and st.type == 'file'
  end
  if isfile(md) and isfile(aic) then
    return nil, ('doc %s is both %s.md and %s.aic: rename or delete one'):format(name, name, name)
  end
  return isfile(aic) and aic or isfile(md) and md or (d .. '/' .. name .. (ext or '.md'))
end

-- Is doc `name` a concept doc (<name>.aic)?
function M.is_concept(name)
  local p = M.path(name)
  return p ~= nil and p:sub(-4) == '.aic'
end

-- realpath of dir `p`, remembered while the project root stays the same (name_of runs on every
-- BufEnter and statusline update: an .md outside the docs costs no syscall after its first).
local real, real_root = {}, nil
local function realpath(p)
  if real_root ~= state.root then
    real, real_root = {}, state.root
  end
  local r = real[p] or uv.fs_realpath(p)
  real[p] = r -- (one not there yet, like .aic/docs before its first doc, is asked again)
  return r or p
end

-- Doc name of `buf`, or nil when it is not a doc.
function M.name_of(buf)
  local d = M.dir()
  if not (d and buf and api.nvim_buf_is_valid(buf)) then
    return nil
  end
  local name = vim.fs.normalize(api.nvim_buf_get_name(buf))
  local n = name:match('^.*/(.+)%.md$') or name:match('^.*/(.+)%.aic$')
  if not M.valid(n) then
    return nil
  end
  -- same dir as written, or the same real dir (one of them through a symlink)
  local bdir = vim.fs.dirname(name)
  if bdir == vim.fs.normalize(d) or realpath(bdir) == realpath(d) then
    return n
  end
end

-- The doc being worked on: the current buffer's, else the last doc entered,
-- else the default (`spec`).
function M.current()
  local cur = M.name_of(api.nvim_get_current_buf())
  if cur then
    return cur
  end
  if M.valid(M.last) and util.exists(M.path(M.last)) then -- (not one deleted since)
    return M.last
  end
  return M.DEFAULT
end

-- Loaded buffer of doc `name`, or nil.
function M.bufnr(name)
  local p = M.path(name)
  if not p then
    return nil
  end
  local b = vim.fn.bufnr(p)
  if b > 0 and api.nvim_buf_is_loaded(b) then
    return b
  end
end

-- Settings from a doc's first line: { compile = bool, prompt = name|nil,
-- compile_template = name|nil } (`compile=NAME`: compiled with that template;
-- old_concepts = true: the old concept doc marker, now a .aic doc).
function M.marker(first)
  local out = { compile = false }
  local body = type(first) == 'string' and first:match('^%s*<!%-%-%s*aic:(.-)%-%->%s*$')
  for tok in (body or ''):gmatch('%S+') do
    local k, v = tok:match('^([^=]+)=?(.*)$')
    if k == 'compile' then
      out.compile = true
      out.compile_template = v ~= '' and v or nil
    elseif k == 'prompt' and v ~= '' then
      out.prompt = v
    elseif k == 'concepts' then
      out.old_concepts = true
    end
  end
  return out
end

-- Create doc `name` if missing (ext '.aic': an empty concept doc). -> path, or nil, why.
function M.ensure_file(name, compile, ext)
  local p, why = M.path(name, ext)
  if not p then
    return nil, why
  end
  vim.fn.mkdir(M.dir(), 'p')
  if not util.exists(p) and p:sub(-4) == '.aic' then
    util.write_file(p, '')
  elseif not util.exists(p) then
    local lines = { '# ' .. name, '' }
    if compile then
      table.insert(lines, 1, '<!-- aic: compile -->')
    end
    util.write_file(p, table.concat(lines, '\n') .. '\n')
  end
  return p
end

-- Buffer of doc `name` (default: current), created and loaded if needed.
function M.get_buf(name)
  name = name or M.current()
  local p, why = M.ensure_file(name, config.options.new_doc_compile ~= false)
  if not p then
    util.notify('aic: ' .. why, vim.log.levels.ERROR)
    return nil
  end
  local b = vim.fn.bufadd(p)
  vim.fn.bufload(b)
  vim.bo[b].buflisted = true
  return b
end

-- Show doc `name` (default: current) in the current window.
function M.show(name)
  local b = M.get_buf(name)
  if b then
    require('aic.view').show_buf(b)
  end
end

-- New doc: ask the name (unless given) and, per `new_doc_compile`, whether
-- saving compiles it; then show it here. A name typed with .aic makes a
-- concept doc (no question: it always compiles).
function M.new(name)
  local ext
  local function create(n, compile)
    if not M.valid(n) then
      util.notify('aic: bad doc name ' .. tostring(n) .. ' (letters, digits, _ . -)', vim.log.levels.ERROR)
      return
    end
    local p = M.path(n)
    if ext and p and p:sub(-4) ~= '.aic' and util.exists(p) then
      util.notify(('aic: doc %s is already %s.md: a concept doc needs a name not in use'):format(n, n),
        vim.log.levels.ERROR)
      return
    end
    if not util.exists(p) then
      M.ensure_file(n, compile, ext)
    end
    M.show(n)
  end
  local function with_name(n)
    if not n or vim.trim(n) == '' then
      return
    end
    n = vim.trim(n):gsub('%.md$', '')
    if n:match('%.aic$') then
      n, ext = n:sub(1, -5), '.aic'
    end
    local ask = config.options.new_doc_compile
    if ask ~= 'ask' or ext or util.exists(M.path(n) or '') then
      return create(n, ask ~= false)
    end
    vim.ui.select({ 'Yes', 'No' }, { prompt = 'aic: compile ' .. n .. ' when saved?' }, function(choice)
      if choice then
        create(n, choice == 'Yes')
      end
    end)
  end
  if name and vim.trim(name) ~= '' then
    return with_name(name)
  end
  vim.ui.input({ prompt = 'aic: new doc name: ' }, with_name)
end

-- Picker: docs (most recently changed first), then "+ new doc".
function M.pick()
  backend.run({ 'docs', '--json' }, state.root, function(ok, out, err)
    local list = ok and util.decode(out)
    if type(list) ~= 'table' then
      util.notify(util.oneline('aic docs failed: ' .. util.cli_err(out, err)), vim.log.levels.ERROR)
      return
    end
    local items = vim.list_extend({}, list)
    table.insert(items, { new = true })
    vim.ui.select(items, {
      prompt = 'aic: doc',
      format_item = function(it)
        if it.new then
          return '+ new doc'
        end
        local old = ('  [concepts: rename to %s.aic]'):format(it.name)
        local tag = it.concepts and '  [concepts]' or it.old_concepts and old or it.compile and '  [compile]' or ''
        return ('%s%s  %s ago'):format(it.name, tag, util.ago(it.mtime))
      end,
    }, function(choice)
      if not choice then
        return
      elseif choice.new then
        M.new()
      else
        M.show(choice.name)
      end
    end)
  end)
end

-- Doc names on disk (for command completion).
function M.names()
  local out = {}
  if not (M.dir() and util.exists(M.dir())) then
    return out
  end
  for name, t in vim.fs.dir(M.dir()) do
    local n = t == 'file' and (name:match('^(.+)%.md$') or name:match('^(.+)%.aic$'))
    if M.valid(n) and not vim.tbl_contains(out, n) then
      table.insert(out, n)
    end
  end
  table.sort(out)
  return out
end

-- :Aic concepts [NAME]: `aic concepts` writes the app's first concept doc from the code (a model call:
-- async, its progress in the statusline and echo area), then it shows here and :w indexes it. No NAME:
-- the CLI's default (app), unless the project has a concept doc already. The CLI refuses a doc that exists.
function M.outline(name)
  name = vim.trim(name or ''):gsub('%.aic$', '')
  if name == '' then
    local have = vim.tbl_filter(M.is_concept, M.names())
    if #have > 0 then
      return util.notify(('aic: there is a concept doc already (%s): :Aic doc %s opens it; :Aic concepts NAME '
        .. 'writes another'):format(table.concat(have, ', '), have[1]))
    end
    name = 'app'
  end
  if not M.valid(name) then
    return util.notify('aic: bad doc name ' .. name .. ' (letters, digits, _ . -)', vim.log.levels.ERROR)
  end
  if M.outlining then
    return util.notify(('aic: %s.aic is being written (%ds): it opens when it is done'):format(
      M.outlining.name, os.time() - M.outlining.started))
  end
  local root = state.root
  local live = require('aic.live')
  if live.root ~= root then
    live.start(root)
  end
  M.outlining = { name = name, started = os.time() }
  util.notify(('aic: writing %s.aic from the code (a model call, a minute or two)'):format(name))
  backend.run({ 'concepts', '-q', '--doc', name }, root, function(ok, out, err)
    M.outlining = nil
    err = M.readers_note(err)
    if not ok then
      local msg = util.cli_err(out, err):gsub('^aic: ', '')
      return util.notify('aic: ' .. util.oneline(msg ~= '' and msg or 'aic concepts failed'), vim.log.levels.WARN)
    end
    if state.root ~= root or util.typing() then
      return util.notify(('aic: wrote %s.aic: :Aic doc %s opens it; :w there indexes the code against it'):format(
        name, name))
    end
    M.show(name)
    util.notify(('aic: wrote %s.aic: it is yours now; :w indexes the code against it'):format(name))
  end)
end

---------------------------------------------------------------------------
-- compile + diagnostics

-- Always runs `aic compile --doc`: during a running compile the backend queues
-- one more pass of that doc and exits 0 with "compile queued: ...".
local running = 0

-- The one-time note `aic compile --doc` / `aic concepts` print on stderr when the project first has a language
-- read generically, a framework with no reader extension or code nothing reads (the CLI remembers what it said:
-- shown once).
-- -> err without it.
function M.readers_note(err)
  err = err or ''
  local s, e = err:find('note: [^\n]*see `aic readers`\n?')
  if not s then
    return err
  end
  util.notify('aic: ' .. err:sub(s + 6, e):gsub('\n$', ''), vim.log.levels.INFO)
  return err:sub(1, s - 1) .. err:sub(e + 1)
end

function M.compile(name)
  name = name or M.current()
  if not state.root then
    return
  end
  running = running + 1
  state.set_local_compiling(true)
  backend.run({ 'compile', '--doc', name }, state.root, function(ok, out, err, code)
    running = running - 1
    err = M.readers_note(err)
    if ok and out:match('^%s*compile queued') then
      state.compile_queued = true
      util.notify('aic: compile queued')
    elseif not ok and (err or ''):find('run `aic init`', 1, true) then
      -- refused: the readers engine that reads the code is not set up (the index stays as it was); the whole
      -- line, never cut short: its end says what to run
      util.notify(err:match('[^\n]*run `aic init`[^\n]*'), vim.log.levels.WARN)
    elseif not ok then
      util.notify(
        util.oneline(('aic compile failed (%s): %s'):format(code, util.cli_err(out, err))),
        vim.log.levels.ERROR
      )
    end
    if running == 0 and not state.compiling then
      state.compile_queued = false
    end
    state.set_local_compiling(running > 0)
    state.refresh() -- the diagnostics.<doc>.json watcher fills quickfix + notifies
  end)
end

local sev_type = { error = 'E', warning = 'W', info = 'I' }
local sev_diag = {
  error = vim.diagnostic.severity.ERROR,
  warning = vim.diagnostic.severity.WARN,
  info = vim.diagnostic.severity.INFO,
}

function M.counts(d)
  local c = { error = 0, warning = 0, info = 0 }
  for _, it in ipairs((d and d.items) or {}) do
    local s = c[it.severity] and it.severity or 'info'
    c[s] = c[s] + 1
  end
  return c
end

-- An item's text, the same in the quickfix list, virtual text and gl's float: `[kind] message`
-- (a to-build item: `[to build] what is missing`).
local function item_text(it)
  local msg = type(it.message) == 'string' and it.message or ''
  local todo, unchecked = msg:match('^to build:%s*(.*)$'), msg:match('^not checked:%s*(.*)$')
  return todo and ('[to build] ' .. todo) or unchecked and ('[not checked] ' .. unchecked)
    or ('[%s] %s'):format(it.kind or '?', it.message or '')
end

-- An item about a line of the compiled doc.
local function on_doc(it)
  return it.file == 'doc'
end

-- doc -> { at = compiled_at, items = { [index] = true } }: items of that
-- compile fixed with :Aic fix, hidden until the next compile.
local resolved = {}

local function hidden(name, d, i)
  local r = resolved[name]
  return r ~= nil and r.at == d.compiled_at and r.items[i] == true
end

-- Hide items `idx` (indexes into the compile's items) of doc `name`'s compile
-- `at` from its diagnostics and the quickfix list; they come back only if
-- a later compile still reports them. unhide=true: show them again.
function M.resolve_items(name, at, idx, unhide)
  local d = state.diagnostics[name]
  if not (d and at ~= nil and d.compiled_at == at and #idx > 0) then
    return
  end
  local r = resolved[name]
  if not (r and r.at == at) then
    r = { at = at, items = {} }
    resolved[name] = r
  end
  for _, i in ipairs(idx) do
    r.items[i] = not unhide or nil
  end
  local b = M.bufnr(name)
  if b then
    M.apply_diagnostics(b)
  end
  if vim.fn.getqflist({ title = 0 }).title == 'aic compile ' .. name then
    M.load_qf(name)
  end
end

local function qf_items(name, d)
  local items = {}
  local p = M.path(name)
  for i, it in ipairs(d.items or {}) do
    if not hidden(name, d, i) then
      local file = on_doc(it) and p or util.abs(state.root, it.file or 'doc')
      local lnum = on_doc(it) and (it.line or it.spec_line) or it.line
      table.insert(items, {
        filename = file,
        lnum = tonumber(lnum) or 1,
        col = 1,
        type = sev_type[it.severity] or 'I',
        text = item_text(it),
        user_data = it,
      })
    end
  end
  return items
end

-- Load doc `name`'s last compile into the quickfix list (never opens it).
function M.load_qf(name)
  name = name or M.current()
  local d = state.diagnostics[name]
  if not d or d.error then
    return false
  end
  local title = 'aic compile ' .. name
  local cur = vim.fn.getqflist({ title = 0 }).title
  vim.fn.setqflist({}, cur:match('^aic compile') and 'r' or ' ', { title = title, items = qf_items(name, d) })
  return true
end

function M.apply_diagnostics(buf)
  local name = M.name_of(buf)
  if not name then
    return
  end
  local d = state.diagnostics[name]
  local out = {}
  local n = api.nvim_buf_line_count(buf)
  for i, it in ipairs((d and not d.error and d.items) or {}) do
    local l = on_doc(it) and (it.line or it.spec_line) or it.spec_line
    l = tonumber(l)
    if l and not hidden(name, d, i) then
      table.insert(out, {
        lnum = math.max(0, math.min(l, n) - 1),
        col = 0,
        severity = sev_diag[it.severity] or vim.diagnostic.severity.INFO,
        message = item_text(it),
        source = 'aic',
      })
    end
  end
  vim.diagnostic.set(M.ns, buf, out)
end

-- Re-apply diagnostics on every loaded doc buffer (session changed).
function M.apply_all()
  for _, b in ipairs(api.nvim_list_bufs()) do
    if api.nvim_buf_is_loaded(b) and M.name_of(b) then
      M.apply_diagnostics(b)
    end
  end
end

-- state 'diagnostics' listener: doc `name`'s result changed (d = nil: removed).
-- ` [name, source(, shadows user)]` for a compile through a template that is
-- not the built-in `compile`, else ''.
function M.template_tag(d)
  local t = type(d) == 'table' and type(d.template) == 'table' and d.template or {}
  if not t.name or (t.name == 'compile' and t.source == 'built-in') then
    return ''
  end
  local sh = type(t.shadows) == 'table' and #t.shadows > 0 and (', shadows ' .. table.concat(t.shadows, '/')) or ''
  return (' [%s, %s%s]'):format(t.name, t.source or '?', sh)
end

function M.on_diagnostics(name, d, initial)
  local b = M.bufnr(name)
  if b then
    M.apply_diagnostics(b)
  end
  if type(d) ~= 'table' then
    return
  end
  local stamp = d.compiled_at
  if initial then
    last_compiled_at[name] = stamp
    if M.template_tag(d) ~= '' then -- (not the built-in: say so from the start too)
      util.notify(('aic: %s was last compiled with template%s'):format(name, M.template_tag(d)))
    end
    return
  end
  if stamp ~= nil and stamp == last_compiled_at[name] then
    return
  end
  last_compiled_at[name] = stamp
  if d.error then
    util.notify(util.oneline(('aic compile %s error: %s'):format(name, tostring(d.error))), vim.log.levels.ERROR)
    return
  end
  M.load_qf(name)
  local c = M.counts(d)
  local summary = util.first_line(d.summary)
  local tag = M.template_tag(d) -- (not the built-in: always say so)
  if type(d.turn) == 'table' then -- (compiled after a worker's turn: what it built, from the index)
    local b = M.bufnr(name)
    local differs = b and vim.bo[b].modified
    return util.notify(('aic: after the worker\'s turn, %s: %d built, %d still to build%s%s'):format(name,
      tonumber(d.turn.built) or 0, tonumber(d.turn.pending) or 0,
      type(d.index) == 'table' and d.index.calls == 0 and ' (no model call)' or '',
      differs and ' · compiled from the saved file: your unsaved changes in the buffer are not in it' or ''),
      c.error > 0 and vim.log.levels.WARN or vim.log.levels.INFO)
  end
  util.notify(
    util.oneline(('aic compile %s%s: %dE %dW %dI%s'):format(name, tag, c.error, c.warning, c.info,
      summary ~= '' and (' — ' .. summary) or '')),
    c.error > 0 and vim.log.levels.WARN or vim.log.levels.INFO
  )
end

-- gl: the cursor line's diagnostics in a float, as an LSP's gl shows them (with their source
-- unless your vim.diagnostic float config says otherwise). Hidden items (fixed) are not there.
function M.line_diagnostics()
  local f = vim.diagnostic.config().float
  vim.diagnostic.open_float({ scope = 'line', source = not (type(f) == 'table' and f.source ~= nil) or nil })
end

---------------------------------------------------------------------------
-- a doc changed on disk (the worker rewrote it under a write grant)

local dir_watch = {} -- docs dir -> { fs_event handle, its debounce's closer }

-- Doc buffer `b` and its file: the same text, nothing to do; else an unmodified buffer reloads (its undo
-- history kept, as 'undoreload' allows), a modified one is never touched: one warning per change on disk.
-- (Whoever put the same text in the buffer already, like an undo-step hook, is left alone.)
function M.check_disk(b)
  if not (api.nvim_buf_is_loaded(b) and vim.b[b].aic_doc) then
    return
  end
  local file = api.nvim_buf_get_name(b)
  local sig = util.disk_sig(file)
  if not sig then
    return
  end
  if vim.deep_equal(vim.b[b].aic_disk, sig) then
    return -- (what the buffer read or wrote)
  end
  local disk = util.file_lines(file)
  if vim.deep_equal(disk, api.nvim_buf_get_lines(b, 0, -1, false)) then
    vim.b[b].aic_disk = sig -- (the same text: no reload, so no undo step and nothing for `u` to mark modified)
    return
  end
  if not vim.bo[b].modified then
    local ur = vim.o.undoreload
    vim.o.undoreload = -1 -- (this reload is an undo step whatever the doc's length or your setting)
    pcall(api.nvim_buf_call, b, function()
      vim.bo[b].autoread = true
      vim.cmd('silent! checktime ' .. b)
      vim.cmd('setlocal autoread<')
    end)
    vim.o.undoreload = ur
    util.remember_disk(b)
    util.notify(('aic: %s changed on disk (the worker?): reloaded (u brings your version back)'):format(
      vim.fn.fnamemodify(file, ':t')))
    return
  end
  local key = table.concat(sig, ':')
  if vim.b[b].aic_warned ~= key then
    vim.b[b].aic_warned = key
    util.notify(('aic: %s changed on disk (the worker?), and your buffer has unsaved changes: not reloaded. '
      .. ':e! takes the file (your changes go), :w writes yours over it'):format(vim.fn.fnamemodify(file, ':t')),
      vim.log.levels.WARN)
  end
end

local function watch_dir(dir)
  if dir_watch[dir] then
    return
  end
  local h = uv.new_fs_event()
  if not h then
    return
  end
  local soon, stop = util.debounce(config.options.debounce, function()
    for _, b in ipairs(api.nvim_list_bufs()) do
      if api.nvim_buf_is_loaded(b) and vim.fs.dirname(api.nvim_buf_get_name(b)) == dir then
        M.check_disk(b)
      end
    end
  end)
  if h:start(dir, {}, function(err)
    if not err then
      soon()
    end
  end) then
    dir_watch[dir] = { h, stop }
  else
    h:close()
    stop()
  end
end

-- Stop watching the docs dirs (VimLeavePre); a doc attached later watches its dir again.
function M.stop_watches()
  for dir, w in pairs(dir_watch) do
    if not w[1]:is_closing() then
      w[1]:stop()
      w[1]:close()
    end
    w[2]()
    dir_watch[dir] = nil
  end
end

---------------------------------------------------------------------------
-- anchors

-- Set up a doc buffer (called from BufReadPost/BufNewFile).
function M.attach(buf)
  if config.options.lsp and api.nvim_buf_get_name(buf):sub(-4) == '.aic' then
    vim.schedule(function() -- (after the doc is shown, and explore.attach's keys; again on :e, which detaches it)
      require('aic.lsp').attach(buf)
    end)
  end
  if vim.b[buf].aic_doc then
    return
  end
  vim.b[buf].aic_doc = true
  vim.bo[buf].swapfile = false
  watch_dir(vim.fs.dirname(api.nvim_buf_get_name(buf))) -- (a worker's rewrite reloads it, or is warned about)
  require('aic.anchors').attach(buf)
  -- (aic's own gl, unless there is one; a language server's on_attach may map its own over it)
  if config.options.keymaps and api.nvim_buf_call(buf, function()
    return vim.fn.maparg('gl', 'n') == ''
  end) then
    vim.keymap.set('n', 'gl', M.line_diagnostics, { buffer = buf, desc = "aic: the line's diagnostics (float)" })
  end
  api.nvim_create_autocmd('BufWritePost', {
    buffer = buf,
    callback = function()
      local name = M.name_of(buf)
      local concept = api.nvim_buf_get_name(buf):sub(-4) == '.aic' -- (a concept doc always compiles)
      local m = M.marker(api.nvim_buf_get_lines(buf, 0, 1, false)[1])
      if name and not concept and m.old_concepts then
        local msg = 'aic: concept docs are now %s.aic: rename it (and drop the marker line); not compiled'
        util.notify(msg:format(name), vim.log.levels.WARN)
      elseif name and (concept or m.compile) then
        M.compile(name)
      end
    end,
  })
  api.nvim_create_autocmd('BufWinEnter', {
    buffer = buf,
    callback = function()
      require('aic.usage').set_winbar(api.nvim_get_current_win(), 'doc')
    end,
  })
  api.nvim_create_autocmd('BufEnter', {
    buffer = buf,
    callback = function()
      M.last = M.name_of(buf) or M.last
      require('aic.status').update() -- the statusline shows this doc's compile
    end,
  })
  M.apply_diagnostics(buf)
end

---------------------------------------------------------------------------
-- appending (ask/what-if answers)

-- Append `body` lines under `heading` at the end of doc `name` (default: current).
-- reuse=true: don't repeat the heading if it is already the last `## ` heading.
-- Returns the first and last line numbers of the appended heading + body.
function M.append_section(heading, body, reuse, name)
  name = name or M.current()
  if M.is_concept(name) then -- (sections would read as top-level concepts)
    util.notify(('aic: %s is a concept doc: answers are not appended to it (the answer is in chat.md)'):format(name),
      vim.log.levels.WARN)
    return
  end
  local p = M.ensure_file(name, config.options.new_doc_compile ~= false)
  if not p then
    util.notify('aic: no doc to append to', vim.log.levels.WARN)
    return
  end
  local buf = M.bufnr(name)
  local cur = buf and api.nvim_buf_get_lines(buf, 0, -1, false) or util.read_lines(p) or {}
  local last_h2
  for i = #cur, 1, -1 do
    if cur[i]:match('^## ') then
      last_h2 = cur[i]
      break
    end
  end
  local add = {}
  if #cur > 0 and cur[#cur] ~= '' then
    table.insert(add, '')
  end
  if heading and not (reuse and last_h2 == heading) then
    table.insert(add, heading)
    table.insert(add, '')
  end
  local first = #cur + 1 + ((#cur > 0 and cur[#cur] ~= '') and 1 or 0)
  vim.list_extend(add, body)
  local last = #cur + #add
  if buf then
    api.nvim_buf_set_lines(buf, -1, -1, false, add)
    util.notify(('aic: appended to %s (unsaved)'):format(name))
  else
    vim.list_extend(cur, add)
    util.write_file(p, table.concat(cur, '\n') .. '\n')
    util.notify('aic: appended to ' .. name)
  end
  return first, last, name
end

return M
