-- User options.
local M = {}

-- <aic>/nvim/lua/aic/config.lua -> <aic>/nvim
local nvim_dir = vim.fn.fnamemodify(debug.getinfo(1, 'S').source:sub(2), ':p:h:h:h')

M.defaults = {
  -- path to the aic executable (default: <aic>/bin/aic next to the plugin dir)
  bin = vim.fn.fnamemodify(nvim_dir, ':h') .. '/bin/aic',
  -- the aigource executable, for AI blame (`aigource --serve` per repo)
  aigource = 'aigource',
  -- AI blame skips buffers longer than this (lines)
  blame_max_lines = 50000,
  -- prefix for the default keymaps
  prefix = '<leader>z',
  -- install default keymaps under `prefix`
  keymaps = true,
  -- in concept docs, aic as a language server inside Neovim (no process): completion, references, code
  -- actions, symbols and checks as you type (false: none of it)
  lsp = true,
  -- usage winbar on the aic views (history, questions, docs)
  winbar = true,
  -- history view: turns start 'closed' (headers only) or 'open'; <CR> on a
  -- turn's header opens/closes it, and that is remembered
  history_turns = 'closed',
  -- while aic calls the model (compile, ask, fix...): its progress in the echo
  -- area, then its summary (the statusline shows it either way)
  live = true,
  -- new docs compile when saved: 'ask' (asked on :Aic doc-new), true or false
  new_doc_compile = 'ask',
  -- when a worker's turn ends with files changed, `aic watch` recompiles the concept docs (false: never;
  -- the project can also turn it off: .aic/settings.json {"auto_compile": false})
  auto_compile = true,
  -- debounce for file-watch refreshes (ms)
  debounce = 150,
  -- fallback polling interval when fs_event is unavailable (ms)
  poll_interval = 500,
}

M.options = vim.deepcopy(M.defaults)

function M.set(opts)
  M.options = vim.tbl_deep_extend('force', vim.deepcopy(M.defaults), opts or {})
  return M.options
end

return M
