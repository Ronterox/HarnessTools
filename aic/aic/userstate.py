"""aic's per-user state for a project, kept OUTSIDE the project: write grants, the backups made before
them, turn ends seen by the hook, and the expand cache.

    ${XDG_STATE_HOME:-~/.local/state}/aic/<sha256 of the project's real path>/{grants,backups,turns,expand}/

A worker's tools write inside the project; what decides what it may write (a grant), and the human's way
back (a backup), are not there. Directories are 0700, files 0600 (backups 0400). A file is read only through
a descriptor opened without following a symlink, when it is a regular file owned by this user and writable
by no one else, in a directory owned by this user and writable by no one else. A relative XDG_STATE_HOME is
ignored (the XDG spec). The hook imports this: stdlib only, nothing that can fail at import.
"""
import json
import os
import stat

NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def base():
    b = os.environ.get("XDG_STATE_HOME") or ""
    if not os.path.isabs(b):
        b = os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(b, "aic")


def project_dir(root):
    import hashlib  # (here: the hook imports this module on every tool call)
    return os.path.join(base(), hashlib.sha256(os.path.realpath(root).encode("utf-8")).hexdigest())


def path(root, kind, name):
    return os.path.join(project_dir(root), kind, name)


def _private_dir(d):
    try:
        st = os.lstat(d)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o022


def ensure_dir(d):
    """`d` and its parents up to base(), 0700, refusing a link or someone else's directory. -> d, or OSError."""
    made, x = [], d
    while not os.path.isdir(x) and os.path.dirname(x) != x:
        made.append(x)
        x = os.path.dirname(x)
    for p in reversed(made):
        os.mkdir(p, 0o700)
    for p in (os.path.dirname(d), d):  # (the project's dir and this one: never readable by others)
        st = os.lstat(p)
        if p.startswith(base() + os.sep) and stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() \
                and st.st_mode & 0o077:
            os.chmod(p, 0o700)
    if not _private_dir(d):
        raise OSError("%s is not a private directory of this user" % d)
    return d


def read_json(p):
    """The JSON at `p` when it is one of ours (see the module), else None."""
    if not _private_dir(os.path.dirname(p)):
        return None
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK | NOFOLLOW)  # (a FIFO never blocks the reader)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not (stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o022) \
                or st.st_size > 1 << 20:
            return None
        with os.fdopen(fd, "rb") as f:
            fd = None
            return json.loads(f.read().decode("utf-8"), parse_constant=lambda c: None)
    except (OSError, ValueError):
        return None
    finally:
        if fd is not None:
            os.close(fd)


def write_json(p, data):
    """Atomically, 0600, in a private directory."""
    d = ensure_dir(os.path.dirname(p))
    from .paths import _mkstemp  # (tempfile.mkstemp's flags and names, without importing tempfile)
    fd, tmp = _mkstemp(d, ".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, allow_nan=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def remove(p):
    try:
        os.unlink(p)
        return True
    except FileNotFoundError:
        return False


def copy_new(src, p, mode=0o400):
    """Copy file `src` to a new file `p` (O_EXCL, never through a link), `mode`. FileExistsError if it is there."""
    ensure_dir(os.path.dirname(p))
    with open(src, "rb") as f:
        data = f.read()
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fchmod(fd, mode)
    finally:
        os.close(fd)
    return p
