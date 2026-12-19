# queries/: the languages of aic's readers engine

aic cuts code in these languages into units with one engine, `../engine.py` (its base layer: `../split.py`),
the same rules for every language; reader extensions add facts on top (`../README.md`). Grammars come from
`tree-sitter-language-pack` (pinned in `../requirements.txt`; its grammars are bundled in the wheel, nothing is
downloaded at run time). Moved here from aiblob, unchanged.

- `languages.json`: grammar name (as the pack names it) -> file extensions. A file is read here only when its
  extension is listed and aiblob does not read it (JS/TS/C/Go/shell: javascript, typescript, tsx, c, go, bash, while
  foreign.READER is aiblob; those have no tags query here: `../analyzer/` cuts them, see `../README.md`).
  `godot_scene` is no grammar: Godot `.tscn` scenes are cut line by line into their `[node]` sections.
- `<grammar>/tags.scm`: the language's tags query, the standard one of its grammar's repository (GitHub's code
  navigation uses them): `@definition.function|method|constructor|macro` become units that keep what is
  inside them, `@definition.class|interface|module|enum|...` units whose members get their own units,
  `@reference.call|send` calls and the other `@reference.*` refs, each with its `@name`.
- `<grammar>/*.scm` (any other name, e.g. `extra.scm`): more patterns with the same captures, loaded after
  `tags.scm` as one query (our own additions; the vendored file stays as it came).
- A language with no directory here is still read, by the fallback rule on node types (see split.py):
  fewer facts (calls only, by call-like nodes) and rougher names.

Every file here counts in the engine's version (aic's `readers.engine_version`), so aic reads again when one
changes.

## Adding a language

1. Find its grammar name in `tree_sitter_language_pack` (`get_language("<name>")` must load).
2. Add `"<name>": ["ext", ...]` to `languages.json`. That alone gives the fallback rule.
3. For better units and calls: copy `queries/tags.scm` from the grammar's repository at the revision the pack
   built (the pack's `sources/language_definitions.json` at its release tag names repo and rev) into
   `<name>/tags.scm`, with its licence as `<name>/LICENSE`, and add a row below. Check it compiles and cuts a
   sample (aic's `tests/test_readers.py` has one per language); patterns it lacks go in `<name>/extra.scm`.

## Sources

Revisions are those tree-sitter-language-pack 0.13.0 built its grammars from.

| dir | from | licence |
|---|---|---|
| cpp | tree-sitter/tree-sitter-cpp @ 12bd6f7e96080d2e70ec51d4068f2f66120dde35 | MIT |
| csharp | tree-sitter-c-sharp 0.25.0 (PyPI package the pack depends on), `queries/tags.scm` | MIT |
| dart | UserNobody14/tree-sitter-dart @ d4d8f3e337d8be23be27ffc35a0aef972343cd54 | MIT |
| elixir | elixir-lang/tree-sitter-elixir @ d24cecee673c4c770f797bac6f87ae4b6d7ddec5 | Apache-2.0 |
| java | tree-sitter/tree-sitter-java @ e10607b45ff745f5f876bfa3e94fbcc6b44bdc11 | MIT |
| lua | MunifTanjim/tree-sitter-lua @ 4fbec840c34149b7d5fe10097c93a320ee4af053 | MIT |
| php | tree-sitter/tree-sitter-php @ de11d0bcec62b8ed6b0c7edd55051042f37b8b05 | MIT |
| ruby | tree-sitter/tree-sitter-ruby @ 89bd7a8e5450cb6a942418a619d30469f259e5d6 | MIT |
| rust | tree-sitter/tree-sitter-rust @ 261b20226c04ef601adbdf185a800512a5f66291 | MIT |
| scala | tree-sitter/tree-sitter-scala @ 97aead18d97708190a51d4f551ea9b05b60641c9 | MIT |
| swift | alex-pinkus/tree-sitter-swift @ 78d84ef82c387fceeb6094038da28717ea052e39 | MIT |
| gdscript | written for aic (the grammar's repository has no tags query) | as aic |

`extra.scm` files (cpp, csharp, java, php, rust, swift) were written for aic.
