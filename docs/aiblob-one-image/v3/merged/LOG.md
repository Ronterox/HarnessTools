# Merged (book) direction: log

Scores: purpose, users, run, order, parts, own/ext, rules, breaks. FB = false beliefs. **Bold** = delivered. All lint-clean and `check()`-clean except aigource r2 (one overlap; not eligible).

|round|total|scores|FB|change|
|-|-|-|-|-|
|flask1|17|22322222|0|first book layout|
|flask2|17|22322222|0|new-note step, rule constants, 403+404|
|flask3|19|33322222|1|`$PW` lockout, 4 break cards, API verbs|
|flask4|18|23322222|1|`templates/` break, 302 gate|
|**flask5**|18|32322222|0|data file inside membrane|
|aigource1|14|22212212|3|first layout|
|aigource2|15|22212222|4|bigger captures, `nvim.c` moved|
|aigource3|15|22212222|3|ring rule on model edge, arrows|
|**aigource4**|17|32212322|4|half disc, actor "Neovim"|
|aiblob1|15|22222212|2|first layout|
|aiblob2|15|22222212|5|relabel, lag rules, → key|
|**aiblob3**|15|22222212|1|ports stripped, git/llama dropped|
|aiblob4|15|22122222|5|larger rule captures|
|aiblob5|15|22122222|3|`make serve` moved|

**Changed what:** stripped captures plus rule octagons lifted rules to 2 on Flask; four break cards with distinct lane patterns; ports and partial lines masked removed misreadings; arrows inside the membrane.

**Captures:** all from `v2/preview/captures/` (made there by headless Chrome and tmux, see its LOG); cropped by line or CSS box, removed spans replaced by a grey dotted band, one outline per meaning. No redraws.

**Checks:** `src/book.py check()` tests every pair of drawn lines, blobs, labels, captures and marks with shapely; a build with a problem exits 2. Allowed contacts: a mark on its own line, a URL in its frame, outlines on their capture.

**Could not do:** definitions (blob, turn, step), numbers' meaning, threads and loops, silent-vs-crash beyond the half disc, small capture text, Werkzeug and secrets within 30 labels. `src/` is at the last round of each app.
