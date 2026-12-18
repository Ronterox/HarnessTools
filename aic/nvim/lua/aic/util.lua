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

function M.first_line(s)
  if type(s) ~= 'string' then
    return ''
  end
  return (s:match('^%s*([^\n]*)') or ''):gsub('%s+$', '')
end

-- `s` as one line no wider than the screen minus 30 (never a hit-enter prompt).
function M.oneline(s)
  s = tostring(s or ''):gsub('%s*\n%s*', ' · ')
  s = vim.trim(s)
  local max = math.max(20, vim.o.columns - 30)
  if vim.fn.strdisplaywidth(s) > max then
    s = vim.fn.strcharpart(s, 0, max - 1) .. '…'
  end
  return s
end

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

-- Returns a function that runs `fn` (scheduled) `ms` after the last call.
-- Safe to call from luv callbacks.
function M.debounce(ms, fn)
  local timer = uv.new_timer()
  return function()
    timer:stop()
    timer:start(ms, 0, function()
      vim.schedule(fn)
    end)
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
