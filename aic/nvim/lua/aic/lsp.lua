-- aic as a language server for concept docs (.aic/docs/<name>.aic), inside Neovim: no process, no model
-- call. It answers from the buffer and aic's index; `handlers` is all it does (config: `lsp = false`: none).
local anchors = require('aic.anchors')
local config = require('aic.config')
local explore = require('aic.explore')
local state = require('aic.state')
local util = require('aic.util')

local api = vim.api
local M = {}

M.max_anchors = 200 -- `@` completion offers this many; typing on asks again

local Kind = vim.lsp.protocol.CompletionItemKind
local SYMBOL_KIND = { def = Kind.Function, class = Kind.Class, name = Kind.Variable }
local CAPABILITIES = {
  positionEncoding = 'utf-8', -- (Neovim offers it: every character below is a byte column)
  textDocumentSync = { openClose = true, change = vim.lsp.protocol.TextDocumentSyncKind.Incremental },
  completionProvider = { triggerCharacters = { '@', '/', '.' } },
  referencesProvider = true,
  codeActionProvider = true,
  documentSymbolProvider = true,
}

-- `fn`, with an error in it replied as an LSP error: never thrown into what you type.
local function guarded(reply, fn)
  return function(...)
    local ok, err = pcall(fn, ...)
    if not ok then
      reply({ code = vim.lsp.protocol.ErrorCodes.InternalError, message = 'aic: ' .. tostring(err) })
    end
  end
end

-- The doc a request is about, as its buffer has it now: { buf, uri, lines, root, name, idx (maybe nil) }.
local function doc_of(uri)
  local file = vim.uri_to_fname(uri)
  local d = { uri = uri, buf = vim.uri_to_bufnr(uri), name = file:match('/%.aic/docs/([^/]+)%.aic$'),
    root = state.find_root(vim.fs.dirname(file)) }
  d.lines = api.nvim_buf_get_lines(d.buf, 0, -1, false)
  d.idx = explore.index(d.root, d.name)
  return d
end

local function range(l1, c1, l2, c2)
  return { start = { line = l1, character = c1 }, ['end'] = { line = l2, character = c2 } }
end

-- A line without its `// note`.
local function code_of(line)
  local s = line:find('//', 1, true)
  while s and s > 1 and not line:sub(s - 1, s - 1):match('%s') do -- (`http://` is no note)
    s = line:find('//', s + 2, true)
  end
  return s and line:sub(1, s - 1) or line
end

local function is_shape(node)
  return node.name:sub(1, 1) == '{'
end

-- Where a concept's name is on its line.
local function name_range(d, node)
  local s, e = d.lines[node.line]:find(node.name, 1, true)
  return range(node.line - 1, s - 1, node.line - 1, e)
end

-- The `@NAME`s of a line: { s (1-based), e, name }.
local function refs(line)
  local out = {}
  for s, name in line:gmatch('()@%$?([%w_][%w_%.]*)') do
    if s == 1 or not line:sub(s - 1, s - 1):match('[%w_]') then
      name = name:match('^(.*[^%.])')
      table.insert(out, { s = s, e = select(2, line:find(name, s, true)), name = name })
    end
  end
  return out
end

---------------------------------------------------------------------------
-- completion

-- `@...`: the doc's settings, then what the anchors' omnifunc offers.
local function anchor_items(d, typed, paths)
  local settings, items = anchors.settings(d.lines), {}
  for _, name in ipairs(vim.fn.sort(vim.tbl_keys(settings))) do
    if name:lower():find(typed:lower(), 1, true) then
      table.insert(items, { label = '@' .. name, kind = Kind.Property, detail = settings[name].value })
    end
  end
  for i, c in ipairs(anchors.candidates(typed, paths)) do
    if i > M.max_anchors then
      break
    end
    table.insert(items, { label = c.word, kind = c.word:sub(-1) == '/' and Kind.Folder or Kind.File })
  end
  return items
end

-- Inside `{ }`: the field names of the doc's other `{ }` lines.
local function field_items(d, lnum)
  local names, in_settings = {}, {}
  for name, s in pairs(anchors.settings(d.lines)) do -- (their values may have commas: not read as fields)
    in_settings[s.line] = true
    names[name] = s.line ~= lnum or nil
  end
  for i, l in ipairs(d.lines) do
    if i ~= lnum and not in_settings[i] and l:match('^%s*{') then
      for name in code_of(l):gmatch('[{,]%s*(%$?[%w_][%w_%.]*)') do
        names[name] = true
      end
    end
  end
  return vim.tbl_map(function(name)
    return { label = name, kind = Kind.Field }
  end, vim.fn.sort(vim.tbl_keys(names)))
end

-- A concept's name: the app's code that no concept covers yet, then the names the doc has.
local function name_items(d, lnum)
  local items, covered, seen = {}, {}, {}
  for _, c in ipairs(d.idx and d.idx.concepts or {}) do
    for _, id in ipairs(c.code or {}) do
      covered[id] = true
    end
  end
  for _, s in ipairs(d.idx and d.idx.symbols or {}) do
    if s.id and not covered[s.id] and not s.test and (s.symbol or '') ~= '' then
      table.insert(items, { label = s.symbol, kind = SYMBOL_KIND[s.kind] or Kind.Function, detail = s.id,
        documentation = s.what })
    end
  end
  for _, n in ipairs(explore.tree(d.lines)) do
    if n.line ~= lnum and not is_shape(n) and not seen[n.name] then
      seen[n.name] = true
      table.insert(items, { label = n.name, kind = Kind.Reference, detail = n.path })
    end
  end
  return items
end

local function completion(p, reply)
  local d, pos = doc_of(p.textDocument.uri), p.position
  local lnum = pos.line + 1
  local before = (d.lines[lnum] or ''):sub(1, pos.character)
  -- The items replace what is typed from 0-based column `from`, and stay in this order.
  local function answer(items, from, incomplete)
    for i, it in ipairs(items) do
      it.filterText, it.sortText = it.label, ('%05d'):format(i)
      it.textEdit = { newText = it.label, range = range(pos.line, from, pos.line, pos.character) }
    end
    reply(nil, { isIncomplete = incomplete or false, items = items })
  end
  local at = anchors.start_of(before)
  if at then
    return anchors.project_paths(guarded(reply, function(paths)
      answer(anchor_items(d, before:sub(at + 2), paths), at, true)
    end))
  elseif code_of(before) ~= before then
    return answer({}, 0)
  end
  local field = before:match('{[^}]*$') and before:match('[{,]%s*()%$?[%w_%.]*$')
  if field then
    return answer(field_items(d, lnum), field - 1)
  end
  local name = before:match('^%s*()[^%s/{}]*$')
  answer(name and name_items(d, lnum) or {}, (name or 1) - 1)
end

---------------------------------------------------------------------------
-- references

-- The setting under 0-based column `col` of line `lnum`: an `@NAME` that is no anchor, or a key under settings.
local function setting_at(d, settings, lnum, col)
  local line = d.lines[lnum] or ''
  for _, r in ipairs(refs(line)) do
    if r.s - 1 <= col and col < r.e and (settings[r.name] or not anchors.anchor_at(line, col)) then
      return r.name
    end
  end
  for name, s in pairs(settings) do
    if s.line == lnum and s.col <= col and col <= s.col + #name then
      return name
    end
  end
end

-- Each location says what it is (`aic`), for the picker: a code span, a test, a setting or a doc line.
local function references(p, reply)
  local d, lnum = doc_of(p.textDocument.uri), p.position.line + 1
  local out, seen = {}, {}
  local function add(what, uri, r)
    local at = uri .. ':' .. r.start.line
    if not seen[at] then
      seen[at] = true
      table.insert(out, { uri = uri, range = r, aic = what })
    end
  end
  local function add_code(what, spans)
    for _, s in ipairs(spans or {}) do
      if s.file and s.start then
        add(what, vim.uri_from_fname(d.root .. '/' .. s.file), range(s.start - 1, 0, s['end'] or s.start, 0))
      end
    end
  end
  local settings = anchors.settings(d.lines)
  local name = setting_at(d, settings, lnum, p.position.character)
  if name then
    local set = settings[name]
    if set then
      add('setting', d.uri, range(set.line - 1, set.col, set.line - 1, set.col + #name))
    end
    for i, l in ipairs(d.lines) do
      for _, r in ipairs(refs(l)) do
        if r.name == name then
          add('doc', d.uri, range(i - 1, r.s - 1, i - 1, r.e))
        end
      end
    end
    return reply(nil, out)
  end
  local node = explore.node_at(d.lines, lnum)
  local entry = node and explore.entry(d.idx, node)
  if entry then
    local impact = explore.impact(d.idx, entry)
    add_code('code', impact.code)
    add_code('test', impact.tests)
  end
  for _, n in ipairs(node and explore.tree(d.lines) or {}) do
    if n.name == node.name and n.line ~= node.line then
      add('doc', d.uri, name_range(d, n))
    end
  end
  reply(nil, out)
end

---------------------------------------------------------------------------
-- code actions

-- The concepts on lines l1..l2 (a `{ }` or `//` line: the concept it belongs to).
local function concepts_on(d, l1, l2)
  local out, seen = {}, {}
  local function add(n)
    if n and not seen[n.key] then
      seen[n.key] = true
      table.insert(out, n)
    end
  end
  if l1 < l2 then
    for _, n in ipairs(explore.tree(d.lines)) do
      if n.line >= l1 and n.line <= l2 then
        add(is_shape(n) and n.parent or n)
      end
    end
  end
  if #out == 0 then
    add(explore.node_at(d.lines, l1))
  end
  return out
end

-- What building `nodes` touches, in words, and how many tests reach them.
local function counts(d, nodes)
  local ids, picked, entries = { code = {}, tests = {}, shared = {} }, {}, {}
  for _, node in ipairs(nodes) do
    local e = explore.entry(d.idx, node)
    if e then
      table.insert(entries, e)
      picked[e.key or e] = true
    end
  end
  for _, e in ipairs(entries) do
    for what, list in pairs(explore.impact(d.idx, e)) do
      for _, x in ipairs(list) do
        ids[what][x.id or x.key or x] = not picked[x.key] or nil -- (picked too: not another concept)
      end
    end
  end
  if #entries == 0 then
    return 'not compiled yet', 0
  end
  local n, missing = vim.tbl_map(vim.tbl_count, ids), #nodes - #entries
  return ('code: %d, tests: %d, shares code with: %d%s'):format(n.code, n.tests, n.shared,
    missing > 0 and (', not compiled yet: %d'):format(missing) or ''), n.tests
end

local function code_actions(p, reply)
  local d, r = doc_of(p.textDocument.uri), p.range
  local l1, l2 = r.start.line + 1, r['end'].line + 1
  if l2 > l1 and r['end'].character == 0 then
    l2 = l2 - 1
  end
  local nodes, out = concepts_on(d, l1, l2), {}
  if #nodes == 0 then
    return reply(nil, out)
  end
  local function add(title, command, ...)
    table.insert(out, { title = title, command = { title = title, command = command, arguments = { ... } } })
  end
  local one = #nodes == 1 and nodes[1]
  local entry = one and explore.entry(d.idx, one)
  local words, tests = counts(d, nodes)
  local first, last = math.huge, 0
  for _, n in ipairs(nodes) do
    first, last = math.min(first, n.line), math.max(last, n.line)
  end
  add(('Build %s (%s)'):format(one and one.name or (#nodes .. ' concepts'), words), 'aic.build', first, last)
  if entry and #(entry.code or {}) > 0 then
    add(('Expand %s from its code (asks the model)'):format(one.name), 'aic.expand', one.line)
  end
  if one and tests > 0 then
    add(('Show the tests that reach %s (%d)'):format(one.name, tests), 'aic.tests', one.key) -- (as the doc has it now: so the CLI reads names)
  end
  require('aic.turn').code_actions(out, d.buf, l1, l2, p.context)
  reply(nil, out)
end

-- What a picked action runs, in Neovim: aic's own commands, with their previews.
local commands = {
  ['aic.build'] = function(c)
    require('aic').build({ range = 2, line1 = c.arguments[1], line2 = c.arguments[2] })
  end,
  ['aic.expand'] = function(c)
    api.nvim_win_set_cursor(0, { c.arguments[1], api.nvim_win_get_cursor(0)[2] }) -- (it expands the cursor's concept)
    require('aic').expand('')
  end,
  ['aic.tests'] = function(c)
    explore.tests(c.arguments[1])
  end,
  ['aic.review'] = function(c)
    c.arguments[1]()
  end,
}

---------------------------------------------------------------------------
-- symbols

local function document_symbols(p, reply)
  local d = doc_of(p.textDocument.uri)
  local nodes, top, made = explore.tree(d.lines), {}, {}
  local Symbol = vim.lsp.protocol.SymbolKind
  for i, n in ipairs(nodes) do
    local j = i + 1
    while nodes[j] and nodes[j].indent > n.indent do
      j = j + 1
    end
    -- its branch: up to the next concept, without the blank lines and the notes of others before that
    local last = nodes[j] and nodes[j].line - 1 or #d.lines
    while last > n.line and (not d.lines[last]:find('%S') or explore.indent(d.lines[last]) <= n.indent) do
      last = last - 1
    end
    local has_children = nodes[i + 1] and nodes[i + 1].parent == n
    made[n] = { name = n.name, detail = (explore.entry(d.idx, n) or {}).status,
      kind = is_shape(n) and Symbol.Struct or has_children and Symbol.Module or Symbol.Function,
      range = range(n.line - 1, 0, last - 1, #d.lines[last]), selectionRange = name_range(d, n) }
    local parent = n.parent and made[n.parent]
    if parent then
      parent.children = parent.children or {}
    end
    table.insert(parent and parent.children or top, made[n])
  end
  reply(nil, top)
end

---------------------------------------------------------------------------
-- checks: plain rules about the text (what the code says is the compile's to judge)

local function check(d)
  local out = {}
  local function warn(r, msg)
    table.insert(out, { range = r, message = msg, severity = vim.diagnostic.severity.WARN, source = 'aic check' })
  end
  local first, open = {}, {} -- parent -> name -> line; the indents a line may go back to
  for _, n in ipairs(explore.tree(d.lines)) do
    local under = first[n.parent or 0] or {}
    first[n.parent or 0] = under
    if under[n.name] and not is_shape(n) then
      warn(name_range(d, n), ('%s is already on line %d, under the same parent'):format(n.name, under[n.name]))
    end
    under[n.name] = under[n.name] or n.line
    local above = open[#open]
    while #open > 0 and open[#open] > n.indent do
      table.remove(open)
    end
    if above and n.indent > 0 and n.indent < above and open[#open] ~= n.indent then
      warn(name_range(d, n), 'this indentation matches no level above')
    end
    if open[#open] ~= n.indent then
      table.insert(open, n.indent)
    end
  end
  local settings, style = anchors.settings(d.lines), nil
  for i, line in ipairs(d.lines) do
    local code, blank = code_of(line), line:match('^%s*')
    if blank ~= '' and blank ~= line and style ~= 'told' then
      style = style or blank:sub(1, 1)
      if blank:find(style == '\t' and ' ' or '\t', 1, true) then
        warn(range(i - 1, 0, i - 1, #blank), 'tabs and spaces are mixed in this doc\'s indentation')
        style = 'told' -- (once: the first line that differs)
      end
    end
    local valid -- the line's anchors, looked up only if some `@NAME` is no setting
    for _, r in ipairs(refs(code)) do
      if not settings[r.name] then
        valid = valid or anchors.all(code)
        if not vim.iter(valid):any(function(a) return a.s <= r.s and r.s <= a.e end) then
          warn(range(i - 1, r.s - 1, i - 1, r.e), ('@%s: no such setting (under `settings`) or anchor'):format(r.name))
        end
      end
    end
    local braces = {}
    for at, c in code:gmatch('()([{}])') do
      if c == '{' then
        table.insert(braces, at)
      else
        table.remove(braces)
      end
    end
    if braces[1] then
      warn(range(i - 1, braces[1] - 1, i - 1, #code), 'this { is not closed on its line')
    end
  end
  return out
end

---------------------------------------------------------------------------
-- the server

local handlers = {
  initialize = function(_, reply)
    reply(nil, { capabilities = CAPABILITIES, serverInfo = { name = 'aic' } })
  end,
  shutdown = function(_, reply)
    reply(nil, vim.NIL)
  end,
  ['textDocument/completion'] = completion,
  ['textDocument/references'] = references,
  ['textDocument/codeAction'] = code_actions,
  ['textDocument/documentSymbol'] = document_symbols,
}

local function log(err)
  vim.lsp.log.error(err.message)
end

-- A server in this process that answers with `handlers` (turn.lua has its own, for code buffers).
function M.server(dispatchers, handlers)
  local closing, id, changed = false, 0, {}
  local check_soon, stop = util.debounce(config.options.debounce, guarded(log, function()
    local uris = vim.tbl_keys(changed)
    changed = {}
    for _, uri in ipairs(uris) do
      if api.nvim_buf_is_loaded(vim.uri_to_bufnr(uri)) then
        dispatchers.notification('textDocument/publishDiagnostics', { uri = uri, diagnostics = check(doc_of(uri)) })
      end
    end
  end))
  local function close()
    if not closing then
      closing = true
      stop()
      dispatchers.on_exit(0, 0)
    end
  end
  return {
    request = function(method, params, callback, answered)
      id = id + 1
      local this = id
      local reply = vim.schedule_wrap(function(err, result) -- (after request() returned its id: clients match it)
        if answered then
          answered(this)
        end
        callback(err, result)
      end)
      guarded(reply, handlers[method] or function()
        error('no ' .. method, 0)
      end)(params, reply)
      return true, id
    end,
    notify = function(method, params)
      if method == 'textDocument/didOpen' or method == 'textDocument/didChange' then
        changed[params.textDocument.uri] = true
        check_soon()
      elseif method == 'textDocument/didClose' then
        changed[params.textDocument.uri] = nil
      elseif method == 'exit' then
        close()
      end
      return true
    end,
    is_closing = function()
      return closing
    end,
    terminate = close,
  }
end

---------------------------------------------------------------------------
-- gr, and attaching

local RANK = { code = 1, test = 2, setting = 3, doc = 4 }

-- gr: where the concept (or `@NAME`) under the cursor is used: pick one, it opens in this window.
function M.references()
  local function show(list)
    local items = {}
    for i, it in ipairs(list.items) do -- (Neovim sorted them by file: back to code, tests, doc)
      local what = type(it.user_data) == 'table' and it.user_data.aic
      table.insert(items, { it = it, what = what or 'ref', at = (RANK[what] or 5) * 1e6 + i })
    end
    table.sort(items, function(a, b)
      return a.at < b.at
    end)
    vim.ui.select(items, {
      prompt = 'aic: references',
      format_item = function(x)
        return ('%-7s %s:%d  %s'):format(x.what, vim.fn.fnamemodify(x.it.filename, ':.'), x.it.lnum, vim.trim(x.it.text))
      end,
    }, function(x)
      if x and api.nvim_buf_get_name(0) == x.it.filename then -- (this doc: no :edit, it may be unsaved)
        vim.cmd("normal! m'")
        api.nvim_win_set_cursor(0, { x.it.lnum, x.it.col - 1 })
        vim.cmd('normal! zv')
      elseif x then
        require('aic.view').open_code(x.it.filename, x.it.lnum)
      end
    end)
  end
  vim.lsp.buf.references(nil, { on_list = show })
end

-- A client's on_attach may map over aic's keys (lsp-zero does): put back those aic had set, and add gr.
local function keep_keys(buf)
  if vim.b[buf].aic_lsp_keys then
    return
  end
  vim.b[buf].aic_lsp_keys = true
  local own = {}
  api.nvim_buf_call(buf, function()
    for _, lhs in ipairs({ 'gd', 'K', 'gt' }) do
      local m = vim.fn.maparg(lhs, 'n', false, true)
      if m.buffer == 1 and (m.desc or ''):match('^aic: ') then
        table.insert(own, m)
      end
    end
  end)
  api.nvim_create_autocmd('LspAttach', { buffer = buf, callback = vim.schedule_wrap(function()
    if not api.nvim_buf_is_loaded(buf) then
      return
    end
    api.nvim_buf_call(buf, function()
      for _, m in ipairs(own) do
        vim.fn.mapset('n', false, m)
      end
    end)
    if config.options.keymaps then
      vim.keymap.set('n', 'gr', M.references, { buffer = buf, nowait = true, desc = 'aic: references: code, tests, doc' })
    end
  end) })
end

-- Start (or join) the project's server for concept doc `buf` (called by doc.attach).
function M.attach(buf)
  local root = api.nvim_buf_is_loaded(buf) and state.find_root(vim.fs.dirname(api.nvim_buf_get_name(buf)))
  if not root then
    return
  end
  keep_keys(buf)
  vim.lsp.start({ name = 'aic', root_dir = root, cmd = function(d) return M.server(d, handlers) end,
     commands = commands }, { bufnr = buf })
end

return M
