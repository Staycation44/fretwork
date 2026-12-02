"""
CONFIG - Where to look for songs, what to name outputs, and some other settings

a HEADER is the source identifier (based on a folder path)
Outputs from BUILD or ANALYZE are named:
    {header}_{kind}_{timestamp}.{ext}

A header of "FullTest" gives you:
    FullTest_cache_08052026-0330.pkl, - from Build
    FullTest_errors_08052026-0330.csv, - from Build (with errors)
    FullTest_metrics_08052026-0330.xlsx, - from Analyze
    FullTest_BackupData.csv - from Build (for difficulty editing)

HEADER is the library Build / Analyze / Render use when no --header is given
--header NAME [NAME ...] picks other libraries: HEADER, or names from MORE_LIBRARIES
(Analyze and Render take any header that has a cache, including one-off --path builds)

Headers can't contain < > : " / | ? * or a backslash
"""

# ========
# LIBRARY
# ========
# only needs to be set if you  want to run folders other than the game libraries

# Your song library: a folder path, or using the games' set folders:
# "games" = Clone Hero + YARG, "ch" = Clone Hero only, "yarg" = YARG only (release + nightly)
# if you set a file path, make sure it retains the r and "" (default ch = r"C:\Users\user\Documents\Clone Hero\Songs")
LIBRARY_PATH = r"games"

# main Library name
HEADER = "Library"

# OPTIONAL - more path options, {"header": "path"}
# Same choices as LIBRARY_PATH, or a list of folders
# save other library here and run using --header NAME to run one, or --header NAME1 NAME2 NAME3 to run several
# python -m build --header NAME
# python -m analyze --header NAME1 NAME2 NAME3
MORE_LIBRARIES = {
    # "Games":    "games",
    # "Pack2026": r"C:\Downloads\Pack 2026",
    # "TestSet":  [r"M:\Test\Official", r"M:\Test\Customs"],
    "FullBandv4": r"M:\GH RB Analysis Files",
    "GHKnockoffs": r"M:\GH Knockoffs",
    "FNFv2": r"M:\FNFestivaltoRB-main",
    "GH2DX": r"M:\GH2 Customs",
    "RewriteTest": r"M:\GH RB Analysis Files - Copy",
}

# ------------------
# PORTABLE INSTALLS - only if needed/errors
# ------------------

# Set Clone Hero portable install folder
CH_PORTABLE_PATH = None

# Set YARG's data folder (settings.json) - YARG's "Open Persistent Data Path" button opens it
YARG_DATA_PATH = None


# ========
# ANALYZE 
# ========
# spreadsheet settings

# XLSX_LEVELS controls which of Easy/Medium/Hard/Expert are written to the spreadsheet
# takes any combination of "EMHX" or "ALL" (Easy + Expert = "EX", Medium only = "M", etc.)
XLSX_LEVELS = "X"

# This controls whether the spreadsheet includes the extra metrics (VPS/NPS subtypes, N, V, COV)
# default is false, just producing D, Remap, CalcTier, True to add extra hidden columns for diagnostics
EXTRA_METRICS = False


# ======================================================================
# SONG.INI WRITES - off unless set (applies to the library being analyzed)
# DON'T EDIT UNLESS YOU KNOW WHAT YOU'RE DOING
# ======================================================================

# DIFF_WRITE_MODE controls what ANALYZE does with the calculated difficulty:
#    None        - don't touch song.ini at all (default)
#   "CalcTier"   - write the continuous log-scaled tier to each instrument's own diff_*
#   "RemapDiff"  - writes the manual 0-6 remap instead to each instrument's own diff_*
#   "Restore"    - restore every song.ini's diff_* tags to backup from BUILD - always all instruments
#
# Mode names aren't case sensitive ("calctier" works) anything unrecognized stops ANALYZE before it starts
# Overridable per-run with --diff-mode on ANALYZE (--diff-mode None writes nothing, overrides included)
# Safest to leave this at None and use --diff-mode when you actually want to override
# Writes run on one library at a time, and reach every copy of a song (the same chart in more than one folder)
DIFF_WRITE_MODE = "CalcTier" # None | "CalcTier" | "RemapDiff" | "Restore"

# DIFF_WRITE_OVERRIDES lets specific instruments use a different mode than DIFF_WRITE_MODE (or skip writing)
#   - applies even when DIFF_WRITE_MODE is None - only the instruments listed here are written
#   - ignored when DIFF_WRITE_MODE is "Restore" (Restore always covers every instrument)
#   - "Restore" isn't a valid override, and unknown instrument keys stop ANALYZE before it starts

# instrument keys: guitar, coop, rhythm, bass, keys, drums, vocals, harmonies, band
# with DIFF_WRITE_MODE = "CalcTier" above and OVERRIDES set as:  {"drums": "RemapDiff", "bass": None}
#      drums gets the 0-6 remap, bass is left untouched, every other instrument gets CalcTier
DIFF_WRITE_OVERRIDES = {} # {instrument_key: "CalcTier" | "RemapDiff" | None}


# =========
# ADVANCED - probably don't touch these
# =========

#-----------------
# parallelization
#-----------------
# Caps how many worker processes mid_loop/chart_loop spawn to parse your library in parallel.
# best to leave this alone, it runs really fast now and you don't need to use this as a CPU benchmark...
PARSE_MAX_WORKERS = None

#------------------------------
# Output directories - DON'T NEED TO EDIT, these dump to the tool's folder
# relative paths are anchored to the tool's folder
#------------------------------
# cache / errors / backup deliberately share one folder
OUTPUT_DIRS = {
    'cache':   'caches',
    'errors':  'caches',
    'backup':  'caches',
    'metrics': 'metrics',
}
RENDER_DIR = 'renders'