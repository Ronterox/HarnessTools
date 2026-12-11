-- aic concept doc: 4-space levels, `//` notes, folds by indentation (open).
if vim.b.did_ftplugin then
  return
end
vim.b.did_ftplugin = 1
vim.bo.commentstring = '// %s'
vim.bo.expandtab = true
vim.bo.shiftwidth = 4
vim.bo.softtabstop = 4
-- Folds are window options: set in each window that shows the doc (aic loads
-- docs hidden first, where a plain setlocal would not reach the window), once:
-- a window that already folds by indent keeps the folds you closed.
local function folds()
  if vim.wo.foldmethod ~= 'indent' then
    vim.opt_local.foldmethod = 'indent'
    vim.opt_local.foldlevel = 99
  end
end
local buf = vim.api.nvim_get_current_buf()
local group = vim.api.nvim_create_augroup('aic_ftplugin', { clear = false })
vim.api.nvim_create_autocmd('BufWinEnter', { group = group, buffer = buf, callback = folds })
-- the syntax's depth colours follow the doc's indentation unit, read when it loads
vim.api.nvim_create_autocmd('BufWritePost', {
  group = group,
  buffer = buf,
  callback = function()
    if vim.b.current_syntax == 'aic' then
      vim.bo.syntax = 'aic'
    end
  end,
})
if vim.api.nvim_win_get_buf(0) == buf then
  folds() -- (`:setlocal ft=aic` on a shown buffer: no BufWinEnter follows)
end
vim.b.undo_ftplugin = 'setlocal commentstring< expandtab< shiftwidth< softtabstop< foldmethod< foldlevel<'
  .. ' | autocmd! aic_ftplugin * <buffer>'
