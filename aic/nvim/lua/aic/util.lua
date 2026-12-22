-- Small shared helpers: file IO, JSON, timers, floats.
local M = {}
local uv = vim.uv or vim.loop

-- Floats opened by M.float (answers, blame, usage): win -> true. Jumping to
-- code from one of them closes it; other floats are never closed by aic.
-- An entry goes when its window closes (M.track_float).
M.floats = {}

function M.notify(msg, level)
  vim.notify(msg, level or vim.log.levels.INFO, { title = 'aic' })
end

function M.read_file(path)
  local f = path and io.open(path, 'rb')
  if not f then
    return nil
  end
  local s = f:read('*a')
  f:close()
  return s
end

function M.read_json(path)
  return M.decode(M.read_file(path))
end

function M.decode(s)
  local ok, v = pcall(vim.json.decode, s or '', { luanil = { object = true } })
  if ok then
    return v
  end
end

function M.split(s)
  if not s or s == '' then
    return {}
  end
  return vim.split(s, '\n', { plain = true })
end

-- Lines of a file (trailing newline does not produce an extra empty line).
function M.read_lines(path)
  local s = M.read_file(path)
  if not s then
    return nil
  end
  s = s:gsub('\n$', '')
  if s == '' then
    return {}
  end
  return M.split(s)
end

-- Lines of a file as its buffer shows them: a CRLF file's `\r`s dropped ({} when it is missing).
function M.file_lines(path)
  return vim.tbl_map(function(l)
    return (l:gsub('\r$', ''))
  end, M.read_lines(path) or {})
end

function M.first_line(s)
  if type(s) ~= 'string' then
    return ''
  end
  return (s:match('^%s*([^\n]*)') or ''):gsub('%s+$', '')
end

-- `s` cut to at most `n` cells, the last one `…`, when it is wider than that.
function M.trunc(s, n)
  if vim.fn.strdisplaywidth(s) <= n then
    return s
  end
  local out = vim.fn.strcharpart(s, 0, n - 1)
  while out ~= '' and vim.fn.strdisplaywidth(out) > n - 1 do -- (wide characters, tabs)
    out = vim.fn.strcharpart(out, 0, vim.fn.strchars(out) - 1)
  end
  return out .. '…'
end

-- `s` as one line no wider than the screen minus 30 (never a hit-enter prompt).
function M.oneline(s)
  s = tostring(s or ''):gsub('%s*\n%s*', ' · ')
  return M.trunc(vim.trim(s), math.max(20, vim.o.columns - 30))
end

-- What a failed `aic` command said: its stderr, else its stdout (trimmed).
function M.cli_err(out, err)
  return vim.trim((err and err ~= '') and err or out or '')
end

-- The user is typing (insert, replace, the command line): no view opens under their cursor then.
function M.typing()
  local m = vim.api.nvim_get_mode().mode:sub(1, 1)
  return m == 'i' or m == 'R' or m == 'c'
end

-- Not idle in normal mode (any other mode, or a command line open): progress is not echoed then.
function M.busy()
  return vim.api.nvim_get_mode().mode ~= 'n' or vim.fn.getcmdtype() ~= ''
end

-- Is process `pid` alive (signal 0)?
function M.pid_alive(pid)
  pid = tonumber(pid)
  if not pid then
    return false
  end
  local ok, r = pcall(uv.kill, pid, 0)
  return ok and r == 0
end

M.diff = (vim.text and vim.text.diff) or vim.diff -- (vim.diff before 0.11)

local function put(mode, path, data)
  local f, err = io.open(path, mode)
  if not f then
    error(err)
  end
  f:write(data)
  f:close()
end

function M.write_file(path, data)
  put('wb', path, data)
end

-- Write via tmp file + rename so readers never see a partial file.
function M.write_atomic(path, data)
  local tmp = path .. '.tmp.' .. uv.os_getpid()
  M.write_file(tmp, data)
  local ok, err = uv.fs_rename(tmp, path)
  if not ok then
    os.remove(tmp)
    error(err)
  end
end

function M.append_file(path, data)
  put('ab', path, data)
end

function M.exists(path)
  return path ~= nil and uv.fs_stat(path) ~= nil
end

-- Seconds -> "3h30m" / "6d7h" / "12m" / "40s".
function M.duration(s)
  s = math.max(0, math.floor(tonumber(s) or 0))
  if s >= 86400 then
    return ('%dd%dh'):format(math.floor(s / 86400), math.floor(s % 86400 / 3600))
  elseif s >= 3600 then
    return ('%dh%dm'):format(math.floor(s / 3600), math.floor(s % 3600 / 60))
  elseif s >= 60 then
    return ('%dm'):format(math.floor(s / 60))
  end
  return s .. 's'
end

-- How long ago epoch `ts` was ("?" when unknown).
function M.ago(ts)
  ts = tonumber(ts)
  return ts and M.duration(os.time() - ts) or '?'
end

function M.now()
  local s, us = uv.gettimeofday()
  return s + us / 1e6
end

-- Path of `abs` relative to `root`, or nil when outside it.
function M.rel(root, abs)
  if not root or not abs or abs == '' then
    return nil
  end
  abs = vim.fs.normalize(abs)
  root = vim.fs.normalize(root)
  if abs:sub(1, #root + 1) == root .. '/' then
    return abs:sub(#root + 2)
  end
end

function M.abs(root, path)
  if not path or path == '' then
    return nil
  end
  if path:sub(1, 1) == '/' then
    return path
  end
  return root .. '/' .. path
end

-- What a file is on disk, to tell a later change: { mtime sec, nsec, size }, nil when it is not there.
function M.disk_sig(path)
  local st = path and uv.fs_stat(path)
  return st and { st.mtime.sec, st.mtime.nsec, st.size } or nil
end

-- What buffer `buf` last read or wrote of its file (BufReadPost, BufWritePost): vim.b.aic_disk.
function M.remember_disk(buf)
  if vim.api.nvim_buf_is_valid(buf) and vim.bo[buf].buftype == '' and vim.api.nvim_buf_get_name(buf) ~= '' then
    vim.b[buf].aic_disk = M.disk_sig(vim.api.nvim_buf_get_name(buf))
  end
end

-- Returns a function that runs `fn` (scheduled) `ms` after the last call, and a
-- function that closes its timer (after which calls do nothing). Safe to call from luv callbacks.
function M.debounce(ms, fn)
  local timer = uv.new_timer()
  return function()
    if timer:is_closing() then
      return
    end
    timer:stop()
    timer:start(ms, 0, function()
      vim.schedule(fn)
    end)
  end, function()
    if not timer:is_closing() then
      timer:stop()
      timer:close()
    end
  end
end

-- Runs `fn` at most once per `ms` (trailing edge).
function M.throttle(ms, fn)
  local timer = uv.new_timer()
  return function()
    if timer:is_active() then
      return
    end
    timer:start(ms, 0, function()
      vim.schedule(fn)
    end)
  end
end

-- `aic <args>`'s decoded JSON stdout in `cwd` (nil when it failed), for cmdline completion, which is
-- synchronous: an answer younger than M.cli_ttl ms is reused; one younger than M.cli_stale is reused and
-- refreshed in the background; else (or none yet) the command is waited for, at most `wait` ms.
-- A write (BufWritePost: a start file, a prompt template) forgets them all.
M.cli_ttl, M.cli_stale = 8000, 120000
local cli_cache = {} -- cwd .. '\0' .. args -> { at, value, refreshing }
local cli_gen = 0 -- bumped by each write: an answer asked for before it is not kept

function M.cli_json(args, cwd, wait)
  cwd = cwd or vim.fn.getcwd()
  local key = cwd .. '\0' .. table.concat(args, '\0')
  local c = cli_cache[key]
  local age = c and uv.now() - c.at
  if age and age < M.cli_ttl then
    return c.value
  end
  if not M.cli_augroup then
    M.cli_augroup = vim.api.nvim_create_augroup('aic_cli_cache', { clear = true })
    vim.api.nvim_create_autocmd('BufWritePost', { group = M.cli_augroup, callback = function()
      cli_cache, cli_gen = {}, cli_gen + 1
    end })
  end
  local cmd = vim.list_extend({ require('aic.config').options.bin }, args)
  local opts = { cwd = cwd, text = true, env = { NO_COLOR = '1' } }
  local gen = cli_gen
  -- (a failure keeps the last good answer; with none, nothing is kept: the next <Tab> asks again)
  local function store(res)
    local v = res and res.code == 0 and M.decode(res.stdout) or nil
    local old = cli_cache[key]
    if gen ~= cli_gen then
      return v
    elseif v ~= nil then
      cli_cache[key] = { at = uv.now(), value = v }
    elseif old then
      old.at, old.refreshing = uv.now(), nil
    end
    return v ~= nil and v or (old and old.value)
  end
  if age and age < M.cli_stale then
    if not c.refreshing then
      c.refreshing = pcall(vim.system, cmd, opts, store)
    end
    return c.value
  end
  local ok, res = pcall(function()
    return vim.system(cmd, opts):wait(wait or 3000)
  end)
  return store(ok and res or nil)
end

-- SHA-1 of `s` as 40 lowercase hex digits (what `printf %s s | sha1sum` prints), in Lua: no process.
function M.sha1(s)
  local band, bor, bxor, bnot, rol, tobit = bit.band, bit.bor, bit.bxor, bit.bnot, bit.rol, bit.tobit
  local h0, h1, h2, h3, h4 = 0x67452301, tobit(0xEFCDAB89), tobit(0x98BADCFE), 0x10325476, tobit(0xC3D2E1F0)
  local n = #s
  -- pad: 0x80, zeros to 56 mod 64, then the bit length as 64-bit big-endian
  s = s .. '\128' .. ('\0'):rep((55 - n) % 64)
    .. string.char(0, 0, 0, math.floor(n / 0x20000000) % 256,
      math.floor(n / 0x200000) % 256, math.floor(n / 0x2000) % 256, math.floor(n / 0x20) % 256, n * 8 % 256)
  local w = {}
  for i = 1, #s, 64 do
    for j = 0, 15 do
      local a, b, c, d = s:byte(i + j * 4, i + j * 4 + 3)
      w[j] = bor(bit.lshift(a, 24), bit.lshift(b, 16), bit.lshift(c, 8), d)
    end
    for j = 16, 79 do
      w[j] = rol(bxor(w[j - 3], w[j - 8], w[j - 14], w[j - 16]), 1)
    end
    local a, b, c, d, e = h0, h1, h2, h3, h4
    for j = 0, 79 do
      local f, k
      if j < 20 then
        f, k = bor(band(b, c), band(bnot(b), d)), 0x5A827999
      elseif j < 40 then
        f, k = bxor(b, c, d), 0x6ED9EBA1
      elseif j < 60 then
        f, k = bor(band(b, c), band(b, d), band(c, d)), tobit(0x8F1BBCDC)
      else
        f, k = bxor(b, c, d), tobit(0xCA62C1D6)
      end
      a, b, c, d, e = tobit(rol(a, 5) + f + e + k + w[j]), a, rol(b, 30), c, d
    end
    h0, h1, h2, h3, h4 = tobit(h0 + a), tobit(h1 + b), tobit(h2 + c), tobit(h3 + d), tobit(h4 + e)
  end
  return bit.tohex(h0) .. bit.tohex(h1) .. bit.tohex(h2) .. bit.tohex(h3) .. bit.tohex(h4)
end

-- Remember float `win` as aic's (M.floats) until it closes.
function M.track_float(win)
  M.floats[win] = true
  vim.api.nvim_create_autocmd('WinClosed', { pattern = tostring(win), once = true, callback = function()
    M.floats[win] = nil
  end })
end

-- Centered floating window with a scratch buffer. Returns buf, win.
function M.float(lines, opts)
  opts = opts or {}
  local buf = vim.api.nvim_create_buf(false, true)
  vim.bo[buf].bufhidden = 'wipe'
  vim.api.nvim_buf_set_lines(buf, 0, -1, false, lines)
  if opts.filetype then
    vim.bo[buf].filetype = opts.filetype
  end
  local cols, rows = vim.o.columns, vim.o.lines
  local width = math.min(opts.width or 90, cols - 6)
  local height = math.min(opts.height or 20, rows - 6)
  local win = vim.api.nvim_open_win(buf, true, {
    relative = 'editor',
    width = math.max(width, 20),
    height = math.max(height, 3),
    row = math.floor((rows - height) / 2) - 1,
    col = math.floor((cols - width) / 2),
    style = 'minimal',
    border = 'rounded',
    title = opts.title,
    title_pos = opts.title and 'center' or nil,
  })
  M.track_float(win)
  vim.wo[win].wrap = true
  vim.wo[win].linebreak = true
  vim.wo[win].foldenable = false -- markdown folding (or nvim-ufo) would hide answer lines
  local close = function()
    if vim.api.nvim_win_is_valid(win) then
      vim.api.nvim_win_close(win, true)
    end
  end
  vim.keymap.set('n', 'q', close, { buffer = buf, nowait = true })
  vim.keymap.set('n', '<Esc>', close, { buffer = buf, nowait = true })
  return buf, win
end

-- One line of text over the command line, in a float that takes no focus. -> its window (to close), or nil.
function M.hint(text)
  local buf = vim.api.nvim_create_buf(false, true)
  vim.bo[buf].bufhidden = 'wipe'
  vim.api.nvim_buf_set_lines(buf, 0, -1, false, { M.oneline(text) })
  local ok, win = pcall(vim.api.nvim_open_win, buf, false, { relative = 'editor', style = 'minimal', focusable = false,
    width = math.max(1, vim.fn.strdisplaywidth(M.oneline(text))), height = 1, col = 0,
    row = math.max(0, vim.o.lines - vim.o.cmdheight - 2), zindex = 250 })
  vim.cmd('redraw') -- (the cursor is in the command line: nothing else would show it now)
  return ok and win or nil
end

function M.set_lines(buf, lines)
  if not vim.api.nvim_buf_is_valid(buf) then
    return
  end
  local mod = vim.bo[buf].modifiable
  vim.bo[buf].modifiable = true
  vim.api.nvim_buf_set_lines(buf, 0, -1, false, lines)
  vim.bo[buf].modifiable = mod
end

-- Detach nvim-ufo from a buffer so our own folds work. Only when ufo is
-- already loaded: requiring it would load a lazy ufo, which then attaches to
-- every shown window and leaves its own 'foldtext' there.
function M.detach_ufo(buf)
  local ufo = package.loaded['ufo']
  if type(ufo) == 'table' and ufo.detach then
    pcall(ufo.detach, buf)
  end
end

return M
