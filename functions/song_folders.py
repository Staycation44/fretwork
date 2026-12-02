"""
SONG_FOLDERS: the song folders Clone Hero and YARG list in their own settings

    YARG         <data folder>/settings.json -> "SongFolders", for every YARG data folder (every build)
    Clone Hero   <Clone Hero folder>/settings.ini -> [directories] path0, path1, ... (+ its own Songs folder)

YARG's data folders (each holds settings.json and scores/scores.db):
    launcher nightly       <yarg_data_root>/nightly
    launcher release       <yarg_data_root>/release
    portable download      <yarg_data_root> itself
    anywhere else          YARG_DATA_PATH: only that folder is read

Clone Hero's settings.ini:
    Windows    <Documents>/Clone Hero (the real Documents folder, asked of Windows), then
               %USERPROFILE%/OneDrive/Documents/Clone Hero, then %USERPROFILE%/Documents/Clone Hero
    macOS      ~/Clone Hero
    Linux      ~/.clonehero
    CH_PORTABLE_PATH set: <it>/PlayerData if that exists (a portable install), else <it> itself (a moved
               Documents folder), and nothing else
"""

import configparser
import dataclasses
import json
import os
import pathlib
import platform
import re

NAMES = {"ch": "Clone Hero", "yarg": "YARG"}
SETTING = {"ch": "CH_PORTABLE_PATH", "yarg": "YARG_DATA_PATH"}
SETTINGS_FILE = {"ch": "settings.ini", "yarg": "settings.json"}

OK, MISSING, EMPTY, UNREADABLE = "ok", "missing", "empty", "unreadable"

# Windows FOLDERID_Documents
_DOCUMENTS_ID = (0xFDD39AD0, 0x238F, 0x46AF, (0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))

_PATH_KEY = re.compile(r"path(\d+)$", re.IGNORECASE)


@dataclasses.dataclass(frozen=True)
class Found:
    game: str               # "ch" | "yarg"
    state: str              # "ok" | "missing" (no settings file) | "empty" (file lists no folders) | "unreadable"
    folders: tuple = ()     # Paths in the game's order, blanks dropped
    checked: tuple = ()     # (settings file, "found" | "not found" | "no song folders" | "can't be read")
    note: str = ""          # detail for an unreadable file


@dataclasses.dataclass(frozen=True)
class Located:
    folders: dict           # {game: (Path, ...)} for the games that gave folders
    notes: tuple            # one-line notes about a game that was skipped
    error: str = ""         # set when the run can't go on (the message to print)
    fatal: bool = False     # True for an unreadable settings file: stop every library, not just this one


def _system():
    return platform.system()


def _dedupe(paths):
    out, seen = [], set()
    for path in paths:
        key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            out.append(pathlib.Path(path))
    return out


# --------
# YARG
# --------

def yarg_data_root():
    system, home = _system(), pathlib.Path.home()
    if system == "Windows":
        return pathlib.Path(os.environ.get("USERPROFILE", home)) / "AppData" / "LocalLow" / "YARC" / "YARG"
    if system == "Darwin":
        return home / "Library" / "Application Support" / "YARC" / "YARG"
    return home / ".config" / "unity3d" / "YARC" / "YARG"


# YARG_DATA_PATH only, when set; else launcher nightly, launcher release, a portable download
def yarg_data_folders(data_path=None):
    if data_path:
        return [pathlib.Path(data_path)]
    root = yarg_data_root()
    return [root / "nightly", root / "release", root]


# one data folder -> (state, folders, settings.json path, detail)
def yarg_song_folders(data_folder):
    file = pathlib.Path(data_folder) / "settings.json"
    if not file.is_file():
        return MISSING, (), file, ""
    try:
        data = json.loads(file.read_bytes().decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("not a settings object")
        listed = data.get("SongFolders") or []
        if not isinstance(listed, list) or not all(isinstance(p, str) or p is None for p in listed):
            raise ValueError("SongFolders isn't a list of folders")
    except (OSError, ValueError) as exc:
        return UNREADABLE, (), file, str(exc)
    folders = tuple(_dedupe(p.strip() for p in listed if p and p.strip()))
    return (OK if folders else EMPTY), folders, file, ""


# every data folder's song folders, unioned in order
def find_yarg(data_folders=None):
    folders, checked, states = [], [], []
    for data_folder in (data_folders if data_folders is not None else yarg_data_folders()):
        state, listed, file, detail = yarg_song_folders(data_folder)
        states.append(state)
        if state == UNREADABLE:
            return Found("yarg", UNREADABLE, (), tuple(checked) + ((file, "can't be read"),), detail)
        if state == MISSING:
            checked.append((file, "not found"))
            continue
        checked.append((file, "found" if listed else "no song folders"))
        folders.extend(listed)
    folders = tuple(_dedupe(folders))
    if folders:
        return Found("yarg", OK, folders, tuple(checked))
    return Found("yarg", EMPTY if EMPTY in states else MISSING, (), tuple(checked))


# ------------
# Clone Hero
# ------------

# Windows: the Documents folder, None if the lookup fails or elsewhere
def documents_folder():
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

        d1, d2, d3, d4 = _DOCUMENTS_ID
        guid = GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4))
        out = ctypes.c_wchar_p()
        result = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out))
        try:
            value = out.value if result == 0 else None
        finally:
            ctypes.windll.ole32.CoTaskMemFree(out)
        path = pathlib.Path(value) if value else None
        return path if path is not None and path.is_dir() else None
    except Exception:
        return None


# the folders a settings.ini may be in, in the order they're checked
def ch_settings_folders(override=None):
    if override:
        override = pathlib.Path(override)
        player_data = override / "PlayerData"
        return [player_data if player_data.is_dir() else override]
    system, home = _system(), pathlib.Path.home()
    if system == "Windows":
        profile = pathlib.Path(os.environ.get("USERPROFILE", home))
        documents = documents_folder()
        candidates = ([documents / "Clone Hero"] if documents else []) + [
            profile / "OneDrive" / "Documents" / "Clone Hero", profile / "Documents" / "Clone Hero"]
        return _dedupe(candidates)
    if system == "Darwin":
        return [home / "Clone Hero"]
    return [home / ".clonehero"]


def _ini_text(file):
    raw = file.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


# one Clone Hero folder -> (state, folders, settings.ini path, detail)
# its own Songs folder is added if it exists
def ch_song_folders(folder):
    folder = pathlib.Path(folder)
    file = folder / "settings.ini"
    if not file.is_file():
        return MISSING, (), file, ""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(_ini_text(file))
    except (OSError, configparser.Error) as exc:
        return UNREADABLE, (), file, str(exc).splitlines()[0] if str(exc) else type(exc).__name__
    listed = []
    if parser.has_section("directories"):
        numbered = []
        for key, value in parser.items("directories"):
            match = _PATH_KEY.match(key.strip())
            if match and value and value.strip():
                numbered.append((int(match.group(1)), value.strip()))
        listed = [value for _n, value in sorted(numbered)]
    default = folder / "Songs"
    if default.is_dir():
        listed.append(default)
    folders = tuple(_dedupe(listed))
    return (OK if folders else EMPTY), folders, file, ""


# the first candidate folder holding a settings.ini is the one Clone Hero uses
def find_ch(settings_folders=None, override=None):
    candidates = settings_folders if settings_folders is not None else ch_settings_folders(override)
    checked = []
    for folder in candidates:
        state, folders, file, detail = ch_song_folders(folder)
        if state == MISSING:
            checked.append((file, "not found"))
            continue
        status = {OK: "found", EMPTY: "no song folders", UNREADABLE: "can't be read"}[state]
        return Found("ch", state, folders, tuple(checked) + ((file, status),), detail)
    return Found("ch", MISSING, (), tuple(checked))


# ---------------------
# both games, messages
# ---------------------

def games_label(games):
    return " + ".join(NAMES[g] for g in games)


def _checked_lines(found_list):
    return [f"  {file} ({status})" for found in found_list for file, status in found.checked]


# the Found for each game -> Located; settings_file names the tool's settings file in messages
def combine(found_list, settings_file):
    found_list = list(found_list)
    for found in found_list:
        if found.state == UNREADABLE:
            file = found.checked[-1][0] if found.checked else SETTINGS_FILE[found.game]
            name = NAMES[found.game]
            return Located({}, (), f"{name}'s {SETTINGS_FILE[found.game]} can't be read: {file}\n"
                                   f"Close {name} and run again", fatal=True)
    folders = {f.game: f.folders for f in found_list if f.state == OK}
    if folders:
        notes = []
        for found in found_list:
            if found.state == OK:
                continue
            others = games_label(g for g in folders)
            if found.state == MISSING:
                notes.append(f"{NAMES[found.game]}: not installed - using {others}'s song folders only")
            else:
                notes.append(f"{NAMES[found.game]}: lists no song folders - using {others}'s only")
        return Located(folders, tuple(notes))
    if len(found_list) == 1:
        found = found_list[0]
        name, setting = NAMES[found.game], SETTING[found.game]
        where = ("somewhere else, or Documents moved" if found.game == "ch" else "data somewhere else")
        if found.state == EMPTY:
            head, fix = f"{name} lists no song folders", f"Add song folders in {name}"
        else:
            head, fix = f"{name}'s {SETTINGS_FILE[found.game]} not found", f"{name} {where}: set {setting} in {settings_file}"
        return Located({}, (), "\n".join([head, "Checked:", *_checked_lines(found_list), fix]))
    games = [f.game for f in found_list]
    return Located({}, (), "\n".join([
        "No song folders found", "Checked:", *_checked_lines(found_list),
        f"Add song folders in {' or '.join(NAMES[g] for g in games)} - installed somewhere else: set "
        f"{' or '.join(SETTING[g] for g in games)} in {settings_file}"]))


# convenience: find and combine the games named ("ch", "yarg") with the two location settings
def locate(games, settings_file, ch_override=None, yarg_data_path=None):
    found = []
    for game in games:
        if game == "ch":
            found.append(find_ch(override=ch_override))
        elif game == "yarg":
            found.append(find_yarg(yarg_data_folders(yarg_data_path)))
        else:
            raise ValueError(f"unknown game {game!r}")
    return found, combine(found, settings_file)


# CH_PORTABLE_PATH / YARG_DATA_PATH startup checks -> an error message, or ""
def check_location_settings(settings_file, ch_override=None, yarg_data_path=None):
    if ch_override:
        path = pathlib.Path(ch_override)
        if not any((path / name).exists() for name in ("GameData", "PlayerData", "settings.ini")):
            return f"{settings_file}: CH_PORTABLE_PATH has no GameData, PlayerData or settings.ini: {path}"
    if yarg_data_path:
        path = pathlib.Path(yarg_data_path)
        if not ((path / "settings.json").exists() or (path / "scores").exists()):
            return f"{settings_file}: YARG_DATA_PATH has no settings.json or scores folder: {path}"
    return ""