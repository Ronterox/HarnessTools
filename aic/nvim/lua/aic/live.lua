-- Live feedback while aic calls the model (compile on :w, ask, fix, find...):
-- the backend rewrites .aic/progress/<pid>-<n>.json as a call goes (PROTOCOL
-- "Progress"). A running call shows in the statusline and, in normal mode, in
-- the echo area ("aic: compiling flask · sonnet-5-5 · Read auth.py", echoed when it changes);
-- a finished one echoes its summary once and its file is deleted. No windows.
local config = require('aic.config')
local util = require('aic.util')

local uv = vim.uv or vim.loop

local M = {
  root = nil,
  calls = {}, -- path -> the running call's progress (decoded)
}

local STALE = 10 -- s without an update: a running call's process is gone (its pid may be reused)
local fs_handle, ticker, scan_soon

local function now()
  local s, us = uv.gettimeofday()
  return s + us / 1e6
end

local function alive(pid)
  local ok, r = pcall(uv.kill, tonumber(pid) or -1, 0)
  return ok and r == 0
end

local function dir()
  return M.root and (M.root .. '/.aic/progress') or nil
end

-- The oldest running call, and how many run.
local function oldest()
  local first, n = nil, 0
  for _, c in pairs(M.calls) do
    n = n + 1
    if not first or (tonumber(c.started) or 0) < (tonumber(first.started) or 0) then
      first = c
    end
  end
  return first, n
end

-- "compiling flask · 12s · Read auth.py" for the oldest running call (+N for the others).
-- echo_form: with the model, without the seconds (the echo area is redrawn only when this changes).
function M.text(echo_form)
  local c, n = oldest()
  if not c then
    return ''
  end
  local parts = {
    vim.trim(('%s %s'):format(tostring(c.verb or c.task or 'running'):lower(), type(c.doc) == 'string' and c.doc or '')),
  }
  if not echo_form then
    table.insert(parts, ('%ds'):format(math.max(0, math.floor(now() - (tonumber(c.started) or now())))))
  end
  if echo_form and type(c.model) == 'string' then
    table.insert(parts, (c.model:gsub('^claude%-', '')))
  end
  if type(c.doing) == 'string' and c.doing ~= '' then
    table.insert(parts, c.doing)
  end
  local s = table.concat(parts, ' · ')
  if n > 1 then
    s = s .. (' (+%d)'):format(n - 1)
  end
  return s
end

local function echo(chunks, history)
  if not config.options.live then
    return
  end
  local width = math.max((vim.v.echospace or 40) - 1, 10)
  local out, used = {}, 0
  for _, ch in ipairs(chunks) do
    local t = ch[1]
    if used + vim.fn.strdisplaywidth(t) > width then
      t = vim.fn.strcharpart(t, 0, math.max(width - used - 1, 0)) .. '…'
    end
    used = used + vim.fn.strdisplaywidth(t)
    table.insert(out, { t, ch[2] })
    if used >= width then
      break
    end
  end
  pcall(vim.api.nvim_echo, out, history, {})
end

local function quiet_mode()
  return vim.api.nvim_get_mode().mode ~= 'n' or vim.fn.getcmdtype() ~= ''
end

local function render()
  require('aic.status').update()
  if next(M.calls) == nil or quiet_mode() then
    return
  end
  local chunks = { { 'aic: ', 'AicLive' }, { M.text(true), 'AicLive' } }
  local c = oldest()
  if type(c.text) == 'string' and c.text ~= '' then
    table.insert(chunks, { '  ' .. c.text:sub(-120), 'AicLiveText' })
  end
  local key = chunks[2][1] .. (chunks[3] and chunks[3][1] or '')
  if key ~= M.echoed then -- (only a change is echoed: other messages stay readable meanwhile)
    echo(chunks, false)
    M.echoed = key
  end
end

local function tick(on)
  if on and not ticker then
    ticker = uv.new_timer()
    ticker:start(0, 200, vim.schedule_wrap(render))
  elseif not on and ticker then
    ticker:stop()
    ticker:close()
    ticker = nil
  end
end

-- Read the progress files: running calls are kept, finished ones shown once and deleted.
function M.scan()
  local d = dir()
  local calls = {}
  if d and util.exists(d) then
    for name, t in vim.fs.dir(d) do
      local path = d .. '/' .. name
      local c = t == 'file' and name:match('^%d+%-%d+%.json$') and util.read_json(path) or nil
      if type(c) == 'table' then
        if c.state == 'running' and alive(c.pid) and now() - (tonumber(c.updated) or 0) <= STALE then
          calls[path] = c
        else -- done, failed, or its process is gone
          os.remove(path)
          local fresh = now() - (tonumber(c.updated) or 0) < 30 -- (not one left from before this editor looked)
          if c.state == 'done' and type(c.summary) == 'string' and fresh and not quiet_mode() then
            echo({ { 'aic: ', 'AicLive' }, { c.summary, 'AicLiveDone' } }, true)
          elseif M.echoed and not quiet_mode() then
            echo({ { '', 'Normal' } }, false) -- (clear the progress line it left)
          end
          M.echoed = nil
          M.last = c
        end
      end
    end
  end
  M.calls = calls
  tick(next(calls) ~= nil)
  require('aic.status').update()
end

-- Watch `root`'s progress dir (nil: stop).
function M.start(root)
  if root == M.root and fs_handle then
    return
  end
  M.stop()
  M.root = root
  local d = dir()
  if not d then
    return
  end
  vim.fn.mkdir(d, 'p')
  scan_soon = scan_soon or util.debounce(30, function()
    M.scan()
  end)
  fs_handle = uv.new_fs_event()
  local ok = fs_handle and fs_handle:start(d, {}, function(err)
    if not err then
      scan_soon()
    end
  end)
  if not ok then
    if fs_handle then
      fs_handle:close()
    end
    -- no fs_event: poll instead
    fs_handle = uv.new_timer()
    fs_handle:start(config.options.poll_interval, config.options.poll_interval, vim.schedule_wrap(M.scan))
  end
  M.scan()
end

function M.stop()
  if fs_handle and not fs_handle:is_closing() then
    fs_handle:stop()
    fs_handle:close()
  end
  fs_handle = nil
  tick(false)
  M.calls, M.root = {}, nil
end

return M
