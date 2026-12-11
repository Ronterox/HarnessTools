-- Neovim for the figure's captures: aic/nvim (from $AIC_SRC) on the runtime path, defaults otherwise.
local src = os.getenv('AIC_SRC') or '/home/rontero/Documents/Projects/AIProjects/HarnessTools/aic'
vim.opt.rtp:prepend(src .. '/nvim')
vim.g.mapleader = ' '
vim.opt.termguicolors = true
vim.opt.number = true
vim.opt.laststatus = 2
vim.opt.swapfile = false
vim.opt.shadafile = 'NONE'
require('aic').setup({ bin = src .. '/bin/aic' })
