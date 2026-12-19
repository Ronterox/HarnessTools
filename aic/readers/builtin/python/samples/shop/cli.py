import argparse
import logging
import sys

from . import store
from .store import Store as S

log = logging.getLogger(__name__)


def cmd_add(args):
    s = S()
    try:
        s.add(args.item)
    except ValueError:
        report(args.item)
        raise


def cmd_count(args):
    print(store.Store().count())


def report(item):
    log.error("bad item %s", item)


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers()
    a = sub.add_parser("add")
    a.set_defaults(func=cmd_add)
    c = sub.add_parser("count")
    c.set_defaults(func=cmd_count)
    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        sys.exit(2)
    return args.func(args)


if __name__ == "__main__":
    main()
