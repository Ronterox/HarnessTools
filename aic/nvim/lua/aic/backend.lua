-- Running the `aic` CLI (one-shot commands and the `aic watch` job).
local config = require('aic.config')
local util = require('aic.util')

local M = {}
local uv = vim.uv or vim.loop

M.watch_jobs = {} -- project root -> vim.SystemObj of the `aic watch` we started there
M.runs = {} -- vim.SystemObj -> 'group' or 'alone' (what M.stop signals): one-shot `aic` commands still running

local function cmd(args)
  local c = { config.options.bin }
  vim.list_extend(c, args)
  return c
end

-- Run `aic <args>` asynchronously in `cwd`.
-- cb(ok, stdout, stderr, code) is called on the main loop. env: more environment for this call;
-- stdin: text for its stdin (else none). on_line(line), if any: each line of its stdout as it comes, on the main loop.
function M.run(args, cwd, cb, env, stdin, on_line)
  cb = cb or function() end
  -- AIC_PROGRESS: model calls report their progress in .aic/progress/ (aic.live shows it);
  -- NO_COLOR: output read here stays plain even with FORCE_COLOR in the environment
  env = vim.tbl_extend('force', { AIC_PROGRESS = '1', NO_COLOR = '1' }, env or {})
  local obj
  local all, rest = '', ''
  local stdout = on_line and function(_, data)
    all, rest = all .. (data or ''), rest .. (data or '')
    for line in rest:gmatch('([^\n]*)\n') do
      vim.schedule(function()
        on_line(line)
      end)
    end
    rest = rest:match('[^\n]*$')
  end or nil
  local ok, err = pcall(function()
    -- detach: it leads its own process group, so stop can end its children too
    obj = vim.system(cmd(args), {
      cwd = cwd, text = true, env = env, detach = true, stdin = stdin, stdout = stdout,
    }, function(res)
      vim.schedule(function()
        M.runs[obj] = nil
        local code = res.signal ~= 0 and 128 + res.signal or res.code -- (a signal ended it: its code is 0)
        cb(code == 0, on_line and all or res.stdout or '', res.stderr or '', code)
      end)
    end)
  end)
  if ok then
    M.runs[obj] = on_line and 'alone' or 'group'
  else
    obj = err
  end
  if not ok then
    vim.schedule(function()
      cb(false, '', tostring(obj), -1)
    end)
    return nil
  end
  return obj
end

-- Callback that reports a command's result via vim.notify.
function M.report(label, after)
  return function(ok, out, err, code)
    out, err = vim.trim(out or ''), vim.trim(err or '')
    if ok then
      local msg = out ~= '' and out or (label .. ': ok')
      if err ~= '' then
        msg = msg .. '\n' .. err
      end
      util.notify(msg)
    else
      util.notify(
        ('aic %s failed (%s): %s'):format(label, tostring(code), err ~= '' and err or out),
        vim.log.levels.ERROR
      )
    end
    if after then
      after(ok, out, err, code)
    end
  end
end

-- Does `aic watch` run for `root`, by its .aic/watch.pid (as paths.watching)? The file outlives a killed one, and its
-- pid may be another program's by now: the second line says when it started (none: an older aic's, its command tells).
local function watching(root)
  local pid, at = (util.read_file(root .. '/.aic/watch.pid') or ''):match('^%s*(%d+)%s*(%d*)')
  if not util.pid_alive(pid) then
    return false
  elseif at ~= '' then
    local stat = (util.read_file('/proc/' .. pid .. '/stat') or ''):match('.*%)%s*(.*)') -- (from the 3rd field on)
    local started = stat and vim.split(stat, ' ')[20]
    return not started or started == at -- (nil: not Linux)
  end
  local cmdline = util.read_file('/proc/' .. pid .. '/cmdline')
  return not cmdline or vim.tbl_contains(vim.split(cmdline, '\0', { plain = true }), 'watch')
end

-- Start `aic watch` for `root` unless one runs there already. One watcher per project root.
function M.ensure_watch(root)
  if not root then
    return
  end
  local job = M.watch_jobs[root]
  if job and not job:is_closing() then
    return
  end
  if watching(root) then
    return
  end
  local log
  local ok, obj
  ok, obj = pcall(vim.system, cmd(config.options.auto_compile == false and { 'watch', '--no-auto-compile' }
    or { 'watch' }), {
    cwd = root,
    env = { NO_COLOR = '1' },
    stdin = true, -- `aic watch` exits when stdin closes
    text = true,
    stdout = false,
    stderr = function(_, data)
      if data and data:match('%S') then
        log = data
      end
    end,
  }, function(res)
    vim.schedule(function()
      if M.watch_jobs[root] == obj then
        M.watch_jobs[root] = nil
      end
      if not M.stopping and res.code ~= 0 and res.signal == 0 then
        util.notify(
          ('aic watch exited (%d): %s'):format(res.code, vim.trim(log or '')),
          vim.log.levels.WARN
        )
      end
    end)
  end)
  if ok then
    M.watch_jobs[root] = obj
  else
    util.notify('aic: cannot start `aic watch`: ' .. tostring(obj), vim.log.levels.ERROR)
  end
end

-- Tell the running command `obj` to stop (SIGTERM). The whole process group: a child still holding the command's
-- output pipes (its claude, a shell's command) would otherwise outlive it and hold back its exit callback until it
-- ends. One that waits (`on_line`: a send, a start) alone: once it types it finishes, and its `tmux` must live for that.
function M.stop(obj)
  if M.runs[obj] == 'alone' or not (obj.pid and pcall(uv.kill, -obj.pid, 'sigterm')) then
    pcall(obj.kill, obj, 'sigterm')
  end
end

-- Stop the `aic` commands still running (VimLeavePre): a model call aic runs
-- then kills its claude, so nothing goes on spending after Neovim quits.
function M.stop_runs()
  for obj in pairs(M.runs) do
    M.stop(obj)
    M.runs[obj] = nil
  end
end

-- Stop every `aic watch` we started (VimLeavePre).
function M.stop_watch()
  M.stopping = true
  for root, job in pairs(M.watch_jobs) do
    pcall(job.write, job, nil) -- close stdin
    pcall(job.kill, job, 'sigterm')
    M.watch_jobs[root] = nil
  end
end

return M
