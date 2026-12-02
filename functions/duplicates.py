"""
DUPLICATES: one copy of each chart - the same chart at different paths is read and cached once

The key is the SHA-1 of the notes file the game loads (notes.mid if there is one, else notes.chart):
the hash YARG keys its scores on, the same for a loose folder, the notes file(s) inside a .sng and the midi(s) in a CON

Which copy is kept:
    1. a parsed copy before an unparsed one
    2. then a song folder (it has a writable song.ini)
    3. then .sng
    4. then a CON / extracted pack
    5. ties: the first path in sorted order
"""

import dataclasses
import pathlib

KIND_ORDER = {"folder": 0, "sng": 1, "pack": 2}

_NOTES_FILES = ("notes.mid", "notes.chart")


@dataclasses.dataclass(frozen=True)
class Candidate:
    path: str           # song_path as the parsers key it (folder, .sng file, or "file::id")
    sha1: str           # the key ("" = unknown: never grouped)
    kind: str           # "folder" | "sng" | "pack" (rb3con / extracted songs.dta)
    parsed: bool = True # False for a song that failed to parse


# song_path -> "folder" | "sng" | "pack"
def kind_of(song_path):
    song_path = str(song_path)
    if "::" in song_path:
        return "pack"
    if song_path.lower().endswith(".sng"):
        return "sng"
    return "folder"


def _rank(candidate):
    return (not candidate.parsed, KIND_ORDER.get(candidate.kind, len(KIND_ORDER)), candidate.path)


# candidates -> {kept path: [other paths, sorted]}, one entry per key held by 2+ paths
def group(candidates):
    by_key = {}
    for candidate in candidates:
        if candidate.sha1:
            by_key.setdefault(candidate.sha1.lower(), {}).setdefault(candidate.path, candidate)
    groups = {}
    for copies in by_key.values():
        if len(copies) < 2:
            continue
        kept, *others = sorted(copies.values(), key=_rank)
        groups[kept.path] = sorted(other.path for other in others)
    return groups


# every path group() didn't keep
def skipped(groups):
    return {path for others in groups.values() for path in others}


# a song folder's files -> the notes file the games load: notes.mid if present, else notes.chart (None: neither)
def game_notes_file(folder_files):
    by_name = {}
    for file in folder_files:
        by_name.setdefault(pathlib.PurePath(str(file)).name.lower(), file)
    return next((by_name[name] for name in _NOTES_FILES if name in by_name), None)


# the 'sha1:' checksum key for a notes file name ('notes.mid' -> 'sha1:notes.mid')
def sha1_key(notes_name):
    return f"sha1:{str(notes_name).lower()}"