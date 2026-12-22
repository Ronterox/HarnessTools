-- aic: the :Aic command and <Plug> mappings only; everything else loads lazily.
if vim.g.loaded_aic then
  return
end
vim.g.loaded_aic = 1

-- Concept docs (.aic/docs/<name>.aic): only there, as that is the only place
-- aic gives a .aic file a meaning (compile, gd, diagnostics).
vim.filetype.add({ pattern = { ['.*/%.aic/docs/[^/]+%.aic'] = 'aic' } })

-- The manual (doc/aic.txt, :help aic): its tags file, made when missing or older than it, since a plugin
-- loaded from a dir (lazy.nvim `dir =`, a runtimepath entry) gets no :helptags of its own.
do
  local uv = vim.uv or vim.loop
  local docdir = vim.fn.fnamemodify(debug.getinfo(1, 'S').source:sub(2), ':p:h:h') .. '/doc'
  local txt, tags = uv.fs_stat(docdir .. '/aic.txt'), uv.fs_stat(docdir .. '/tags')
  if txt and (not tags or tags.mtime.sec < txt.mtime.sec) then
    pcall(vim.cmd.helptags, vim.fn.fnameescape(docdir))
  end
end

local function aic()
  return require('aic')
end

local function starting(lead, names)
  return vim.tbl_filter(function(n)
    return n:sub(1, #lead) == lead
  end, names)
end
local function which(names)
  return function(lead)
    return starting(lead, names)
  end
end

-- :Aic SUB[!] [args]: name -> { fn(o), desc, nargs ('0' default, '?', '*', '+', '1'), range, bang, complete }.
-- o = { args (the raw text after SUB), bang, range, line1, line2 }, as the old one-command-each user commands got them.
local subs = {
  toggle = { fn = function() aic().toggle() end, desc = 'toggle between the code and the last aic view' },
  history = { fn = function() aic().show('trace') end, desc = 'show the history (trace) in this window' },
  questions = { fn = function() aic().show('questions') end, desc = 'show the questions (chat) in this window' },
  docs = { fn = function() aic().docs() end, desc = 'pick a doc (or make a new one)' },
  doc = {
    fn = function(o) aic().doc(o.args) end,
    nargs = '?',
    complete = function(lead) return starting(lead, require('aic.doc').names()) end,
    desc = 'show a doc (default: the current/last one)',
  },
  ['doc-new'] = { fn = function(o) aic().doc_new(o.args) end, nargs = '?', desc = 'new doc' },
  concepts = {
    fn = function(o) aic().concepts(o.args) end,
    nargs = '?',
    desc = "write the app's first concept doc NAME.aic (default: app) from the code (a model call), then show it",
  },
  prompts = { fn = function() aic().prompts() end, desc = 'edit or make a prompt template' },
  submit = {
    fn = function(o) aic().submit({ range = o.range, line1 = o.line1, line2 = o.line2 }) end,
    range = true,
    desc = 'submit the doc (or range) through a prompt template, with preview',
  },
  ['submit-now'] = {
    fn = function(o) aic().submit({ range = o.range, line1 = o.line1, line2 = o.line2, now = true }) end,
    range = true,
    desc = 'submit now (interrupts the running tool)',
  },
  build = {
    fn = function(o)
      aic().build({ prompt = o.args, range = o.range, line1 = o.line1, line2 = o.line2, bang = o.bang })
    end,
    nargs = '?',
    range = true,
    bang = true,
    complete = function(lead) return require('aic.submit').complete_build(lead) end,
    desc = 'build what the concept doc says and the code does not do yet (or the range) with a template that '
      .. 'takes concepts (build, plan, grill, optimize), with preview; ! sends now',
  },
  preview = {
    fn = function() aic().preview() end,
    desc = 'reopen a prompt that was not sent (left, refused or waiting); several: pick one',
  },
  worker = {
    fn = function() aic().worker() end,
    desc = "bring your tmux to the worker's window (the one that asks something first)",
  },
  accept = { fn = function() aic().accept() end, desc = 'accept every change the AI made that is in scope, as shown' },
  hold = { fn = function() aic().hold() end, desc = 'hold the worker' },
  ['grant-end'] = {
    fn = function() aic().grant_end() end,
    desc = 'end the write grants of plan/grill sends now (the statusline shows ✎doc while one is live or waiting)',
  },
  continue = { fn = function(o) aic().continue(o.args) end, nargs = '*', desc = 'release hold [with message]' },
  skill = { fn = function() aic().skill() end, desc = 'install the aic-prompts skill (run /aic-prompts in the worker)' },
  compile = { fn = function() aic().compile() end, desc = 'compile the current doc' },
  fix = {
    fn = function(o) aic().fix({ range = o.range, line1 = o.line1, line2 = o.line2, reopen = o.bang }) end,
    range = true,
    bang = true,
    desc = 'the compiler proposes fixes to the doc (or range); ! shows the last ones',
  },
  ask = { fn = function() aic().ask() end, desc = 'ask about the thing under the cursor' },
  ['ask-template'] = {
    fn = function(o) aic().ask_template(o.args) end,
    nargs = '?',
    desc = 'the compiler template for questions and ask-at-cursor (ask = default)',
  },
  ['last-answer'] = { fn = function() require('aic.ask').reopen() end, desc = 'reopen the last compiler answer' },
  ['what-if'] = { fn = function() aic().whatif() end, desc = 'what-if on the node under the cursor' },
  chat = { fn = function(o) aic().chat(o.args) end, nargs = '+', desc = 'send a chat message' },
  blame = { fn = function() aic().blame() end, desc = 'the AI turn and change that wrote this line (float)' },
  ['blame-show'] = { fn = function() aic().blame_show() end, desc = "show this line's turn in aigource" },
  ['blame-lines'] = { fn = function() aic().blame_lines() end, desc = "every range of this line's turn -> quickfix list" },
  attach = { fn = function() aic().attach() end, desc = 'pick the worker session' },
  diagnostics = { fn = function() aic().diagnostics() end, desc = 'load compile diagnostics into the quickfix list' },
  ['next-unseen'] = { fn = function() aic().next_unseen(1) end, desc = 'jump to the next unseen trace node' },
  ['prev-unseen'] = { fn = function() aic().next_unseen(-1) end, desc = 'jump to the previous unseen trace node' },
  ['next-touched'] = { fn = function() aic().next_touched(1) end, desc = 'next AI run in this file' },
  ['prev-touched'] = { fn = function() aic().next_touched(-1) end, desc = 'previous AI run in this file' },
  refresh = { fn = function() aic().refresh() end, desc = 're-resolve the session and reload files' },
  usage = { fn = function() aic().usage() end, desc = 'context/cost usage, quota, compact' },
  readers = { fn = function() aic().readers() end, desc = 'the reader extensions active here and why (aic readers)' },
  compact = {
    fn = function(o) aic().compact(o.args, false) end,
    nargs = '1',
    complete = which({ 'compile', 'ask', 'worker' }),
    desc = 'compact a session (compile|ask|worker)',
  },
  reset = {
    fn = function(o) aic().compact(o.args, true) end,
    nargs = '1',
    complete = which({ 'compile', 'ask' }),
    desc = 'reset a compiler session (compile|ask)',
  },
  touch = {
    fn = function(o) aic().touch(o.args) end,
    nargs = '?',
    complete = function(lead) return require('aic.explore').complete_concepts(lead) end,
    desc = 'what changing a concept touches (default: the concept, or the code, under the cursor)',
  },
  graph = {
    fn = function(o) aic().graph(o.args) end,
    nargs = '?',
    complete = function(lead) return require('aic.explore').complete_code(lead) end,
    desc = 'the code graph of a concept or unit (default: under the cursor, else the whole project)',
  },
  tests = {
    fn = function(o) aic().tests(o.args) end,
    nargs = '?',
    complete = function(lead) return require('aic.explore').complete_code(lead) end,
    desc = 'the tests that reach a concept or code (default: under the cursor; a test: what it reaches)',
  },
  find = {
    fn = function(o) aic().find(o.args, o.bang) end,
    nargs = '*',
    bang = true,
    desc = 'the concepts that answer a question (a model call); ! shows the last result again',
  },
  hover = { fn = function() aic().hover() end, desc = 'the concept on the cursor line: status, note, touch, graph' },
  expand = {
    fn = function(o) aic().expand(o.args, o.bang) end,
    nargs = '*',
    bang = true,
    complete = function(lead)
      local names = require('aic.explore').complete_concepts(lead)
      return ('--fresh'):sub(1, #lead) == lead and vim.list_extend({ '--fresh' }, names) or names
    end,
    desc = "the model proposes a concept's children from its code (the cursor's, or CONCEPT): pick them in a "
      .. 'float; ! inserts them at once; --fresh asks again rather than reuse the last proposal',
  },
  run = {
    fn = function(o) aic().run(o.args) end,
    nargs = '*',
    complete = function(lead, line) return require('aic.run').complete(lead, line) end,
    desc = "the start file's commands: pick one in a float, or run NAME [ARGS...]",
  },
  turn = {
    fn = function(o) aic().turn(o.args) end,
    nargs = '?',
    desc = 'what the AI did in its last turn (or turn N), by concept: pick one to go there and decide on it',
  },
  help = {
    fn = function(o) aic().help(o.args) end,
    nargs = '?',
    complete = function(lead) return aic().help_topics(lead) end,
    desc = 'the manual (:help aic, or aic-TOPIC) in this window',
  },
}

local names = vim.tbl_keys(subs)
table.sort(names)

-- Edit distance (for "closest" in the unknown-subcommand error).
local function distance(a, b)
  local prev = {}
  for j = 0, #b do
    prev[j] = j
  end
  for i = 1, #a do
    local cur = { [0] = i }
    for j = 1, #b do
      cur[j] = math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a:sub(i, i) == b:sub(j, j) and 0 or 1))
    end
    prev = cur
  end
  return prev[#b]
end

local function fail(msg)
  vim.notify('aic: ' .. msg, vim.log.levels.ERROR, { title = 'aic' })
end

local function dispatch(o)
  local word, rest = o.args:match('^(%S+)%s*(.*)$')
  if word and word:sub(1, 1) == '"' then -- (`:Aic " note`: a comment, as after any command without args)
    word, rest = nil, ''
  end
  if not word then
    if o.range > 0 then
      return fail('E481: No range allowed')
    end
    return aic().open()
  end
  local bang = word:sub(-1) == '!'
  local name = bang and word:sub(1, -2) or word
  local s = subs[name]
  if not s then
    local close = vim.tbl_filter(function(n)
      return n:find(name, 1, true) or distance(n, name) <= math.max(2, math.floor(#name / 3))
    end, names)
    return fail(('no subcommand %q%s'):format(name, #close > 0 and ('; closest: ' .. table.concat(close, ', '))
      or ('; subcommands: ' .. table.concat(names, ', '))))
  end
  local nargs = s.nargs or '0'
  if o.range > 0 and not s.range then
    return fail('E481: No range allowed: ' .. name)
  elseif bang and not s.bang then
    return fail('E477: No ! allowed: ' .. name)
  elseif nargs == '0' and rest ~= '' and rest:sub(1, 1) ~= '"' then
    return fail('E488: Trailing characters: ' .. rest)
  elseif (nargs == '+' or nargs == '1') and rest == '' then
    return fail('E471: Argument required: ' .. name)
  end
  s.fn({ args = rest, bang = bang, range = o.range, line1 = o.line1, line2 = o.line2 })
end

-- Completion: subcommands first (after any range), then the subcommand's own.
local function complete(lead, line, pos)
  local after = line:sub(1, pos):match('Aic%s+(.*)$')
  if not after then
    return {}
  end
  local word, rest = after:match('^(%S*)%s+(.*)$')
  if not word then
    return starting(lead, names)
  end
  local s = subs[(word:gsub('!$', ''))]
  return s and s.complete and s.complete(lead, rest) or {}
end

vim.api.nvim_create_user_command('Aic', dispatch, {
  nargs = '*',
  range = true,
  complete = complete,
  desc = 'aic: with no argument, show the last aic view in this window; else a subcommand (:Aic run, :Aic submit...)',
})

local map = vim.keymap.set
local function plug(name, rhs, modes)
  map(modes or 'n', '<Plug>(aic-' .. name .. ')', rhs, { silent = true })
end
plug('open', '<Cmd>Aic<CR>')
plug('toggle', '<Cmd>Aic toggle<CR>')
plug('history', '<Cmd>Aic history<CR>')
plug('questions', '<Cmd>Aic questions<CR>')
plug('docs', '<Cmd>Aic docs<CR>')
plug('doc', '<Cmd>Aic doc<CR>')
plug('doc-new', '<Cmd>Aic doc-new<CR>')
plug('prompts', '<Cmd>Aic prompts<CR>')
plug('submit', '<Cmd>Aic submit<CR>')
plug('submit', ':Aic submit<CR>', 'x')
plug('submit-now', '<Cmd>Aic submit-now<CR>')
plug('submit-now', ':Aic submit-now<CR>', 'x')
plug('build', function() aic().build({ pick = true }) end)
plug('build', function() -- (the visual lines, then out of visual mode)
  local a, b = vim.fn.line('v'), vim.fn.line('.')
  vim.api.nvim_feedkeys(vim.keycode('<Esc>'), 'nx', false)
  aic().build({ pick = true, range = 2, line1 = math.min(a, b), line2 = math.max(a, b) })
end, 'x')
plug('hold', '<Cmd>Aic hold<CR>')
plug('grant-end', '<Cmd>Aic grant-end<CR>')
plug('continue', '<Cmd>Aic continue<CR>')
plug('compile', '<Cmd>Aic compile<CR>')
plug('fix', '<Cmd>Aic fix<CR>')
plug('fix', ':Aic fix<CR>', 'x')
plug('ask', '<Cmd>Aic ask<CR>')
plug('whatif', '<Cmd>Aic what-if<CR>')
plug('ask-template', '<Cmd>Aic ask-template<CR>')
plug('last-answer', '<Cmd>Aic last-answer<CR>')
plug('blame', '<Cmd>Aic blame<CR>')
plug('blame-show', '<Cmd>Aic blame-show<CR>')
plug('blame-lines', '<Cmd>Aic blame-lines<CR>')
plug('attach', '<Cmd>Aic attach<CR>')
plug('diagnostics', '<Cmd>Aic diagnostics<CR>')
plug('next-unseen', '<Cmd>Aic next-unseen<CR>')
plug('prev-unseen', '<Cmd>Aic prev-unseen<CR>')
plug('next-touched', '<Cmd>Aic next-touched<CR>')
plug('prev-touched', '<Cmd>Aic prev-touched<CR>')
plug('turn', '<Cmd>Aic turn<CR>')
plug('accept', '<Cmd>Aic accept<CR>')
plug('preview', '<Cmd>Aic preview<CR>')
plug('worker', '<Cmd>Aic worker<CR>')
plug('usage', '<Cmd>Aic usage<CR>')
plug('run', '<Cmd>Aic run<CR>')
plug('touch', '<Cmd>Aic touch<CR>')
plug('find', '<Cmd>Aic find<CR>')
plug('graph', '<Cmd>Aic graph<CR>')
plug('tests', '<Cmd>Aic tests<CR>')
plug('hover', '<Cmd>Aic hover<CR>')
plug('expand', '<Cmd>Aic expand<CR>')
plug('expand-quick', '<Cmd>Aic expand!<CR>')
plug('line-diagnostics', function()
  require('aic.doc').line_diagnostics()
end)
plug('follow', function()
  aic().follow()
end)
