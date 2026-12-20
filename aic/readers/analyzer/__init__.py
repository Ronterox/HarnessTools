"""aiblob's analyzer (analyze.py, lang_js.py, lang_c.py, lang_go.py, lang_sh.py), moved into aic's readers engine
from aiblob (HarnessTools commit c212345) with its grammars from tree-sitter-language-pack; export.py is what aic reads
of it. See export.py."""
_parsers = {}


def parser(lang):
    """The tree-sitter parser of grammar `lang`, made on first use (a project in one language loads one grammar)."""
    p = _parsers.get(lang)
    if p is None:
        from tree_sitter import Parser
        from tree_sitter_language_pack import get_language
        p = _parsers[lang] = Parser(get_language(lang))
    return p


def text(n, src):
    """A node's source text (src: the bytes it was parsed from)."""
    return src[n.start_byte:n.end_byte].decode('utf-8', 'replace')
