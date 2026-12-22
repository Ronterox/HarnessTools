-- aic: Neovim client for the "AI compiler". See README.md.
local backend = require('aic.backend')
local config = require('aic.config')
local state = require('aic.state')
local util = require('aic.util')

local api = vim.api
local M = {}
local configured = false

local function mod(name)
  return require('aic.' .. name)
end

local highlights = {
  AicUnseen = 'DiagnosticWarn',
  AicSeen = 'Comment',
  AicTurn = 'Title',
  AicPrompt = 'Normal',
  AicTime = 'Comment',
  AicTitle = 'Function',
  AicWhy = 'Comment',
  AicHunk = 'Identifier',
  AicHuman = 'DiagnosticHint',
  AicSubmit = 'Special',
  AicHold = 'WarningMsg',
  AicCompact = 'Comment',
  AicText = 'String',
  AicError = 'DiagnosticError',
  AicAnchor = 'Underlined',
  AicUsageOk = 'Comment',
  AicUsageWarn = 'WarningMsg',
  AicUsageHot = 'ErrorMsg',
  AicLive = 'Identifier',
  AicLiveText = 'Comment',
  AicLiveDone = 'MoreMsg',
  AicTurnIn = 'DiagnosticOk',
  AicTurnNear = 'DiagnosticInfo',
  AicTurnOutside = 'DiagnosticWarn',
  AicTurnUnsure = 'DiagnosticHint',
  AicTurnNone = 'Comment',
  AicTurnDone = 'DiagnosticOk',
  AicRunName = 'Function',
  AicRunArg = 'Type',
  AicRunDefault = 'Constant',
  AicRunChoice = 'String',
  AicRunDesc = 'Comment',
  AicRunRunning = 'DiagnosticOk',
  AicRunMark = 'Special',
}

local function define_highlights()
  for name, link in pairs(highlights) do
    api.nvim_set_hl(0, name, { link = link, default = true })
  end
  mod('blame').define_highlights()
  if package.loaded['aic.explore'] then -- (else explore defines its own when first loaded)
    mod('explore').define_highlights()
  end
end

local function wire()
  state.on('trace', function()
    mod('trace').render()
  end)
  state.on('diagnostics', function(name, d, initial)
    mod('doc').on_diagnostics(name, d, initial)
    mod('turn').refresh(true) -- (a concept doc's index is new)
  end)
  state.on('turn', function(force)
    mod('turn').refresh(force)
  end)
  state.on('chat', function()
    mod('chat').render()
  end)
  state.on('usage', function()
    mod('usage').on_usage()
  end)
  state.on('session', function()
    mod('turn').reset()
    mod('live').start(state.root)
    mod('usage').update()
    mod('view').on_session()
    mod('trace').render()
    mod('chat').render()
  end)
  state.on('refresh', function()
    mod('turn').refresh() -- (another session's worker started, ended or did something)
    mod('live').start(state.root) -- (also with no worker: concept docs compile without one)
    mod('status').update()
  end)
end

-- Activate passively (no prompts; `aic watch` only for an open concept doc: turn.lua's fetch) if `path` is in an aic project
-- (`root`: its project root, already looked up; false: none).
local function passive(path, root)
  if state.root then
    return
  end
  if root == nil then
    root = state.find_root(path)
  end
  if root then
    state.activate(root)
  end
end

local function setup_autocmds()
  local g = api.nvim_create_augroup('aic', { clear = true })
  api.nvim_create_autocmd('ColorScheme', { group = g, callback = define_highlights })
  api.nvim_create_autocmd({ 'BufReadPost', 'BufNewFile' }, {
    group = g,
    callback = function(a)
      if vim.bo[a.buf].buftype ~= '' or a.file == '' then
        return
      end
      local name = api.nvim_buf_get_name(a.buf)
      if name:match('/%.aic/docs/[^/]+%.md$') or name:match('/%.aic/docs/[^/]+%.aic$') then
        mod('doc').attach(a.buf)
      end
      -- (one walk up for .aic/; human.lua needs no read-time copy: BufWritePre reads the disk)
      local root = state.find_root(vim.fs.dirname(name)) or false
      if root then
        mod('explore').attach(a.buf, root) -- (gt, and K in a concept doc: only in aic projects)
        mod('turn').on_buf(a.buf)
      end
      util.remember_disk(a.buf) -- (what it read: a later change on disk is diffed out)
      if not state.active() then
        passive(nil, root)
      end
    end,
  })
  api.nvim_create_autocmd('BufWritePre', {
    group = g,
    callback = function(a)
      mod('human').pre_write(a.buf)
    end,
  })
  api.nvim_create_autocmd('BufWritePost', {
    group = g,
    callback = function(a)
      mod('human').on_write(a.buf)
      util.remember_disk(a.buf)
    end,
  })
  api.nvim_create_autocmd('BufWipeout', {
    group = g,
    callback = function(a)
      mod('human').forget(a.buf)
    end,
  })
  api.nvim_create_autocmd('VimLeavePre', {
    group = g,
    callback = function()
      backend.stop_runs()
      backend.stop_watch()
      -- (timers and fs watches, of the modules loaded)
      if package.loaded['aic.usage'] then
        mod('usage').stop()
      end
      if package.loaded['aic.doc'] then
        mod('doc').stop_watches()
      end
    end,
  })
  api.nvim_create_autocmd('DirChanged', {
    group = g,
    callback = function()
      passive()
    end,
  })
end

local function setup_keymaps(prefix)
  local function map(modes, lhs, plug, desc)
    vim.keymap.set(modes, prefix .. lhs, plug, { remap = true, desc = 'aic: ' .. desc })
  end
  map('n', 'z', '<Plug>(aic-toggle)', 'toggle code / last aic view')
  map('n', 't', '<Plug>(aic-history)', 'history (trace)')
  map('n', 'q', '<Plug>(aic-questions)', 'questions')
  map('n', 'd', '<Plug>(aic-docs)', 'doc picker')
  map('n', 'D', '<Plug>(aic-doc-new)', 'new doc')
  map('n', 'p', '<Plug>(aic-prompts)', 'prompt templates')
  map('n', 'e', '<Plug>(aic-diagnostics)', 'compile diagnostics -> quickfix list')
  map({ 'n', 'x' }, 'f', '<Plug>(aic-fix)', 'ask the compiler to fix the doc (pick fixes)')
  map({ 'n', 'x' }, 's', '<Plug>(aic-submit)', 'submit')
  map({ 'n', 'x' }, 'S', '<Plug>(aic-submit-now)', 'submit now')
  map({ 'n', 'x' }, 'B', '<Plug>(aic-build)', 'build (pick build/plan/grill/optimize): pending concepts, visual: the selected ones')
  map('n', 'h', '<Plug>(aic-hold)', 'hold')
  map('n', 'c', '<Plug>(aic-continue)', 'continue')
  map('n', '?', '<Plug>(aic-ask)', 'ask at cursor')
  map('n', 'A', '<Plug>(aic-ask-template)', 'ask with which compiler template')
  map('n', 'l', '<Plug>(aic-last-answer)', 'reopen last answer')
  map('n', 'w', '<Plug>(aic-whatif)', 'what-if')
  map('n', 'b', '<Plug>(aic-blame)', 'AI blame of the line (float)')
  map('n', 'a', '<Plug>(aic-attach)', 'attach worker')
  map('n', 'u', '<Plug>(aic-next-unseen)', 'next unseen')
  map('n', 'U', '<Plug>(aic-usage)', 'usage / compact')
  map('n', 'g', '<Plug>(aic-follow)', 'follow anchor under cursor')
  map('n', ']', '<Plug>(aic-next-touched)', 'next AI run')
  map('n', '[', '<Plug>(aic-prev-touched)', 'previous AI run')
  map('n', 'o', '<Plug>(aic-blame-show)', "show the line's AI turn in aigource")
  map('n', 'r', '<Plug>(aic-blame-lines)', "the line's AI turn: its ranges -> quickfix list")
  map('n', 'R', '<Plug>(aic-run)', "run something from the project's start file")
  map('n', 'T', '<Plug>(aic-touch)', 'what changing the concept (or code) under the cursor touches')
  map('n', '/', '<Plug>(aic-find)', 'find the concepts that answer a question')
  map('n', 'G', '<Plug>(aic-graph)', 'the code graph of what is under the cursor')
  map('n', 'x', '<Plug>(aic-expand)', "propose the cursor concept's children from its code (pick in a float)")
  map('n', 'X', '<Plug>(aic-expand-quick)', "insert the cursor concept's children from its code (no float)")
end

function M.setup(opts)
  local o = config.set(opts)
  define_highlights()
  if not configured then
    wire()
    mod('usage').start()
  end
  configured = true
  setup_autocmds()
  mod('blame').setup()
  mod('view').setup()
  if o.keymaps then
    setup_keymaps(o.prefix)
    for _, b in ipairs(api.nvim_list_bufs()) do -- (files opened before setup)
      local name = api.nvim_buf_is_loaded(b) and vim.bo[b].buftype == '' and api.nvim_buf_get_name(b) or ''
      local root = name ~= '' and state.find_root(vim.fs.dirname(name))
      if root then
        mod('explore').attach(b, root)
      end
    end
  end
  if vim.v.vim_did_enter == 1 then
    vim.schedule(passive)
  else
    api.nvim_create_autocmd('VimEnter', { group = 'aic', once = true, callback = function() passive() end })
  end
end

local function ensure_setup()
  if not configured then
    M.setup({})
  end
end

-- Run cb once aic is active. interactive=true offers `aic init` if needed.
local function ensure(cb, interactive)
  ensure_setup()
  if state.active() then
    return cb()
  end
  local name = api.nvim_buf_get_name(0)
  local from = (vim.bo.buftype == '' and name ~= '') and vim.fs.dirname(name) or vim.fn.getcwd()
  local root = state.root or state.find_root(from) or state.find_root()
  if root then
    return state.activate(root, function()
      if state.root then
        cb()
      end
    end)
  end
  if not interactive then
    util.notify('aic: no .aic/ found (run :Aic to initialize)', vim.log.levels.WARN)
    return
  end
  local target = state.fallback_root(from)
  vim.ui.select({ 'Yes', 'No' }, { prompt = 'aic: no .aic/ found. Run `aic init` in ' .. target .. '?' }, function(choice)
    if choice ~= 'Yes' then
      return
    end
    backend.run({ 'init' }, target, backend.report('init', function(ok)
      if ok then
        state.activate(target, cb)
      end
    end))
  end)
end

local function run(args, label)
  ensure(function()
    backend.run(args, state.root, backend.report(label, function()
      state.refresh()
    end))
  end)
end

---------------------------------------------------------------------------
-- public API

-- Run `fn` (it shows a view) once aic is active, with its watcher running.
local function in_view(fn)
  ensure(function()
    backend.ensure_watch(state.root)
    fn(mod('view'))
    mod('usage').poll()
  end, true)
end

function M.open()
  in_view(function(view)
    view.open()
  end)
end

function M.toggle()
  in_view(function(view)
    view.toggle()
  end)
end

-- Show view `name` ('trace' | 'questions' | 'doc') in the current window.
function M.show(name)
  in_view(function(view)
    view.show(name)
  end)
end

-- Pick a prompt template, preview, :w sends. o = { range = n, line1 = a, line2 = b, now = bool }
function M.submit(o)
  o = o or {}
  ensure(function()
    mod('submit').start(o)
  end)
end

-- :Aic build[!] [TEMPLATE], <prefix>B (pick = true): a template that takes concepts, through the preview.
-- o = { prompt, pick, range, line1, line2, bang }
function M.build(o)
  ensure(function()
    mod('submit').build(o or {})
  end)
end

-- :Aic prompts: edit a template (built-ins are copied first) or make one.
function M.prompts()
  ensure(function()
    mod('submit').manage()
  end)
end

function M.hold()
  run({ 'hold' }, 'hold')
end

function M.continue(msg)
  local args = { 'continue' }
  if msg and vim.trim(msg) ~= '' then
    vim.list_extend(args, { '--', msg })
  end
  run(args, 'continue')
end

-- :Aic skill: install the aic-prompts skill; the worker runs it as /aic-prompts.
function M.skill()
  run({ 'skill' }, 'skill')
end

function M.compile()
  ensure(function()
    mod('doc').compile()
  end)
end

-- :Aic fix: the compiler proposes edits to the current doc that fix its
-- diagnostics; pick them in a float. o = { range, line1, line2, reopen }
function M.fix(o)
  o = o or {}
  ensure(function()
    if o.reopen then
      mod('fix').reopen()
    else
      mod('fix').start(o)
    end
  end)
end

-- :Aic ask-template [name]: the compiler template questions and ask-at-cursor use.
function M.ask_template(name)
  ensure(function()
    mod('ask').choose_template(name)
  end)
end

function M.ask()
  ensure(function()
    mod('ask').ask()
  end)
end

function M.whatif()
  ensure(function()
    mod('ask').whatif()
  end)
end

function M.chat(text)
  ensure(function()
    mod('chat').ask(text)
  end)
end

-- Docs: picker, show one (default: current), new one.
function M.docs()
  ensure(function()
    mod('doc').pick()
  end, true)
end

function M.doc(name)
  ensure(function()
    mod('doc').show(name and vim.trim(name) ~= '' and vim.trim(name) or nil)
  end, true)
end

function M.doc_new(name)
  ensure(function()
    mod('doc').new(name)
  end, true)
end

-- :Aic concepts [NAME]: the first concept doc, from the code (doc.lua).
function M.concepts(name)
  ensure(function()
    mod('doc').outline(name)
  end, true)
end

-- AI blame (aigource): any file in a git repo, aic session or not.
function M.blame()
  ensure_setup()
  mod('blame').detail()
end

function M.next_touched(dir)
  ensure_setup()
  mod('blame').jump(dir or 1)
end

function M.blame_show()
  ensure_setup()
  mod('blame').show()
end

function M.blame_lines()
  ensure_setup()
  mod('blame').lines()
end

-- Load the last compile into the quickfix list. Never opens a window:
-- :copen / ]q are yours.
function M.diagnostics()
  ensure(function()
    if mod('doc').load_qf() then
      util.notify(('aic: %d compile diagnostics in the quickfix list'):format(#vim.fn.getqflist()))
    else
      util.notify('aic: no compile diagnostics yet')
    end
  end)
end

function M.next_unseen(dir)
  ensure(function()
    backend.ensure_watch(state.root)
    mod('view').show('trace')
    mod('trace').next_unseen(dir or 1)
  end, true)
end

function M.refresh()
  ensure(function()
    state.resolve(function()
      state.refresh(true)
    end)
  end)
end

function M.attach()
  ensure(function()
    backend.run({ 'sessions', '--json' }, state.root, function(ok, out, err)
      local list = ok and util.decode(out)
      if type(list) ~= 'table' then
        util.notify('aic sessions failed: ' .. util.cli_err(out, err), vim.log.levels.ERROR)
        return
      end
      local items = { { auto = true } }
      vim.list_extend(items, list)
      vim.ui.select(items, {
        prompt = 'aic: attach worker',
        format_item = function(it)
          if it.auto then
            return 'auto (most recent worker)'
          end
          local sid = tostring(it.session_id or '?')
          return ('%s %s  [%s]  %s ago  %s%s'):format(
            it.attached and '*' or ' ',
            (it.title and it.title ~= '') and it.title or sid:sub(1, 8),
            it.state or '?',
            util.ago(it.updated),
            sid:sub(1, 8),
            it.reachable == false and '  (no window: aic can\'t send to it)' or ''
          )
        end,
      }, function(choice)
        if not choice then
          return
        end
        local args = choice.auto and { 'attach', '--auto' } or { 'attach', tostring(choice.session_id) }
        backend.run(args, state.root, backend.report('attach', function()
          state.resolve()
        end))
      end)
    end)
  end, true)
end

-- :Aic usage float (sessions, quota, last calls; compact/reset keys).
function M.usage()
  ensure(function()
    mod('usage').open()
  end)
end

-- `aic compact <which> [--reset]` (which = compile|ask|worker; reset: compile|ask).
function M.compact(which, reset)
  ensure(function()
    mod('usage').compact(which, reset)
  end)
end

-- Follow the anchor under the cursor (any buffer).
function M.follow()
  ensure_setup()
  mod('anchors').follow_cursor(false)
end

-- :Aic touch / graph / tests [TARGET], :Aic find[!] [QUESTION], :Aic hover (K): explore.lua.
function M.touch(arg)
  ensure_setup()
  mod('explore').touch(arg)
end

function M.graph(arg)
  ensure_setup()
  mod('explore').graph(arg)
end

function M.tests(arg)
  ensure_setup()
  mod('explore').tests(arg)
end

function M.find(question, bang)
  ensure_setup()
  mod('explore').find(question, bang)
end

-- :Aic readers: the reader extensions active here and why (explore.lua's float).
function M.readers()
  ensure_setup()
  mod('explore').readers()
end

-- :Aic grant-end: end the worker's write grants now (`aic grant --end`).
function M.grant_end()
  run({ 'grant', '--end' }, 'grant')
end

-- :Aic expand[!] [--fresh] [CONCEPT] (<prefix>x, <prefix>X: quick): fix.lua.
function M.expand(args, quick)
  ensure(function()
    mod('fix').expand({ args = args, quick = quick })
  end)
end

-- :Aic turn [N]: what the AI did in turn N (default: the last), by concept: a picker (turn.lua).
function M.turn(n)
  ensure(function()
    backend.ensure_watch(state.root)
    mod('turn').pick(n)
  end)
end

-- :Aic accept: every change of the last turns that is in scope and still to be decided (turn.lua).
function M.accept()
  ensure(function()
    mod('turn').accept()
  end)
end

-- :Aic preview: the prompts that were not sent; :Aic worker: the worker's tmux window (submit.lua).
function M.preview()
  ensure(function()
    mod('submit').reopen()
  end)
end

function M.worker()
  ensure(function()
    mod('submit').show_worker()
  end)
end

function M.hover()
  ensure_setup()
  mod('explore').hover()
end

-- :Aic run [NAME ARGS...]: the project's `start` file (no .aic/ needed).
function M.run(args)
  ensure_setup()
  mod('run').open(args)
end

-- :Aic help [TOPIC]: the manual (doc/aic.txt: `:help aic`, or `:help aic-TOPIC`) in this window, never a
-- split: :help stays in the current window when that shows a help buffer, so an empty one goes there first.
function M.help(topic)
  topic = vim.trim(topic or ''):gsub('^aic%-', '')
  local tag = topic == '' and 'aic.txt' or topic:match('^:') and topic or ('aic-' .. topic) -- (:Aic help :Aic)
  local win, prev = api.nvim_get_current_win(), api.nvim_get_current_buf()
  if vim.bo[prev].buftype ~= 'help' then
    local scratch = api.nvim_create_buf(false, true)
    vim.bo[scratch].buftype = 'help'
    vim.bo[scratch].bufhidden = 'wipe'
    vim.cmd("normal! m'")
    api.nvim_win_set_buf(win, scratch)
  end
  local ok, err = pcall(vim.cmd.help, tag)
  if not ok then
    if api.nvim_win_is_valid(win) and api.nvim_win_get_buf(win) ~= prev and api.nvim_buf_is_valid(prev) then
      api.nvim_win_set_buf(win, prev)
    end
    return util.notify('aic: ' .. (tostring(err):match('E%d+:.*') or tostring(err)), vim.log.levels.ERROR)
  end
  local name = api.nvim_buf_is_valid(prev) and api.nvim_buf_get_name(prev) or ''
  if name ~= '' and api.nvim_get_current_buf() ~= prev then -- (<C-^> goes back to where you were)
    pcall(vim.cmd, 'keepjumps balt ' .. vim.fn.fnameescape(name))
  end
end

-- Topics for :Aic help <Tab>: the manual's `aic-*` tags, without the prefix.
function M.help_topics(lead)
  local out = {}
  for _, t in ipairs(vim.fn.getcompletion('aic-', 'help')) do
    local name = t:match('^aic%-(.+)$')
    if name and name:sub(1, #lead) == lead then
      table.insert(out, name)
    end
  end
  table.sort(out)
  return out
end

-- Statusline component: cached, never does IO.
function M.status()
  return mod('status').get()
end

return M
