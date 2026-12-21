-- :Aic touch / graph / tests / find / hover: the CLI's own coloured text (`--json --color
-- always`: its `text`) in one float, its ANSI colours turned into highlights, so terminal and
-- Neovim always show the same. From the float you walk the app: <CR>/gd jump to what is under
-- the cursor, t/r/gt replace the content with its touch / graph / tests, <BS> goes back.
-- `gt` (tests) and `K` (hover) are mapped buffer-locally in project buffers (M.attach).
local backend = require('aic.backend')
local config = require('aic.config')
local state = require('aic.state')
local util = require('aic.util')

local api = vim.api
local uv = vim.uv or vim.loop
local M = {
  views = {}, -- float buf -> its state { win, view, stack }
  last_find = nil, -- the last find result (a view), for :Aic find!
  finding = nil, -- the running find: { question, started }
}
local ns = api.nvim_create_namespace('aic-explore')
local H = { win = nil, buf = nil, req = nil } -- the hover (K)
-- aic read for a person: colour on (--color always), also when Neovim runs inside an agent's shell
local ENV = { CLAUDECODE = '', AIC_ROLE = '' }
local FOOTER = '<CR> go · t touch · r graph · gt tests · K hover · <BS> back · Q quickfix · q close'
local SKIP = { __pycache__ = true, node_modules = true, venv = true, env = true, instance = true, build = true,
  dist = true }

-- style.py's colours (its COLORS) -> highlight groups, by meaning
local SGR = {
  ['1'] = 'AicExploreName', ['2'] = 'AicExploreDim', ['2;3'] = 'AicExploreDim', ['36'] = 'AicExploreRef',
  ['1;36'] = 'AicExploreHead', ['1;32'] = 'AicExploreOk', ['32'] = 'AicExploreOk', ['33'] = 'AicExploreWarn',
  ['31'] = 'AicExploreBad', ['35'] = 'AicExploreData', ['1;35'] = 'AicExploreMethod', ['34'] = 'AicExploreUrl',
  ['2;3;34'] = 'AicExploreParam', ['1;38;5;9'] = 'AicExploreBad', ['1;38;5;11'] = 'AicExploreWarn',
  ['1;38;5;10'] = 'AicExploreOk', ['1;38;5;14'] = 'AicExploreRef', ['1;38;5;12'] = 'AicExploreName',
  ['38;5;9'] = 'AicExploreBad', ['38;5;10'] = 'AicExploreOk', ['38;5;173'] = 'AicExploreFile',
}
M.highlights = {
  AicExploreHead = 'Title', -- section names: code:, tests:, calls:
  AicExploreName = 'Function', -- symbols, a concept's own name
  AicExploreDim = 'Comment', -- paths to a name, asides (2 hops), kinds
  AicExploreRef = 'Number', -- :135-155, L12, (line 16), ->
  AicExploreOk = 'DiagnosticOk', -- ok, 2xx
  AicExploreWarn = 'DiagnosticWarn', -- to-build, 4xx
  AicExploreBad = 'DiagnosticError', -- mismatch, 5xx
  AicExploreData = 'Constant', -- table:notes, session:uid
  AicExploreMethod = 'Keyword', -- GET, POST
  AicExploreUrl = 'String', -- /auth/login
  AicExploreParam = 'Special', -- <int:note_id>
  AicExploreFile = 'Directory', -- auth.py, templates/login.html
  AicHoverKey = 'Title',
  AicHoverCode = 'Special',
  AicHoverBold = '@markup.strong',
  AicHoverEmph = '@markup.italic',
  AicHoverLink = 'Underlined',
  AicHoverUrl = 'Comment',
  AicHoverRule = 'FloatBorder',
}

function M.define_highlights()
  for name, link in pairs(M.highlights) do
    api.nvim_set_hl(0, name, { link = link, default = true })
  end
end
M.define_highlights() -- (loaded on first use: init.lua redefines them on ColorScheme from then on)

---------------------------------------------------------------------------
-- ANSI -> lines + highlights

-- `text` (SGR colours, maybe other escapes and control characters) -> lines, marks
-- ({ row (0-based), col, end_col, group }), starting at row `row0`.
function M.ansi(text, row0)
  local lines, marks, group = {}, {}, nil
  for raw in ((text or ''):gsub('\r\n', '\n') .. '\n'):gmatch('(.-)\n') do
    local out, len, i = {}, 0, 1
    while i <= #raw do
      local s, e, params = raw:find('^\27%[([%d;]*)m', i)
      if s then
        group = (params ~= '' and params ~= '0') and SGR[params] or nil
        i = e + 1
      elseif raw:sub(i, i) == '\27' then -- any other escape: CSI, OSC, or a lone ESC
        e = select(2, raw:find('^\27%[[0-?]*[ -/]*[@-~]', i)) or select(2, raw:find('^\27%].-\7', i))
          or select(2, raw:find('^\27%].-\27\\', i)) or i
        i = e + 1
      else
        local run = raw:match('^[^\27]+', i)
        i = i + #run
        run = run:gsub('\t', '    '):gsub('[%z\1-\31\127]', ''):gsub('\194[\128-\159]', '')
        if group and run ~= '' then
          table.insert(marks, { (row0 or 0) + #lines, len, len + #run, group })
        end
        table.insert(out, run)
        len = len + #run
      end
    end
    table.insert(lines, table.concat(out))
  end
  if #lines > 1 and lines[#lines] == '' then
    table.remove(lines)
  end
  return lines, marks
end

local function put(buf, lines, marks)
  util.set_lines(buf, lines)
  api.nvim_buf_clear_namespace(buf, ns, 0, -1)
  for _, m in ipairs(marks) do
    pcall(api.nvim_buf_set_extmark, buf, ns, m[1], m[2], m.opts or { end_col = m[3], hl_group = m[4] })
  end
end

---------------------------------------------------------------------------
-- the project, read from aic's files (no subprocess)

local cache = {} -- path -> { mtime, value }
local function cached_json(path)
  local st = uv.fs_stat(path)
  if not st then
    return nil
  end
  local c = cache[path]
  if c and c.mtime == st.mtime.sec .. '.' .. st.mtime.nsec then
    return c.value
  end
  local v = util.read_json(path)
  cache[path] = { mtime = st.mtime.sec .. '.' .. st.mtime.nsec, value = v }
  return v
end

local function index(root, doc)
  local i = root and doc and cached_json(root .. '/.aic/concepts/' .. doc .. '.index.json')
  return type(i) == 'table' and i or nil
end

local function concept_docs(root)
  local out = {}
  for name, t in vim.fs.dir(root .. '/.aic/docs') do
    local n = t == 'file' and name:match('^(.+)%.aic$')
    if n then
      table.insert(out, n)
    end
  end
  table.sort(out)
  return out
end

-- The concept docs whose index has code in file `rel`.
local function covering(root, rel)
  local out = {}
  for _, d in ipairs(concept_docs(root)) do
    for _, s in ipairs((index(root, d) or {}).symbols or {}) do
      if type(s) == 'table' and s.file == rel then
        table.insert(out, d)
        break
      end
    end
  end
  return out
end

local function indent(raw)
  local blank, n = raw:match('^[ \t]*'), 0
  if not blank:find('\t', 1, true) then
    return #blank
  end
  for c in blank:gmatch('.') do
    n = c == '\t' and (n + 4 - n % 4) or n + 1
  end
  return n
end

-- A concept doc's concepts, as aic's concepts.tree() reads them: { line, key, name, text, parent (node),
-- comment = { the line's own // text, then its // lines } }.
function M.tree(lines)
  local nodes, stack, seen = {}, {}, {}
  for i, raw in ipairs(lines) do
    local s = vim.trim(raw)
    if s ~= '' then
      local ind = indent(raw)
      if s:sub(1, 2) == '//' then
        for j = #stack, 1, -1 do
          if stack[j].indent < ind then
            table.insert(stack[j].node.comment, vim.trim(s:sub(3)))
            break
          end
        end
      else
        while #stack > 0 and stack[#stack].indent >= ind do
          table.remove(stack)
        end
        local parent = stack[#stack] and stack[#stack].node
        local name = s:match('^[-*+#>%s]*({.*})') or s:match('^[-*+#>%s]*([^%s/]+)') or s
        if name:sub(1, 1) ~= '{' then
          name = name:match('^(.*[^:,;%.])') or name
        end
        local path = (parent and parent.path .. '/' or '') .. name
        seen[path] = (seen[path] or 0) + 1
        local inline = s:match('//%s*(.-)%s*$')
        local n = { line = i, path = path, key = seen[path] == 1 and path or (path .. '#' .. seen[path]), name = name,
          text = s, parent = parent, indent = ind, comment = { inline ~= '' and inline or nil } }
        table.insert(nodes, n)
        table.insert(stack, { indent = ind, node = n })
      end
    end
  end
  return nodes
end

local function doc_path(root, doc)
  return root .. '/.aic/docs/' .. doc .. '.aic'
end

-- The doc's lines as its buffer has them now (unsaved too), else its file.
local function doc_lines(root, doc)
  local b = vim.fn.bufnr(doc_path(root, doc))
  if b > 0 and api.nvim_buf_is_loaded(b) then
    return api.nvim_buf_get_lines(b, 0, -1, false)
  end
  return util.read_lines(doc_path(root, doc)) or {}
end

-- The concept on line `lnum` (a `{ fields }` line: its parent; a `//` line: its owner).
local function node_at(lines, lnum)
  local s = vim.trim(lines[lnum] or '')
  if s == '' then
    return nil
  end
  local note = s:sub(1, 2) == '//' and indent(lines[lnum])
  local hit
  for _, n in ipairs(M.tree(lines)) do -- (all lines: the // lines below it are its comment)
    if n.line <= lnum and (not note or n.indent < note) then -- (a // line: the concept it belongs to,
      hit = n -- the last one above it less indented, as concepts.tree() reads it)
    end
  end
  if hit and hit.line == lnum and hit.name:sub(1, 1) == '{' then
    hit = hit.parent
  end
  return hit
end

local function indexed(root, doc, key)
  for _, c in ipairs((index(root, doc) or {}).concepts or {}) do
    if type(c) == 'table' and c.key == key then
      return true
    end
  end
  return false
end

-- Where the cursor is: { buf, root, doc (a concept doc), rel (a project file), lnum }.
local function here()
  local buf = api.nvim_get_current_buf()
  local name = api.nvim_buf_get_name(buf)
  local file = vim.bo[buf].buftype == '' and name ~= '' and name or nil
  local root = state.find_root(file and vim.fs.dirname(file) or vim.fn.getcwd())
  local doc = file and file:match('/%.aic/docs/([^/]+)%.aic$')
  return { buf = buf, root = root, doc = doc, rel = root and not doc and file and util.rel(root, file),
    lnum = api.nvim_win_get_cursor(0)[1] }
end

local stat_of = util.disk_sig

-- What buffer `buf` last read or wrote of its file (BufReadPost, BufWritePost): its mtime and size.
M.remember_disk = util.remember_disk

-- A function from the lines of code buffer `buf` to those of its file on disk (the CLI reads the file):
-- unsaved changes, or a file changed on disk since the buffer read it (the worker's edits), diffed out.
-- It gives line, why ('unsaved' | 'disk') when lnum is a line only the buffer has (then the nearest disk
-- line: the changed one, or the one above an inserted block). `back`: from the file's lines to the buffer's.
function M.disk_map(buf, file, back)
  local why = vim.bo[buf].modified and 'unsaved' or 'disk'
  if why == 'disk' and vim.deep_equal(vim.b[buf].aic_disk, stat_of(file)) then
    return function(lnum) return lnum, nil end -- (the common case: as read, no diff)
  end
  local disk = table.concat(util.file_lines(file), '\n') .. '\n'
  local now = table.concat(api.nvim_buf_get_lines(buf, 0, -1, false), '\n') .. '\n'
  if back then
    disk, now = now, disk
  end
  -- (linematch: a changed line is paired with its old self, not with lines added next to it)
  local hunks = util.diff(disk, now, { result_type = 'indices', linematch = 60 })
  return function(lnum)
    local d = lnum
    for _, h in ipairs(hunks) do
      local sa, ca, sb, cb = h[1], h[2], h[3], h[4]
      if lnum < (cb == 0 and sb + 1 or sb) then
        break
      end
      local b_next, a_next = cb == 0 and sb + 1 or sb + cb, ca == 0 and sa + 1 or sa + ca
      if lnum < b_next then -- in this hunk's buffer lines
        return ca > 0 and sa + math.min(lnum - sb, ca - 1) or math.max(sa, 1), why
      end
      d = lnum - b_next + a_next
    end
    return d, nil
  end
end

-- The doc a name is looked up in: the doc shown, the only one, or the only one with code in this file.
local function pick_doc(c)
  if c.doc then
    return c.doc
  end
  local all = concept_docs(c.root)
  if #all == 1 then
    return all[1]
  end
  local cov = c.rel and covering(c.root, c.rel) or {}
  return #cov == 1 and cov[1] or nil
end

-- The index's entry for concept `node` (of M.tree): the same key, else the only one whose line reads the same.
function M.entry(idx, node)
  local same, n = nil, 0
  for _, c in ipairs(idx and idx.concepts or {}) do
    if type(c) == 'table' then
      if c.key == node.key then
        return c
      elseif c.text == node.text then
        same, n = c, n + 1
      end
    end
  end
  return n == 1 and same or nil
end

-- What changing `entry`'s concept touches, from the index alone, as `aic touch` counts it: { code, tests: its
-- branch's symbols; shared: the entries outside its branch and ancestors with some of that code }.
function M.impact(idx, entry)
  local syms, by_key, branch, up = {}, {}, { [entry.key or 0] = true }, {}
  for _, s in ipairs(idx.symbols or {}) do
    syms[s.id or 0] = s
  end
  for _, c in ipairs(idx.concepts or {}) do -- (a parent comes before its children)
    by_key[c.key or 0] = c
    branch[c.key or 0] = branch[c.key] or branch[c.parent_key] or nil
  end
  local p = by_key[entry.parent_key]
  while p and not up[p.key] do
    up[p.key] = true
    p = by_key[p.parent_key]
  end
  local out, seen = { code = {}, tests = {}, shared = {} }, {}
  local function add(to, ids)
    for _, id in ipairs(ids or {}) do
      if syms[id] and not seen[id] then
        seen[id] = true
        table.insert(to, syms[id])
      end
    end
  end
  add(out.code, entry.code)
  add(out.tests, entry.tests)
  for _, c in ipairs(idx.concepts or {}) do
    if branch[c.key] then
      add(out.code, c.code)
      add(out.tests, c.tests)
    end
  end
  for _, c in ipairs(idx.concepts or {}) do
    if not branch[c.key] and not up[c.key] and vim.iter(c.code or {}):any(function(id)
      return seen[id]
    end) then
      table.insert(out.shared, c)
    end
  end
  return out
end

-- For other modules (expand, lsp): the concept at the cursor of a concept doc, the docs, the index.
M.node_at, M.indexed, M.here, M.pick_doc, M.index, M.indent = node_at, indexed, here, pick_doc, index, indent

---------------------------------------------------------------------------
-- tokens: what <CR>, t, r, gt, K and Q act on

local function is_file(root, f)
  local st = f ~= '' and uv.fs_stat(f:sub(1, 1) == '/' and f or (root .. '/' .. f))
  return st and st.type == 'file'
end

-- The doc's concept keys -> line, from its text now.
local function keys_of(v)
  if not v.doc then
    return {}
  end
  local out = {}
  for _, n in ipairs(M.tree(doc_lines(v.root, v.doc))) do
    out[n.key] = n.line
  end
  return out
end

-- The unit ids in the concept docs' indexes -> their first line.
local function unit_lines(root)
  local out = {}
  for _, d in ipairs(concept_docs(root)) do
    for _, s in ipairs((index(root, d) or {}).symbols or {}) do
      if type(s) == 'table' and type(s.id) == 'string' then
        out[s.id] = s.start
      end
    end
  end
  return out
end

-- A template's file (its units' symbols are no names to search for: `nav`, `block content`).
local function template(f)
  local ext = (f:match('%.(%w+)$') or ''):lower()
  return ext == 'html' or ext == 'htm' or ext == 'jinja' or ext == 'jinja2' or ext == 'j2'
end

-- Tokens of `line` (s, e: 0-based byte columns, end exclusive): span (file:10-20), unit
-- (file:symbol), concept (L12 [key], or a key), file. keys: keys_of(v), when the caller has it.
function M.tokens(v, line, keys)
  local out, upto, ids = {}, 0, nil
  for s, w in line:gmatch('()([^%s,;()%[%]]+)') do
    w = w:gsub('[:%.]+$', '')
    local e = s - 1 + #w
    local f, a, b = w:match('^(.-):(%d+)%-?(%d*)$')
    local t
    if s - 1 < upto then -- (a word of the template piece before: `block content`)
    elseif w:match('^L%d+$') then
      t = { kind = 'concept', line = tonumber(w:sub(2)) }
    elseif f and is_file(v.root, f) then
      t = { kind = 'span', file = f, line = tonumber(a), ['end'] = tonumber(b) }
    elseif w:find(':', 1, true) then
      for i in w:gmatch('():') do
        if is_file(v.root, w:sub(1, i - 1)) then
          t = { kind = 'unit', file = w:sub(1, i - 1), id = w, symbol = w:sub(i + 1) }
          break
        end
      end
      if t and template(t.file) then -- a piece's id may go on after a space: the longest one the index has
        ids = ids or unit_lines(v.root)
        local id, pos = t.id, e + 1
        for _ = 1, 3 do
          local word = line:match('^ ([^%s,;()%[%]]+)', pos)
          if not word then
            break
          end
          word = word:gsub('[:%.]+$', '')
          id, pos = id .. ' ' .. word, pos + 1 + #word
          if ids[id] then
            t.id, t.symbol, e = id, id:sub(#t.file + 2), pos - 1
          end
        end
        upto = e
      end
    elseif is_file(v.root, w) then
      t = { kind = 'file', file = w, id = w }
    elseif w:find('/', 1, true) then
      keys = keys or keys_of(v)
      if keys[w] then
        t = { kind = 'concept', key = w, line = keys[w] }
      end
    end
    if t then
      t.s, t.e = s - 1, e
      local prev = out[#out]
      -- `L12 app/notes/share`: one concept (its line found again from its key: the doc may have moved)
      if t.kind == 'concept' and t.key and prev and prev.kind == 'concept' and not prev.key and prev.e + 1 == t.s then
        prev.key, prev.line, prev.e = t.key, t.line, t.e
      else
        table.insert(out, t)
      end
    end
  end
  return out
end

-- The token at 0-based column `col`, else the nearest on the line.
function M.token_at(v, line, col)
  local best, dist
  for _, t in ipairs(M.tokens(v, line)) do
    local d = (col >= t.s and col < t.e) and 0 or math.min(math.abs(col - t.s), math.abs(col - (t.e - 1)))
    if not dist or d < dist then
      best, dist = t, d
    end
  end
  return best
end

-- `aic KIND` args for TARGET: `--flag=TARGET`, else TARGET after `--` (a name may start with -).
local function args_for(kind, target, flag)
  if not target then
    return { kind }
  end
  return flag and { kind, '--' .. flag .. '=' .. target } or { kind, '--', target }
end

-- What a token names, as the CLI takes it.
local function arg_of(t)
  if t.kind == 'concept' then
    return t.key or ('L' .. t.line)
  elseif t.kind == 'span' then
    return t.file .. ':' .. t.line
  end
  return t.id
end

local function abs(v, f)
  return f:sub(1, 1) == '/' and f or (v.root .. '/' .. f)
end

-- Go to token `t` in the window under the float (the float closes; <C-o> comes back).
local function jump(v, t)
  local view = require('aic.view')
  if t.kind == 'concept' then
    if not v.doc then
      return util.notify('aic: which doc? (no concept doc for this view)', vim.log.levels.WARN)
    end
    return view.open_code(doc_path(v.root, v.doc), t.line)
  elseif t.kind == 'span' then
    return view.open_code(abs(v, t.file), t.line)
  elseif t.kind == 'unit' then
    if template(t.file) then -- (a piece of it: its first line, from the index)
      return view.open_code(abs(v, t.file), unit_lines(v.root)[t.id] or 1)
    end
    if t.symbol:match('^[%a_][%w_%.]*$') then
      return require('aic.anchors').follow({ kind = 'symbol', abs = vim.fs.normalize(abs(v, t.file)), symbol = t.symbol })
    end
    return view.open_code(abs(v, t.file), 1) -- (<module>, __main__: the file)
  end
  view.open_code(abs(v, t.file), 1)
end

---------------------------------------------------------------------------
-- running the CLI

-- `aic SUB --json --color always ARGS...` in `root`: cb(result) on success, cb(nil, result) when
-- the CLI offers choices, else cb(nil, nil, its message) (the caller says it, or not).
local function call(root, args, cb)
  local a = { args[1], '--json', '--color', 'always' }
  vim.list_extend(a, args, 2)
  backend.run(a, root, function(ok, out, err, code)
    local r = util.decode(out)
    if ok and type(r) == 'table' then
      return cb(r)
    end
    if type(r) == 'table' and type(r.choices) == 'table' then
      return cb(nil, r)
    end
    local msg = vim.trim(table.concat(M.ansi(err ~= '' and err or out), '\n')) -- (its stderr is coloured too)
    cb(nil, nil, msg ~= '' and msg or ('aic ' .. args[1] .. ' failed (exit ' .. code .. ')'))
  end, ENV)
end

local function fail(msg)
  util.notify(util.oneline(msg), vim.log.levels.ERROR)
end

---------------------------------------------------------------------------
-- the float

local function title_of(kind, r, args)
  local ids = vim.tbl_keys(r.units or {})
  local what = r.concept and r.concept.key or r.question or r.label
  local arg = #args > 1 and args[#args]:gsub('^%-%-%a+=', '') or nil
  if kind == 'graph' and not what then
    what = #ids == 1 and ids[1] or arg or 'the project'
  end
  return (' aic %s: %s '):format(kind, tostring(what or arg):gsub('%c', '?'))
end

local function render(st)
  local v = st.view
  local lines, marks = M.ansi(v.text)
  table.insert(lines, '')
  table.insert(lines, FOOTER)
  table.insert(marks, { #lines - 1, 0, #FOOTER, 'Comment' })
  put(st.buf, lines, marks)
  local w = 40
  for _, l in ipairs(lines) do
    w = math.max(w, vim.fn.strdisplaywidth(l) + 1)
  end
  w = math.min(w, vim.o.columns - 6, 160)
  local h = 0
  for _, l in ipairs(lines) do
    h = h + math.max(1, math.ceil(vim.fn.strdisplaywidth(l) / w))
  end
  h = math.min(h, vim.o.lines - 6)
  api.nvim_win_set_config(st.win, { relative = 'editor', width = w, height = h,
    row = math.max(0, math.floor((vim.o.lines - h) / 2) - 1), col = math.max(0, math.floor((vim.o.columns - w) / 2)),
    title = v.title, title_pos = 'center' })
end

local function current_token(st)
  local c = api.nvim_win_get_cursor(st.win)
  return M.token_at(st.view, api.nvim_buf_get_lines(st.buf, c[1] - 1, c[1], false)[1] or '', c[2])
end

local open_view, run_view

-- All locations in the float -> the quickfix list (never opened).
local function quickfix(v, lines)
  local items, seen, keys = {}, {}, keys_of(v)
  for _, l in ipairs(lines) do
    for _, t in ipairs(M.tokens(v, l, keys)) do
      local f = t.kind == 'concept' and v.doc and doc_path(v.root, v.doc) or t.file and abs(v, t.file)
      local key = f and (f .. ':' .. (t.line or 1))
      if key and not seen[key] then
        seen[key] = true
        table.insert(items, { filename = f, lnum = t.line or 1, text = vim.trim(l) })
      end
    end
  end
  vim.fn.setqflist({}, ' ', { title = 'aic: ' .. vim.trim(v.title), items = items })
  util.notify(('aic: %d location%s in the quickfix list'):format(#items, #items == 1 and '' or 's'))
end

local function keys(st)
  local function on(lhs, fn, desc)
    vim.keymap.set('n', lhs, fn, { buffer = st.buf, nowait = true, desc = 'aic: ' .. desc })
  end
  local function with_token(fn)
    return function()
      local t = current_token(st)
      if not t then
        return util.notify('aic: nothing to go to on this line')
      end
      fn(t)
    end
  end
  local go = with_token(function(t)
    jump(st.view, t)
  end)
  on('<CR>', go, 'go to what is under the cursor')
  on('gd', go, 'go to what is under the cursor')
  on('t', with_token(function(t)
    run_view('touch', args_for('touch', arg_of(t)), st.view.root, st.view.doc, st)
  end), 'touch of it')
  on('r', with_token(function(t)
    run_view('graph', args_for('graph', arg_of(t), t.kind == 'concept' and 'concept' or 'unit'), st.view.root,
      st.view.doc, st)
  end), 'graph of it')
  on('gt', with_token(function(t)
    run_view('tests', args_for('tests', arg_of(t)), st.view.root, st.view.doc, st)
  end), 'tests of it')
  on('K', with_token(function(t)
    if H.win and api.nvim_win_is_valid(H.win) then -- (a second K: into the hover)
      return api.nvim_set_current_win(H.win)
    end
    if t.kind ~= 'concept' or not st.view.doc then
      return util.notify('aic: K: no concept under the cursor')
    end
    M.hover_concept(st.view.root, st.view.doc, t.key or ('L' .. t.line), t.key)
  end), 'hover of the concept')
  on('<BS>', function()
    local prev = table.remove(st.stack)
    if not prev then
      return util.notify('aic: nothing to go back to')
    end
    st.view = prev.view
    render(st)
    pcall(api.nvim_win_set_cursor, st.win, prev.cursor)
  end, 'back')
  on('Q', function()
    quickfix(st.view, M.ansi(st.view.text))
  end, 'locations -> quickfix list')
end

-- Show view `v` ({ title, text, root, doc }): in float `st` (the old content kept for <BS>), else in
-- the explore float already open, else a new one.
open_view = function(v, st)
  if not (st and api.nvim_win_is_valid(st.win)) then
    for _, x in pairs(M.views) do
      if api.nvim_win_is_valid(x.win) then
        st = x
        api.nvim_set_current_win(x.win)
      end
    end
  end
  if st and api.nvim_win_is_valid(st.win) then
    table.insert(st.stack, { view = st.view, cursor = api.nvim_win_get_cursor(st.win) })
    st.view = v
    render(st)
    api.nvim_win_set_cursor(st.win, { 1, 0 })
    return st
  end
  st = { view = v, stack = {} }
  st.buf, st.win = util.float({ '' }, { title = v.title })
  vim.bo[st.buf].modifiable = false
  vim.bo[st.buf].filetype = 'aicexplore'
  vim.wo[st.win].cursorline = true
  vim.wo[st.win].breakindent = true
  vim.wo[st.win].breakindentopt = 'shift:4'
  M.views[st.buf] = st
  api.nvim_create_autocmd('BufWipeout', { buffer = st.buf, once = true, callback = function()
    M.views[st.buf] = nil
  end })
  keys(st)
  render(st)
  return st
end

-- Run `aic <args>` and show its text (kind: touch | graph | tests | find); doc: for L12 and keys
-- when the result names none. Several concepts (touch of code): pick one.
-- A result is dropped when a newer request started, when it was for a float now closed, or (for a new
-- float) when you went to another window or buffer meanwhile; while you type it is only announced.
run_view = function(kind, args, root, doc, st, opts)
  opts = opts or {}
  local a = { args[1] }
  if doc then
    table.insert(a, '--doc=' .. doc)
  end
  vim.list_extend(a, args, 2)
  local req = { win = api.nvim_get_current_win(), buf = api.nvim_get_current_buf() }
  M.req = req
  call(root, a, function(r, choose, msg)
    if M.req ~= req or (st and not api.nvim_win_is_valid(st.win))
      or (not st and (api.nvim_get_current_win() ~= req.win or api.nvim_get_current_buf() ~= req.buf)) then
      return
    end
    M.req = nil
    if msg then
      if opts.on_no_unit and msg:find('no unit of code at', 1, true) then
        return opts.on_no_unit(msg)
      end
      return fail(msg)
    end
    if api.nvim_get_mode().mode:sub(1, 1) ~= 'n' then
      return util.notify(('aic: %s is ready, but you are typing: not shown (ask again)'):format(kind))
    end
    if r and type(r.note) == 'string' then
      util.notify('aic: ' .. util.oneline(r.note))
    end
    if choose then
      return vim.ui.select(choose.choices, {
        prompt = 'aic: which concept?',
        format_item = function(c)
          return ('L%d %s%s'):format(c.line, c.key, c.doc ~= doc and (' (' .. c.doc .. ')') or '')
        end,
      }, function(c)
        if c then
          run_view(kind, args_for(kind, c.key), root, c.doc, st)
        end
      end)
    end
    open_view({ title = title_of(kind, r, args), text = r.text or '', root = root, doc = r.doc or doc }, st)
  end)
end

---------------------------------------------------------------------------
-- entry points

local function float_state()
  return M.views[api.nvim_get_current_buf()]
end

-- The command's target at the cursor: (args, doc) or nil + why. kind: touch | graph | tests.
local function at_cursor(kind, c)
  if c.doc then
    local n = node_at(api.nvim_buf_get_lines(c.buf, 0, -1, false), c.lnum)
    if not n then
      return nil, kind == 'graph' and 'summary' or 'no concept on this line'
    end
    if not indexed(c.root, c.doc, n.key) then
      return nil, ('%s is not in the index yet: :w indexes it'):format(n.key)
    end
    return args_for(kind, n.key, kind == 'graph' and 'concept' or nil), c.doc
  elseif c.rel then
    local line, why = M.disk_map(c.buf, api.nvim_buf_get_name(c.buf))(c.lnum)
    if why then
      util.notify(('aic: %s: showing what is on disk (line %d)'):format(
        why == 'unsaved' and 'unsaved changes' or 'the file changed on disk', line))
    end
    return args_for(kind, c.rel .. ':' .. line, kind == 'graph' and 'unit' or nil), kind == 'touch' and pick_doc(c) or nil
  end
  return nil, kind == 'graph' and 'summary' or 'not a concept doc or a file of the project'
end

local function start(kind, arg)
  local st = float_state()
  if st and vim.trim(arg or '') ~= '' then -- (in the float: its project and doc, in its place)
    return run_view(kind, args_for(kind, vim.trim(arg)), st.view.root, st.view.doc, st)
  elseif st then -- (in the float: what is under the cursor)
    local t = current_token(st)
    if not t then
      return util.notify('aic: nothing under the cursor')
    end
    local key = ({ touch = 't', graph = 'r', tests = 'gt' })[kind]
    return api.nvim_feedkeys(vim.keycode(key), 'm', false)
  end
  local c = here()
  if not c.root then
    return util.notify('aic: no .aic/ here or above (:Aic initializes one)', vim.log.levels.WARN)
  end
  arg = vim.trim(arg or '')
  if arg ~= '' then
    return run_view(kind, args_for(kind, arg), c.root, pick_doc(c))
  end
  local args, doc = at_cursor(kind, c)
  if not args and doc == 'summary' then
    return run_view('graph', { 'graph' }, c.root, pick_doc(c))
  elseif not args then
    return util.notify('aic: ' .. doc, vim.log.levels.WARN)
  end
  run_view(kind, args, c.root, doc, nil, kind == 'graph' and { on_no_unit = function(msg)
    util.notify(util.oneline(msg .. '; the whole graph instead'))
    run_view('graph', { 'graph' }, c.root, pick_doc(c))
  end } or nil)
end

-- :Aic touch [CONCEPT|CODE]: what changing it touches (default: what is under the cursor).
function M.touch(arg)
  start('touch', arg)
end

-- :Aic graph [CONCEPT|UNIT]: the code graph of it (default: under the cursor, else the whole project).
function M.graph(arg)
  start('graph', arg)
end

-- :Aic tests [CONCEPT|CODE] / gt: the tests that reach it (a test: what it reaches).
function M.tests(arg)
  start('tests', arg)
end

-- :Aic find[!] [QUESTION]: concepts answering a question (a model call: async; its progress shows
-- in the statusline and echo area). ! shows the last result again without a call.
function M.find(question, bang)
  if bang then
    if not M.last_find then
      return util.notify('aic: no find result yet (:Aic find QUESTION asks)')
    end
    return open_view(M.last_find)
  end
  question = vim.trim(question or '')
  if question == '' then
    return vim.ui.input({ prompt = 'aic find: ' }, function(q)
      if q and vim.trim(q) ~= '' then
        M.find(q)
      end
    end)
  end
  if M.finding then
    return util.notify(('aic: a find is running (%q, %ds): its result opens when it is done'):format(
      M.finding.question, os.time() - M.finding.started))
  end
  local c = here()
  if not c.root then
    return util.notify('aic: no .aic/ here or above (:Aic initializes one)', vim.log.levels.WARN)
  end
  local live = require('aic.live')
  if live.root ~= c.root then
    live.start(c.root)
  end
  M.finding = { question = question, started = os.time() }
  local doc = pick_doc(c)
  local args = { 'find', '-q' }
  if doc then
    table.insert(args, '--doc=' .. doc)
  end
  vim.list_extend(args, { '--', question })
  call(c.root, args, function(r, _, msg)
    M.finding = nil
    if not r then
      return fail(msg)
    end
    M.last_find = { title = (' aic find: %s '):format(question:gsub('%c', '?')), text = r.text or '', root = c.root,
      doc = r.doc or doc }
    if util.typing() then
      return util.notify('aic: find is done: :Aic find! shows it')
    end
    open_view(M.last_find)
  end)
end

-- :Aic readers: `aic readers` (the reader extensions active here and why, the engine) in the float.
function M.readers()
  local c = here()
  local root = c.root or vim.fn.getcwd()
  call(root, { 'readers' }, function(r, _, msg)
    if not r then
      return fail(msg)
    end
    open_view({ title = ' aic readers ', text = r.text or '', root = root })
  end)
end

---------------------------------------------------------------------------
-- hover (K in a concept doc): the concept, its touch and its graph, beside the cursor


local function close_hover()
  if H.win and api.nvim_win_is_valid(H.win) then
    pcall(api.nvim_win_close, H.win, true)
  end
  H.win = nil
  pcall(api.nvim_del_augroup_by_name, 'aic_hover')
end

-- One line of markdown -> text, marks (row `row`): `code`, **bold**, *em*/_em_, [text](url), list items.
local function markdown(s, row)
  local marks = {}
  s = s:gsub('^(%s*)[-*+] ', '%1• ')
  local function each(pat, open, close, group)
    local from = 1
    while true do
      local a, b = s:find(pat, from)
      if not a then
        return
      end
      table.insert(marks, { opts = { end_col = a - 1 + open, conceal = '' }, row, a - 1 })
      table.insert(marks, { row, a - 1 + open, b - close, group })
      table.insert(marks, { opts = { end_col = b, conceal = '' }, row, b - close })
      from = b + 1
    end
  end
  each('`[^`]+`', 1, 1, 'AicHoverCode')
  each('%*%*[^*]+%*%*', 2, 2, 'AicHoverBold')
  each('%f[%*]%*[^*%s][^*]-%*%f[^%*]', 1, 1, 'AicHoverEmph')
  each('%f[%w_]_[^_%s][^_]-_%f[^%w_]', 1, 1, 'AicHoverEmph')
  local from = 1
  while true do
    local a, b, text = s:find('%[([^%]]+)%]%([^)]+%)', from)
    if not a then
      break
    end
    table.insert(marks, { opts = { end_col = a, conceal = '' }, row, a - 1 }) -- [
    table.insert(marks, { row, a, a + #text, 'AicHoverLink' })
    table.insert(marks, { opts = { end_col = a + #text + 2, conceal = ' ' }, row, a + #text }) -- ]( as a space
    table.insert(marks, { row, a + #text + 2, b - 1, 'AicHoverUrl' }) -- the target, dimmed
    table.insert(marks, { opts = { end_col = b, conceal = '' }, row, b - 1 }) -- )
    from = b + 1
  end
  return s, marks
end

local STATUS = { ok = 'AicExploreOk', ['to-build'] = 'AicExploreWarn', mismatch = 'AicExploreBad',
  incoherent = 'AicExploreWarn' }

-- Hover lines: the concept (comment and messages as markdown), then touch and graph (ANSI), ruled.
function M.hover_lines(h, comment)
  local lines, marks = {}, {}
  local c = h.concept
  local status = tostring(c.status or ''):gsub('-', ' ')
  local head = c.key .. (status ~= '' and ('  ' .. status) or '')
  table.insert(lines, head)
  table.insert(marks, { 0, 0, #c.key, 'AicHoverKey' })
  if status ~= '' then
    table.insert(marks, { 0, #c.key + 2, #head, STATUS[c.status] or 'AicExploreDim' })
  end
  if type(c.pending) == 'string' and c.pending ~= '' then -- ("pending build[, sent HH:MM]": the CLI's words)
    table.insert(lines, c.pending)
    table.insert(marks, { #lines - 1, 0, #c.pending, 'AicExploreWarn' })
  end
  if not comment and type(c.comment) == 'string' and c.comment ~= '' then
    comment = { c.comment }
  end
  local md = vim.list_extend({}, comment or {})
  if h.touch or (c.status ~= 'to-build' and not h.unknown) then -- (no code yet: its status says it all)
    vim.list_extend(md, c.messages or {})
  end
  for _, entry in ipairs(md) do
    for _, l in ipairs(vim.split(tostring(entry), '\r?\n')) do -- (a message may have several lines)
      local text, m = markdown((l:gsub('[%z\1-\31\127]', ''):gsub('\194[\128-\159]', '')), #lines)
      table.insert(lines, text)
      vim.list_extend(marks, m)
    end
  end
  if h.unknown then
    table.insert(lines, 'not indexed yet, :w')
    table.insert(marks, { #lines - 1, 0, #lines[#lines], 'AicExploreDim' })
  end
  local rules = {}
  for _, part in ipairs({ h.touch, h.graph }) do
    if type(part) == 'string' and part ~= '' then
      table.insert(lines, '')
      table.insert(rules, #lines)
      local l, m = M.ansi(part, #lines)
      vim.list_extend(lines, l)
      vim.list_extend(marks, m)
    end
  end
  return lines, marks, rules
end

local function quadrant(w, h)
  local p = vim.fn.screenpos(0, api.nvim_win_get_cursor(0)[1], api.nvim_win_get_cursor(0)[2] + 1)
  local vw, vh = vim.o.columns, vim.o.lines - vim.o.cmdheight
  local x, y
  if p.curscol - w <= 0 then
    if p.curscol + w >= vw then
      return 'center', 'center'
    end
    x = 'right'
  else
    x = 'left'
  end
  if p.row + h >= vh then
    if p.row - h <= 0 then
      return 'center', 'center'
    end
    y = 'top'
  else
    y = 'bottom'
  end
  return x, y
end

-- The size hover `lines` need, `minw` columns or more, at most maxw x maxh (and 75% of the columns, 50% of
-- the lines); the rules are drawn that wide.
local function fit(lines, marks, rules, minw, maxw, maxh)
  local w = minw
  for _, l in ipairs(lines) do
    w = math.max(w, vim.fn.strdisplaywidth(l))
  end
  w = math.max(minw, math.min(w, maxw, math.floor(vim.o.columns * 0.75)))
  for _, r in ipairs(rules) do
    lines[r] = ('─'):rep(w)
    table.insert(marks, { r - 1, 0, #lines[r], 'AicHoverRule' })
  end
  local h = 0
  for _, l in ipairs(lines) do
    h = h + math.max(1, math.ceil(vim.fn.strdisplaywidth(l) / w))
  end
  return w, math.max(1, math.min(h, maxh, math.floor(vim.o.lines * 0.5)))
end

local function open_hover(v, lines, marks, rules)
  close_hover()
  local w, h = fit(lines, marks, rules, 1, vim.o.columns, vim.o.lines)
  local b = { '╭', '─', '╮', '│', '╯', '─', '╰', '│' }
  local cfg = { relative = 'cursor', row = 1, col = 0, width = w, height = h, style = 'minimal',
    footer = { { '╼ ', 'FloatBorder' }, { 'λ aic', 'FloatBorder' }, { ' ╾', 'FloatBorder' } }, footer_pos = 'right' }
  local x, y = quadrant(w + 2, h + 2)
  if x == 'left' then
    cfg.col = -w - 1
  elseif x == 'center' then
    cfg.relative, cfg.col = 'editor', math.ceil((vim.o.columns - w) / 2)
  end
  if y == 'top' then
    cfg.row = -h - 2
    b[x == 'left' and 5 or 7] = x == 'left' and '┤' or '├'
  elseif y == 'bottom' then
    b[x == 'left' and 3 or 1] = x == 'left' and '┤' or '├'
  else
    cfg.relative, cfg.row = 'editor', math.ceil((vim.o.lines - h) / 2)
  end
  if cfg.relative == 'editor' then
    cfg.col = cfg.col or math.ceil((vim.o.columns - w) / 2)
  end
  cfg.border = vim.tbl_map(function(ch)
    return { ch, 'FloatBorder' }
  end, b)
  local buf = api.nvim_create_buf(false, true)
  vim.bo[buf].bufhidden = 'wipe'
  local okp, err = pcall(put, buf, lines, marks)
  if not okp then -- (never a buffer left behind)
    api.nvim_buf_delete(buf, { force = true })
    return util.notify(util.oneline('aic: hover: ' .. tostring(err)), vim.log.levels.ERROR)
  end
  vim.bo[buf].modifiable = false
  local win = api.nvim_open_win(buf, false, cfg)
  H.win, H.buf, H.up = win, buf, y == 'top'
  util.track_float(win)
  for o, val in pairs({ conceallevel = 3, concealcursor = 'n', wrap = true, linebreak = true, signcolumn = 'no',
    foldenable = false }) do
    vim.wo[win][o] = val
  end
  local st = { buf = buf, win = win, view = v, stack = {} }
  local function on(lhs, fn, desc)
    vim.keymap.set('n', lhs, fn, { buffer = buf, nowait = true, desc = 'aic hover: ' .. desc })
  end
  local function token(fn)
    return function()
      local t = current_token(st)
      if not t then
        return util.notify('aic: nothing to go to on this line')
      end
      fn(t)
    end
  end
  local function go(t)
    close_hover()
    jump(v, t)
  end
  on('<CR>', token(go), 'go to it')
  on('gd', token(go), 'go to it')
  for lhs, kind in pairs({ t = 'touch', r = 'graph', gt = 'tests' }) do
    on(lhs, token(function(t)
      close_hover()
      run_view(kind, args_for(kind, arg_of(t), kind == 'graph' and (t.kind == 'concept' and 'concept' or 'unit')
        or nil), v.root, v.doc)
    end), kind .. ' of it (in the float)')
  end
  on('q', close_hover, 'close')
  on('<Esc>', close_hover, 'close')
  local from, at = api.nvim_get_current_win(), api.nvim_win_get_cursor(0)
  vim.schedule(function() -- (after this tick: the open itself is no cursor move)
    if H.win ~= win then
      return
    end
    local cur = api.nvim_get_current_win()
    if cur ~= win and (cur ~= from or not vim.deep_equal(api.nvim_win_get_cursor(cur), at)) then
      return close_hover() -- (`Kj` typed at once: moved before this tick)
    end
    local g = api.nvim_create_augroup('aic_hover', { clear = true })
    api.nvim_create_autocmd({ 'CursorMoved', 'CursorMovedI', 'BufEnter' }, { group = g, callback = function()
      if api.nvim_get_current_buf() ~= buf then
        vim.schedule(function() -- (never inside its own autocmd: that deletes the group)
          if H.win == win then
            close_hover()
          end
        end)
        return true
      end
    end })
  end)
  return win
end

-- Other text in the open hover, in place: its first line stays where it is and it grows down and to the right
-- (one above the cursor grows up: down would cover the cursor's line).
local function fill_hover(lines, marks, rules)
  local pos, cfg = api.nvim_win_get_position(H.win), api.nvim_win_get_config(H.win)
  local room = H.up and pos[1] + cfg.height or vim.o.lines - vim.o.cmdheight - pos[1] - 2
  local w, h = fit(lines, marks, rules, cfg.width, vim.o.columns - pos[2] - 2, room)
  local border = cfg.border
  if w > cfg.width then -- (its right corner is not at the cursor any more)
    border[3][1], border[5][1] = '╮', '╯'
  end
  put(H.buf, lines, marks)
  api.nvim_win_set_config(H.win, { relative = cfg.relative, win = cfg.win, col = cfg.col, width = w, height = h,
    row = H.up and cfg.row + cfg.height - h or cfg.row, border = border })
end

local function sgr(code, s)
  return s ~= '' and ('\27[%sm%s\27[0m'):format(code, s) or ''
end

-- M.impact as concepts.py's touch_text writes it, in its colours (M.ansi reads them back).
local function touch_text(im)
  local out, own = {}, {}
  local function section(name, items, none, fmt)
    table.insert(out, sgr('1;36', name))
    for _, x in ipairs(items) do
      table.insert(out, '  ' .. fmt(x))
    end
    if #items == 0 then
      table.insert(out, '  ' .. sgr('2', none))
    end
  end
  local function span(s)
    local symbol = s.symbol or ''
    return sgr('38;5;173', s.file or s.id) .. sgr('36', (':%s-%s'):format(s.start or 1, s['end'] or s.start or 1))
      .. (symbol ~= '' and '  ' .. sgr('1', symbol) or '')
  end
  local function unit(id) -- (`file:symbol`; a template piece's second word plain, as style.py leaves it)
    local f, symbol, rest = id:match('^(.+):([%a_<][%w_.<>]*)(.*)$')
    return f and sgr('38;5;173', f) .. sgr('2', ':') .. sgr('1', symbol) .. rest or sgr('38;5;173', id)
  end
  for _, s in ipairs(im.code) do
    own[s.id] = true
  end
  section('code:', im.code, '(none)', span)
  section('shares code with:', im.shared, '(nothing)', function(c)
    local up, name = c.key:match('^(.*/)([^/]*)$')
    local via = vim.tbl_map(unit, vim.tbl_filter(function(id)
      return own[id]
    end, c.code or {}))
    return ('%s %s%s  %s %s'):format(sgr('36', 'L' .. (c.line or '?')), sgr('2', up or ''), sgr('1', name or c.key),
      sgr('2', 'via'), table.concat(via, ', '))
  end)
  section('tests:', im.tests, '(none)', span)
  return table.concat(out, '\n')
end

-- The hover of a concept from aic's files alone (no subprocess), as `aic hover --json` gives it but for the
-- graph and what needs one. nil: the index does not have it.
local function instant(root, doc, q, key)
  local idx = index(root, doc)
  local node, have = nil, {}
  for _, n in ipairs(idx and M.tree(doc_lines(root, doc)) or {}) do
    have[n.key] = true
    if (key and n.key or 'L' .. n.line) == (key or q) then
      node = n
    end
  end
  local e = node and M.entry(idx, node)
  if not e or (e.key ~= node.key and have[e.key]) then -- (a new line that reads like another one: not that one)
    return nil
  end
  local d = cached_json(root .. '/.aic/concepts/diagnostics.' .. doc .. '.json')
  local messages = {}
  for _, it in ipairs(type(d) == 'table' and d.items or {}) do
    if type(it) == 'table' and it.file == 'doc' and it.line == e.line and (it.message or '') ~= '' then
      table.insert(messages, it.message)
    end
  end
  local im = M.impact(idx, e)
  local note = vim.trim((e.text or ''):match('//(.*)') or '')
  return {
    concept = { key = node.key, messages = messages, comment = vim.trim(note .. ' ' .. (e.note or '')),
      status = e.status == 'ok' and e.judged == false and 'not checked' or e.status,
      pending = (e.status == 'to-build' or e.status == 'mismatch') and 'pending build' or nil },
    touch = #im.code > 0 and touch_text(im) or nil,
  }
end

-- Hover of concept `q` (a key or L12) of `doc`; `key`: its key in the buffer (nil: look it up). What the index
-- has opens at once; `aic hover` then fills in the rest (the graph), unless you moved on or entered it.
function M.hover_concept(root, doc, q, key, comment)
  local req = { buf = api.nvim_get_current_buf(), win = api.nvim_get_current_win(),
    line = api.nvim_win_get_cursor(0)[1] }
  H.req = req
  local v = { root = root, doc = doc }
  local function fresh()
    return H.req == req and api.nvim_get_current_win() == req.win and api.nvim_get_current_buf() == req.buf
      and api.nvim_win_get_cursor(0)[1] == req.line
  end
  local now = instant(root, doc, q, key)
  if key and not now then
    return open_hover(v, M.hover_lines({ concept = { key = key }, unknown = true }, comment))
  end
  local win = now and open_hover(v, M.hover_lines(now, comment))
  backend.run({ 'hover', '--json', '--color', 'always', '--doc=' .. doc, '--', q }, root, function(ok, out, err)
    if not fresh() or (win and H.win ~= win) then
      return -- (the cursor moved on, or into the hover, or the hover was closed meanwhile)
    end
    local h = ok and util.decode(out)
    if type(h) ~= 'table' then
      local msg = vim.trim(table.concat(M.ansi(err ~= '' and err or out), '\n'))
      if win and msg:find('no concept', 1, true) then -- (in the buffer, not in the saved doc yet)
        return
      end
      return util.notify(util.oneline(msg), vim.log.levels.ERROR)
    end
    local lines, marks, rules = M.hover_lines(h, comment)
    if win then
      return fill_hover(lines, marks, rules)
    end
    open_hover(v, lines, marks, rules)
  end, ENV)
end

-- K / :Aic hover: in a concept doc, the concept on the cursor line (a second K enters the hover).
function M.hover()
  if H.win and api.nvim_win_is_valid(H.win) then
    return api.nvim_set_current_win(H.win)
  end
  local st = float_state()
  if st then
    local t = current_token(st)
    if not (t and t.kind == 'concept' and st.view.doc) then
      return util.notify('aic: K: no concept under the cursor')
    end
    return M.hover_concept(st.view.root, st.view.doc, t.key or ('L' .. t.line), t.key)
  end
  local c = here()
  if not (c.doc and c.root) then
    return util.notify('aic: K: not a concept doc (.aic/docs/<name>.aic)', vim.log.levels.WARN)
  end
  local n = node_at(api.nvim_buf_get_lines(c.buf, 0, -1, false), c.lnum)
  if not n then
    return util.notify('aic: no concept on this line')
  end
  M.hover_concept(c.root, c.doc, n.key, n.key, n.comment)
end

---------------------------------------------------------------------------
-- completion (from aic's files: no subprocess)

local function names(lead, units)
  local c = here()
  if not c.root then
    return {}
  end
  local ds = c.doc and { c.doc } or (pick_doc(c) and { pick_doc(c) }) or concept_docs(c.root)
  local seen, out = {}, {}
  local function add(s)
    if type(s) == 'string' and s:sub(1, #lead) == lead and not seen[s] then
      seen[s] = true
      table.insert(out, s)
    end
  end
  for _, d in ipairs(ds) do
    local i = index(c.root, d) or {}
    for _, x in ipairs(i.concepts or {}) do
      if type(x) == 'table' and type(x.key) == 'string' then
        add((x.key:match('([^/]+)$') or x.key):gsub('#%d+$', ''))
        add(x.key)
      end
    end
    for _, s in ipairs(units and i.symbols or {}) do
      add(type(s) == 'table' and s.id)
    end
  end
  if units then
    local g = cached_json(c.root .. '/.aic/concepts/graph.json')
    for f, x in pairs(type(g) == 'table' and type(g.files) == 'table' and g.files or {}) do
      add(f)
      for d in pairs(type(x) == 'table' and type(x.facts) == 'table' and type(x.facts.defs) == 'table'
        and x.facts.defs or {}) do
        add(f .. ':' .. d)
      end
    end
  end
  table.sort(out)
  return out
end

function M.complete_concepts(lead)
  return names(lead, false)
end

function M.complete_code(lead)
  return names(lead, true)
end

---------------------------------------------------------------------------
-- gt and K in project buffers

-- A file aic's scan reads (as concepts.scan picks them, without running it): in the project, not
-- under .aic or a hidden or generated dir, not too big.
local function scanned(root, file)
  local rel = util.rel(root, file)
  if not rel then
    return false
  end
  for part in rel:gmatch('[^/]+') do
    if part:sub(1, 1) == '.' or SKIP[part] then
      return false
    end
  end
  local st = uv.fs_stat(file)
  return st ~= nil and st.type == 'file' and st.size <= 200000
end

-- Map `gt` (tests) in a concept doc or a scanned file of an aic project, and `K` (hover) in a
-- concept doc: buffer-local, never over the user's own mapping; `2gt` stays Neovim's.
-- (`root`: the file's project root when the caller already looked it up)
function M.attach(buf, root)
  if not config.options.keymaps or not api.nvim_buf_is_valid(buf) or vim.bo[buf].buftype ~= '' or vim.b[buf].aic_explore then
    return
  end
  local file = api.nvim_buf_get_name(buf)
  root = root or (file ~= '' and state.find_root(vim.fs.dirname(file)))
  if not root then
    return
  end
  local doc = file:match('/%.aic/docs/[^/]+%.aic$') ~= nil
  if not (doc or scanned(root, file)) then
    return
  end
  vim.b[buf].aic_explore = true
  local has_gt = api.nvim_buf_call(buf, function()
    return vim.fn.maparg('gt', 'n') ~= ''
  end)
  if not has_gt then
    vim.keymap.set('n', 'gt', function()
      return vim.v.count > 0 and 'gt' or '<Cmd>lua require("aic.explore").tests()<CR>'
    end, { buffer = buf, expr = true, desc = 'aic: the tests that reach this (a count: the next tab page)' })
  end
  if doc and not api.nvim_buf_call(buf, function()
    local m = vim.fn.maparg('K', 'n', false, true)
    return m.buffer == 1
  end) then
    vim.keymap.set('n', 'K', function()
      M.hover()
    end, { buffer = buf, desc = 'aic: hover: the concept, its touch and graph (again: enter it)' })
  end
end

return M
