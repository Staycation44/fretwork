"""
LIBRARY_WALK: walks the library following symlinks and Windows junctions, each real folder once
library_roots() turns one or more song folders into the folders to walk (resolved, duplicates and nested folders dropped)
walk_library() walks every one of them with one shared set of visited folders
find_ci() finds a relative path case-insensitively (songs.dta midi_file paths, on every platform)

(keyed by device and inode, so a link loop ends and a folder reached through two links isn't parsed twice)

Identical in fretwork and D Level Tracker's bundled copy - standard library imports only
"""

import os
import pathlib


def _as_list(paths):
    if paths is None:
        return []
    if isinstance(paths, (str, os.PathLike)):
        return [paths]
    return list(paths)


def _key(path):
    return os.path.normcase(str(path))


def _inside(path, other):
    inner, outer = _key(path), _key(other).rstrip("\\/")
    return inner.startswith(outer + os.sep) or (os.altsep is not None and inner.startswith(outer + os.altsep))


# one or more song folders -> [resolved Path]: duplicates and folders inside another listed folder dropped
def library_roots(paths):
    resolved, seen = [], set()
    for path in _as_list(paths):
        root = pathlib.Path(path).resolve()
        if _key(root) not in seen:
            seen.add(_key(root))
            resolved.append(root)
    return [root for root in resolved if not any(other != root and _inside(root, other) for other in resolved)]


# every folder under one or more song folders
def walk_library(paths):
    seen = set()
    for root in _as_list(paths):
        for dirpath, dirnames, filenames in os.walk(root, followlinks=True):
            try:
                st = os.stat(dirpath)
            except OSError:
                dirnames[:] = []
                continue
            if st.st_ino:
                key = (st.st_dev, st.st_ino)
                if key in seen:     # symlink cycle, or a second link to an already-walked folder
                    dirnames[:] = []
                    continue
                seen.add(key)
            yield dirpath, dirnames, filenames


# relative path -> the existing file / folder, each part matched case-insensitively, or None
def find_ci(root, rel, want_dir=False):
    cur = pathlib.Path(root)
    for part in pathlib.PurePosixPath(str(rel).replace('\\', '/')).parts:
        if part in ('', '.'):
            continue
        candidate = cur / part
        if not candidate.exists():
            candidate = _entry_ci(cur, part)
            if candidate is None:
                return None
        cur = candidate
    found = cur.is_dir() if want_dir else cur.is_file()
    return cur if found else None


def _entry_ci(folder, name):
    wanted = name.lower()
    try:
        for entry in os.scandir(folder):
            if entry.name.lower() == wanted:
                return pathlib.Path(folder, entry.name)
    except OSError:
        pass
    return None