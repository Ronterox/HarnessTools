" aic concept doc (.aic/docs/<name>.aic): a tree nested by indentation.
" A concept's name (up to `//`, `>` or `{`) takes a colour per depth, in a
" cycle of 3, so the tree reads at a glance. One level is the doc's own
" indentation unit: a tab, or its smallest indent (4 spaces while it has
" none); the ftplugin reloads this on save. `// note` is a comment, `>` marks
" a concept that can be expanded, `{ field, field }` is a data shape, `@NAME`
" a setting the concept uses and `$NAME` an environment variable.
if exists('b:current_syntax')
  finish
endif

let s:unit = 0
for s:line in getline(1, '$')
  let s:n = len(matchstr(s:line, '^ *'))
  if s:line =~# '^\t'
    let s:unit = -1
    break
  elseif s:n > 0 && s:line =~# '\S' && (s:unit == 0 || s:n < s:unit)
    let s:unit = s:n
  endif
endfor
let s:lvl = s:unit < 0 ? '\t' : '\%( \{' . (s:unit ? s:unit : 4) . '}\)'
let s:name = '\%(\/\/\|[>{]\)\@!\S\%(\%(\s*\%(\/\/\|[>{]\)\)\@!.\)*'
for s:d in range(3)
  execute 'syn match aicName' . s:d . ' /^\%(' . s:lvl . '\{3}\)*' . s:lvl . '\{' . s:d . '}\zs' . s:name . '/ contains=aicRef,aicEnv'
endfor
syn region aicShape matchgroup=aicBrace start=/{/ end=/}/ contains=aicField,aicShape,aicRef,aicEnv oneline
syn match aicField /\w\+/ contained
syn match aicRef /\w\@1<!@\$\=\w\+\%(\.\w\+\)*/ contained
syn match aicEnv /\w\@1<!\$\w\+/ contained
syn match aicExpand />\ze\s*\%(\/\/.*\)\=$/
syn match aicNote /\%(^\|\s\)\zs\/\/.*$/ contains=@Spell

hi def link aicName0 Function
hi def link aicName1 Type
hi def link aicName2 Statement
hi def link aicBrace Delimiter
hi def link aicField Identifier
hi def link aicRef PreProc
hi def link aicEnv Constant
hi def link aicExpand Special
hi def link aicNote Comment

let b:current_syntax = 'aic'
