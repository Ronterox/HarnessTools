"""javascript: what aiblob's analyzer reads in JS/TS code, moved into the engine (aic/readers/analyzer/export.py):
the facts of the project's export (analysed once per run, ctx.shared) on the files this extension is active on."""
from analyzer import export


def facts(files, found, ctx):
    return export.facts(files, found, ctx, "javascript")
