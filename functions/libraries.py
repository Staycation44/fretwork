"""
LIBRARIES - which library a header names, where its songs come from, and running several libraries in one go

A library is a header (its name) and a source:
    HEADER                      -> LIBRARY_PATH
    a name in MORE_LIBRARIES    -> its entry
    anything else               -> Build needs --path (Analyze / Render only need the header's cache)

A source is a folder, a list of folders, or the folders the games list:
    "games" = Clone Hero + YARG, "ch" = Clone Hero only, "yarg" = YARG only (every YARG build)
    found from the games' own settings (functions/song_folders.py), with CH_PORTABLE_PATH / YARG_DATA_PATH
    for installs that aren't where a standard install keeps them

Several libraries (--header A B C) run one after another: a library that fails is skipped with a note (LibrarySkip)
the rest still run, and the run ends with a summary and a non-zero exit

Anything that would stop every library stops the run before any work
"""

import pathlib

import config
from functions import library_walk, song_folders, timestamp

GAME_SOURCES = {"games": ("ch", "yarg"), "ch": ("ch",), "yarg": ("yarg",)}


class LibraryError(ValueError):
    """Stops the whole run - a config mistake, or a game's settings file that can't be read"""


class LibrarySkip(ValueError):
    """This one library can't run: message for a single-library run, reason for the skip note"""

    def __init__(self, message, reason=None):
        super().__init__(message)
        self.reason = reason or message
        self.notes = []


# --------------
# config checks
# --------------

def _source_problem(value):
    if isinstance(value, str):
        return "" if value.strip() else "empty"
    if isinstance(value, (list, tuple)):
        if not value:
            return "empty"
        if all(isinstance(v, str) and v.strip() and v.strip().lower() not in GAME_SOURCES for v in value):
            return ""
    return "bad"


def _header_problem(name):
    try:
        timestamp.validate_header(name)
    except ValueError:
        bad = sorted(set(str(name)) & timestamp.INVALID_HEADER_CHARS)
        return f"contains {' '.join(bad)}" if bad else "starts/ends with a space or ends with '.'"
    return ""


# every library setting in config.py, checked before any work -> raises LibraryError naming the problem
def check_config():
    source = getattr(config, "LIBRARY_PATH", None)
    if source is None or _source_problem(source):
        raise LibraryError('config.py: LIBRARY_PATH isn\'t set - your song folder, or "games" for the folders '
                           'Clone Hero and YARG list')
    try:
        timestamp.validate_header(config.HEADER)
    except ValueError as exc:
        raise LibraryError(str(exc)) from None
    more = getattr(config, "MORE_LIBRARIES", None) or {}
    if not isinstance(more, dict):
        raise LibraryError("config.py: MORE_LIBRARIES must be {name: folder, list of folders, \"games\", \"ch\" "
                           "or \"yarg\"}")
    for name, value in more.items():
        if not isinstance(name, str) or not name.strip():
            raise LibraryError(f"config.py: MORE_LIBRARIES name {name!r} must be text - give it a name in quotes")
        bad = _header_problem(name)
        if bad:
            raise LibraryError(f"config.py: MORE_LIBRARIES \"{name}\" can't name files ({bad}) - give it another name")
        if name == config.HEADER:
            raise LibraryError(f"config.py: MORE_LIBRARIES \"{name}\" is the same name as HEADER - give it another name")
        if _source_problem(value):
            raise LibraryError(f"config.py: MORE_LIBRARIES \"{name}\" must be a folder, a list of folders, "
                               f"\"games\", \"ch\" or \"yarg\"")
    problem = song_folders.check_location_settings("config.py", getattr(config, "CH_PORTABLE_PATH", None),
                                                   getattr(config, "YARG_DATA_PATH", None))
    if problem:
        raise LibraryError(problem)


# ----------------
# header -> source
# ----------------

# a header's configured source, or None when config.py doesn't define it
def configured(header):
    if header == config.HEADER:
        return config.LIBRARY_PATH
    return (getattr(config, "MORE_LIBRARIES", None) or {}).get(header)


def setting_name(header):
    return "LIBRARY_PATH" if header == config.HEADER else f"MORE_LIBRARIES \"{header}\""


# "games" / "ch" / "yarg" -> the games it names, None for folders
def source_games(source):
    if isinstance(source, str) and source.strip().lower() in GAME_SOURCES:
        return GAME_SOURCES[source.strip().lower()]
    return None


# --path values -> a source: one game keyword, one folder, or a list of folders
def cli_source(paths):
    paths = list(paths)
    if len(paths) == 1:
        return paths[0]
    if any(source_games(p) for p in paths):
        raise LibraryError("--path takes folders, or one of games / ch / yarg on its own")
    return paths


# how a source is shown: the games, or the path as written (or "N folders" for a list)
def source_label(source):
    games = source_games(source)
    if games:
        return song_folders.games_label(games)
    if isinstance(source, (list, tuple)):
        return str(source[0]) if len(source) == 1 else f"{len(source)} folders"
    return str(source)


def same_source(a, b):
    games_a, games_b = source_games(a), source_games(b)
    if games_a or games_b:
        return games_a == games_b
    return library_walk.library_roots(a) == library_walk.library_roots(b)


# header + optional --path -> the source to build; LibrarySkip when the header isn't defined, LibraryError on conflict
def source_for(header, cli_paths=None):
    defined = configured(header)
    if cli_paths:
        source = cli_source(cli_paths)
        if defined is not None and not same_source(defined, source):
            raise LibraryError(f"--header {header} is already set up in config.py with a different path - "
                               f"use another name for this scan")
        return source
    if defined is None:
        raise LibrarySkip(f"{header} isn't in config.py - add it to MORE_LIBRARIES, or give --path",
                          "not in config.py - add it to MORE_LIBRARIES, or give --path")
    return defined


# source -> (song folders to walk, notes); LibrarySkip when nothing can be walked, LibraryError for an unreadable game
def resolve(source, setting="--path"):
    notes = []
    games = source_games(source)
    if games:
        _found, located = song_folders.locate(games, "config.py", getattr(config, "CH_PORTABLE_PATH", None),
                                              getattr(config, "YARG_DATA_PATH", None))
        if located.fatal:
            raise LibraryError(located.error)
        if located.error:
            raise LibrarySkip(located.error, "no song folders found")
        notes.extend(located.notes)
        listed = [folder for game in games for folder in located.folders.get(game, ())]
    else:
        listed = [source] if isinstance(source, str) else list(source)
    roots = library_walk.library_roots(listed)
    present = []
    for root in roots:
        if root.is_dir():
            present.append(root)
        else:
            notes.append(f"Song folder not found, skipped: {root}")
    if not present:
        fix = "add song folders in the game" if games else f"check {setting} in config.py"
        skip = LibrarySkip(f"No song folders found - {fix}", "no song folders found")
        skip.notes = notes
        raise skip
    return present, notes


# the games a cache's songs came from, for the "Rescan songs in ..." line after a write
def rescan_line(games):
    names = games or ("ch", "yarg")
    return f"Rescan songs in {' and '.join(song_folders.NAMES[g] for g in names)}"


# ------------------
# several libraries
# ------------------

# run(header) for each header; one header: errors propagate, several: a LibrarySkip skips that library
# -> list of (header, reason) skipped; prints the summary line
def run_each(headers, run):
    if len(headers) == 1:
        run(headers[0])
        return []
    skipped = []
    for header in headers:
        try:
            run(header)
        except LibrarySkip as exc:
            print(f"\n{header} skipped - {exc.reason}")
            skipped.append((header, exc.reason))
    if skipped:
        print(f"\n{len(skipped)} of {len(headers)} libraries skipped: {', '.join(h for h, _r in skipped)}\n")
    return skipped


# --header values -> list of headers, each checked as a file name (None/[] -> [HEADER])
def headers_from(values):
    headers = list(dict.fromkeys(values)) if values else [config.HEADER]
    for header in headers:
        try:
            timestamp.validate_header(header)
        except ValueError as exc:
            raise LibraryError(str(exc)) from None
    return headers


def missing_cache(header):
    return LibrarySkip(f"No cache for {header} yet - run build.py --header {header}",
                       f"no cache yet - run build.py --header {header}")


def as_paths(roots):
    return [str(pathlib.Path(r)) for r in roots]