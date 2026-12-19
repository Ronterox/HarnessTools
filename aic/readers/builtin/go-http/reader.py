"""go-http: the entries the engine's analyzer gives this framework (aic/readers/analyzer/export.py, framework()), on
the functions the files it is active on define or register."""
from analyzer import export


def facts(files, found, ctx):
    return export.facts(files, found, ctx, "go-http")
