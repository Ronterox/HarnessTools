-- Ask-at-cursor and what-if: build a context file, run `aic ask`, show a float.
local backend = require('aic.backend')
local state = require('aic.state')
local util = require('aic.util')

local api = vim.api
local M = {
  template = nil, -- the compiler template questions and ask-at-cursor use (nil: the default `ask`)
}

-- `--template NAME` for `aic ask`, when one is chosen.
function M.template_args()
  return M.template and { '--template', M.template } or {}
end

-- :Aic ask-template [name]: choose the compiler template (`task: ask`) for
-- questions and ask-at-cursor; `ask` goes back to the default.
function M.choose_template(name)
  local function set(n)
    M.template = (n and n ~= '' and n ~= 'ask') and n or nil
    util.notify('aic: questions use the ' .. (M.template or 'ask') .. ' template')
    require('aic.chat').render()
  end
  name = name and vim.trim(name) or ''
  backend.run({ 'prompts', '--compiler', '--json' }, state.root, function(ok, out, err)
    local list = ok and util.decode(out)
    if type(list) ~= 'table' then
      util.notify(util.oneline('aic prompts failed: ' .. util.cli_err(out, err)), vim.log.levels.ERROR)
      return
    end
    if name ~= '' then -- named: it must be an ask template
      for _, t in ipairs(list) do
        if t.name == name and t.task == 'ask' and not t.error then
          return set(name)
        end
      end
      util.notify('aic: no usable ask template ' .. name .. ' (:Aic prompts lists them)', vim.log.levels.ERROR)
      return
    end
    local items = vim.tbl_filter(function(t)
      return t.task == 'ask' or t.error ~= nil
    end, list)
    vim.ui.select(items, {
      prompt = 'aic: ask with',
      format_item = function(t)
        if t.error then
          return ('[%s] %s  (broken: %s)'):format(t.source, t.name, util.oneline(t.error))
        end
        local cur = t.name == (M.template or 'ask') and '* ' or '  '
        local desc = vim.fn.strcharpart(util.oneline(t.description or ''), 0, 80)
        return ('%s[%s] %s — %s'):format(cur, t.source, t.name, desc)
      end,
    }, function(t)
      if not t then
        return
      elseif t.error then
        util.notify('aic: ' .. t.error, vim.log.levels.ERROR)
        return
      end
      set(t.name)
    end)
  end)
end

local function excerpt(buf, line)
  local n = api.nvim_buf_line_count(buf)
  local s, e = math.max(1, line - 10), math.min(n, line + 10)
  return table.concat(api.nvim_buf_get_lines(buf, s - 1, e, false), '\n')
end

-- Context for the cursor position in the current buffer (PROTOCOL "Context file").
function M.context()
  local buf = api.nvim_get_current_buf()
  local line = api.nvim_win_get_cursor(0)[1]
  local trace = require('aic.trace')
  local chat = require('aic.chat')
  local doc = require('aic.doc')
  if trace.is_view(buf) then
    return { where = 'trace', event = trace.event_at(line) }
  end
  if vim.bo[buf].buftype == 'quickfix' then
    local wi = vim.fn.getwininfo(api.nvim_get_current_win())[1]
    local items = (wi and wi.loclist == 1) and vim.fn.getloclist(0) or vim.fn.getqflist()
    local it = items[line]
    if not it then
      return { where = 'diagnostic' }
    end
    local diag = type(it.user_data) == 'table' and it.user_data
      or { message = it.text, file = util.rel(state.root, vim.fn.bufname(it.bufnr)), line = it.lnum }
    return { where = 'diagnostic', diagnostic = diag }
  end
  if buf == chat.buf then
    return { where = 'chat', line = line, excerpt = excerpt(buf, line) }
  end
  local name = api.nvim_buf_get_name(buf)
  local rel = util.rel(state.root, name)
  local dn = doc.name_of(buf)
  if dn then
    return { where = 'doc', doc = dn, file = rel, line = line, excerpt = excerpt(buf, line) }
  end
  return { where = 'code', file = rel or name, line = line, excerpt = excerpt(buf, line) }
end

-- First fenced code block of `lines` (without the fences), else all of them.
function M.first_block(lines)
  local s
  for i, l in ipairs(lines) do
    if l:match('^%s*```') then
      if s then
        return vim.list_slice(lines, s + 1, i - 1)
      end
      s = i
    end
  end
  return lines
end

-- Append the answer's pseudocode to the current doc, save it, and preview it
-- through the `selection` template (:w in the preview sends).
function M.submit_answer(q, answer)
  local doc = require('aic.doc')
  -- The block's own heading names it; otherwise a neutral one. Never the
  -- question: it holds instructions meant for the compiler, not the worker.
  local block = M.first_block(answer)
  local heading = not (block[1] or ''):match('^#+%s') and '## From compiler' or nil
  local first, last, name = doc.append_section(heading, block, false)
  if not first then
    return
  end
  local buf = doc.bufnr(name)
  if buf then
    api.nvim_buf_call(buf, function()
      vim.cmd('silent write')
    end)
  end
  require('aic.submit').render({ prompt = 'selection', doc = name, line1 = first, line2 = last })
end

-- Show the answer float for question `q`.
-- `actions` = { key = { desc, fn(answer_lines, entry) } }; `S` and `Y` are
-- always added. Uppercase keys: lowercase ones would shadow yank/find motions.
-- `ctx`: what the question points at (nil: nothing); `--json` in `args`: the answer is in its `answer`.
function M.run(args, ctx, q, title, actions)
  actions = vim.tbl_extend('keep', actions, {
    S = {
      'append pseudocode to doc + preview submit',
      function(answer, entry)
        if entry.submitted then
          util.notify('aic: already appended to the doc; select those lines and <prefix>s to send them again')
          return
        end
        entry.submitted = true
        M.submit_answer(q, answer)
      end,
    },
    Y = {
      'yank pseudocode',
      function(answer)
        vim.fn.setreg('"', M.first_block(answer), 'l')
        util.notify('aic: yanked')
      end,
    },
  })
  local doc_name = require('aic.doc').current() -- before the float takes focus
  local buf, win = util.float({ '_thinking…_' }, { title = ' ' .. title .. ' ', filetype = 'markdown' })
  local entry = { q = q, title = title, actions = actions }
  M.attach(buf, win, entry)
  local cmd, tmp = { 'ask', '--doc', doc_name }, ctx and vim.fn.tempname() .. '.json'
  if tmp then
    util.write_file(tmp, vim.json.encode(ctx))
    vim.list_extend(cmd, { '--context-file', tmp })
  end
  if not vim.tbl_contains(args, '--whatif') and not vim.tbl_contains(args, '--fork') then
    vim.list_extend(cmd, M.template_args())
  end
  vim.list_extend(cmd, args)
  backend.run(cmd, state.root, function(ok, out, err, code)
    if tmp then
      os.remove(tmp)
    end
    state.refresh()
    if ok and vim.tbl_contains(args, '--json') then
      out = (util.decode(out) or {}).answer or out
    end
    if ok then
      entry.answer = util.split(vim.trim(out))
      M.last = entry -- reopen with :Aic last-answer after closing the float
      M.render(buf, entry)
    else
      util.set_lines(buf, util.split(('**aic ask failed (%s)**\n\n%s'):format(code, util.cli_err(out, err))))
    end
  end)
end

-- Action keys on an answer float (they wait for the answer to arrive).
function M.attach(buf, win, entry)
  require('aic.anchors').attach(buf)
  for key, a in pairs(entry.actions) do
    vim.keymap.set('n', key, function()
      if not entry.answer then
        util.notify('aic: no answer yet')
        return
      end
      -- close first: the action then runs in the window under the float
      if api.nvim_win_is_valid(win) then
        api.nvim_win_close(win, true)
      end
      a[2](entry.answer, entry)
    end, { buffer = buf, nowait = true, desc = 'aic: ' .. a[1] })
  end
end

function M.render(buf, entry)
  local hints = {}
  for key, a in pairs(entry.actions) do
    table.insert(hints, key .. ' ' .. a[1])
  end
  table.sort(hints)
  local shown = vim.list_extend({}, entry.answer)
  vim.list_extend(shown, { '', '---', '_q close · ' .. table.concat(hints, ' · ') .. '_' })
  util.set_lines(buf, shown)
  require('aic.anchors').highlight(buf)
end

-- Reopen the last answer (and its S/Y/P/F keys) after the float was closed.
function M.reopen()
  if not (M.last and M.last.answer) then
    util.notify('aic: no answer yet this session')
    return
  end
  local buf, win = util.float({ '' }, { title = ' ' .. M.last.title .. ' ', filetype = 'markdown' })
  M.attach(buf, win, M.last)
  M.render(buf, M.last)
end

local function with_root(fn)
  if not state.root then
    util.notify('aic: not active (run :Aic)', vim.log.levels.WARN)
    return
  end
  fn()
end

-- Ask about the thing under the cursor.
function M.ask()
  with_root(function()
    local ctx = M.context()
    vim.ui.input({ prompt = M.template and ('aic ask (' .. M.template .. '): ') or 'aic ask: ' }, function(q)
      if not q or vim.trim(q) == '' then
        return
      end
      M.run({ '--', q }, ctx, q, 'aic: ' .. q, {
        P = {
          'append to doc',
          function(answer)
            require('aic.doc').append_section('## Notes', answer, true)
          end,
        },
      })
    end)
  end)
end

-- What-if on the trace node (or anything) under the cursor.
function M.whatif()
  with_root(function()
    local ctx = M.context()
    vim.ui.input({ prompt = 'aic what-if — instead of what? ' }, function(q)
      if not q or vim.trim(q) == '' then
        return
      end
      M.run({ '--whatif', '--', q }, ctx, q, 'aic what-if: ' .. q, {
        F = {
          'fold into doc',
          function(answer)
            require('aic.doc').append_section('## What-if: ' .. q, answer, false)
          end,
        },
      })
    end)
  end)
end

return M
