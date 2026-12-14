"""
INSTRUMENTS - Central definition of every supported instrument:
    - which .mid track name(s) map to it
    - which .chart section name maps to it, per level
    - which .mid pitch block maps to it, per level
    - which song.ini tag holds its (Expert-referenced) difficulty
    - the single-letter suffixes used in retrieval codes (level + instrument)
    - whether it supports open notes
    - column details for xlsx generation
    - terminal output block for inst/level for build/analyze

Track/section names sourced from TheNathannator's GuitarGame_ChartFormats documentation

LEGACY FALLBACK: notes.chart's legacy 'SingleBass' is a fallback for bass

LEVELS (EMHX)
    - Both formats chart up to four levels per instrument - Easy, Medium, Hard, Expert.
    - .chart differentiates by section name prefix only (ExpertSingle)
    - .chart note numbering (0-4 fret, 7 open) is identical across all four sections
    - .mid differentiates by pitch block instead
    - .mid track names don't change per level

A given song may chart anywhere from 1 to all 4 levels for a given instrument

DRUMS
- splitting note streams out to have hands and kick separated
- 1x & 2x columns/suffix conventions to support both for one song row

VOCALS/HARMONIES
- splitting note streams into Pitch / Talkies / Percussion
- No levels (everything treated as Expert)
- HARM1-3 parsed into one 'harmonies' entry (combined in game and for diff tag tiering)
- Shares the Vocals sheet: split Lead / Harmonies, code letters V / H
"""

from collections import namedtuple

# instrument keys, display/iteration order
INSTRUMENT_KEYS = ['guitar', 'coop', 'rhythm', 'bass', 'keys', 'drums', 'vocals', 'harmonies']

DISPLAY_NAMES = {
    'guitar':    'Guitar',
    'coop':      'Co-op Guitar',
    'rhythm':    'Rhythm Guitar',
    'bass':      'Bass',
    'keys':      'Keys',
    'drums':     'Drums',
    'vocals':    'Vocals',
    'harmonies': 'Harmonies',
}

# level keys, display/iteration order
LEVEL_KEYS = ['easy', 'medium', 'hard', 'expert']

# full-word label per level, used for xlsx & render headers
# (Expert Guitar / Medium Bass)
LEVEL_DISPLAY_NAMES = {
    'easy':   'Easy',
    'medium': 'Medium',
    'hard':   'Hard',
    'expert': 'Expert',
}

# .mid track name(s) per instrument, unaffected by level (pitch blocks)
# Guitar carries the GH1-era 'T1 GEMS' legacy fallback
# Harmonies span three tracks, see HARMONY_TRACK_NAMES below
MID_TRACK_NAMES = {
    'guitar':    ['PART GUITAR', 'T1 GEMS'],
    'coop':      ['PART GUITAR COOP'],
    'rhythm':    ['PART RHYTHM'],
    'bass':      ['PART BASS'],
    'keys':      ['PART KEYS'],
    'drums':     ['PART DRUMS'],
    'vocals':    ['PART VOCALS'],
    'harmonies': [],
}

# harmony part key -> .mid track name(s), first found wins
# 'PART HARMn' is the alternative naming listed in TheNathannator's docs (RBN2 template default)
HARMONY_PARTS = ['harm1', 'harm2', 'harm3']
HARMONY_TRACK_NAMES = {
    'harm1': ['HARM1', 'PART HARM1'],
    'harm2': ['HARM2', 'PART HARM2'],
    'harm3': ['HARM3', 'PART HARM3'],
}

# .mid pitch block base per level, per TheNathannator's 5-Fret Guitar mid docs:
#   lane N (0-4, GRBYO) = base + N
#   open note           = base - 1
# Same block layout applies to every 5-fret instrument track (guitar/coop/rhythm/bass/keys).
# Drums reuses these same per-level bases
#   hand lanes N (1-5, supporting 4 and 5 lane) = base + N
#   kick 1x = base, kick 2x = base - 1 (expert only)
MID_PITCH_BASE = {
    'expert': 96,
    'hard':   84,
    'medium': 72,
    'easy':   60,
}

# .chart section base name per instrument (level prefix stripped) -
# Bass carries the 'SingleBass' legacy fallback, checked after 'DoubleBass' at every level
CHART_BASE_SECTIONS = {
    'guitar':    ['Single'],
    'coop':      ['DoubleGuitar'],
    'rhythm':    ['DoubleRhythm'],
    'bass':      ['DoubleBass', 'SingleBass'],
    'keys':      ['Keyboard'],
    'drums':     ['Drums'],
    'vocals':    [],  # .chart has no vocals - required to prevent errors
    'harmonies': [],  # same
}

# CHART_SECTIONS[instrument_key][level_key] -> ordered list of section names to try,
# e.g. CHART_SECTIONS['bass']['hard'] == ['HardDoubleBass', 'HardSingleBass']
# the .chart level prefix is the level's display name (Expert/Hard/Medium/Easy)
CHART_SECTIONS = {
    instrument_key: {
        level_key: [f'{LEVEL_DISPLAY_NAMES[level_key]}{base}' for base in bases]
        for level_key in LEVEL_KEYS
    }
    for instrument_key, bases in CHART_BASE_SECTIONS.items()
}

# song.ini Difficulty tag per instrument - Expert-referenced only
# song.ini has no level based tag so assuming the Expert tiering as canonical
# RemapDiff/CalcTier reuse this against the Expert row's D for E/M/H tier display + write/restore

# ORDER MATTERS: this order is the backup CSV column order
# ini_updater.migrate_backup_header can only append new columns at the end
DIFF_TAGS = {
    'guitar':    'diff_guitar',
    'coop':      'diff_guitar_coop',
    'rhythm':    'diff_rhythm',
    'bass':      'diff_bass',
    'keys':      'diff_keys',
    'drums':     'diff_drums',
    'vocals':    'diff_vocals',
    'band':      'diff_band',
    'harmonies': 'diff_vocals_harm',
}

# instrument suffix for retrieval code
CODE_SUFFIX = {
    'guitar':    'G',
    'coop':      'C',
    'rhythm':    'R',
    'bass':      'B',
    'keys':      'K',
    'drums':     'D',
    'vocals':    'V',
    'harmonies': 'H',
}

SUFFIX_TO_INSTRUMENT = {suffix: key for key, suffix in CODE_SUFFIX.items()}

# level suffix for retrieval code
LEVEL_CODE_SUFFIX = {
    'easy':   'E',
    'medium': 'M',
    'hard':   'H',
    'expert': 'X',
}
SUFFIX_TO_LEVEL = {suffix: key for key, suffix in LEVEL_CODE_SUFFIX.items()}

# lane-mask bit for an open note, shared by the mid and chart parsers (bits 0-4 are GRBYO)
OPEN_BIT = 7

# Keys has no mechanically reasonable open notes
# Drums has no open-note (kick replaces), defensive exclusion
SUPPORTS_OPEN_NOTES = {
    'guitar': True,
    'coop':   True,
    'rhythm': True,
    'bass':   True,
    'keys':   False,
    'drums':  False,
}

# analyze.py xlsx tab grouping by instrument
# EMHX is a filterable column within each tab not a separate tab
# Lead vocals + harmonies share the Vocals tab, split by Type (Lead / Harmonies)
SHEET_GROUPS = {
    'Guitar': ['guitar', 'coop', 'rhythm'],
    'Bass':   ['bass'],
    'Keys':   ['keys'],
    'Drums':  ['drums'],
    'Vocals': ['vocals', 'harmonies'],
    'Band':   ['band'],
}

# --------------------------------------------------------------------------
# Sheet profiles - one record per xlsx tab shape
# Guitar/Bass/Keys are all fret-shaped (single D column, raw NPS/VPS diagnostics)
# Drums (D_1x/D_2x), Vocals (no EMHX), and Band each get their own shape
# used for analyze and xlsx formatting
# --------------------------------------------------------------------------
SheetProfile = namedtuple('SheetProfile', [
    'column_order',  # full column set, in xlsx write order
    'hidden_cols',   # subset of column_order dropped/hidden
    'float_cols',    # numeric columns formatted X.XX
    'scaled_cols',   # difficulty columns getting the green-yellow-red color scale
    'sort_col',      # column the sheet is sorted by, descending
])

# Key columns (functions/keys.py): always written and always hidden
KEY_COLS = ['md5', 'md5_alt', 'sha1', 'sha1_alt', 'rb_song_id', 'copy_keys', 'games']

# 5 fret (Guitar/Bass/Keys)
FRET_COLUMN_ORDER = [
    'Code', 'Song Title', 'Artist', 'Level', 'Type', 'Charter', 'Release', 'Official',
    'NoteCount', 'DurationS', 'Difficulty', 'D', 'RemapDiff', 'CalcTier',
    'pNPS', 'aNPS', 'medNPS', 'stdNPS', 'pVPS', 'aVPS', 'medVPS', 'stdVPS',
    'N', 'V', 'CoV', 'STAM',
    *KEY_COLS,
]
FRET_HIDDEN_COLS = ['pNPS', 'aNPS', 'medNPS', 'stdNPS',
                     'pVPS', 'aVPS', 'medVPS', 'stdVPS',
                     'N', 'V', 'CoV', 'STAM']
FRET_FLOAT_COLS = {'aNPS', 'pNPS', 'stdNPS', 'medNPS', 'aVPS', 'pVPS', 'stdVPS', 'medVPS', 'N', 'V', 'CoV', 'STAM', 'D'}
FRET_SCALED_COLS = ['D', 'RemapDiff', 'CalcTier']

# Drums: headline metadata + D_1x/D_2x, plus the diagnostic breakdown
DRUM_HAND_DIAG_COLS = [
    'pHPS', 'aHPS', 'medHPS', 'stdHPS',
    'pTPS', 'aTPS', 'medTPS', 'stdTPS',
    'H', 'T',
    'STAM',
]

# unsuffixed field names, shared by both kick readings - _drum_kick_diag_cols
# below suffixes these for the xlsx column list; analyze.py reads the same
# list, unsuffixed, straight off {**reading, **r}.
DRUM_KICK_DIAG_BASE = [
    'pKPS', 'aKPS', 'medKPS', 'stdKPS',
    'K', 'CoV',
]


def _drum_kick_diag_cols(suffix):
    return [f'{base}_{suffix}' for base in DRUM_KICK_DIAG_BASE]


DRUM_KICK_DIAG_COLS_1X = _drum_kick_diag_cols('1x')
DRUM_KICK_DIAG_COLS_2X = _drum_kick_diag_cols('2x')
DRUM_DIAG_COLS = [*DRUM_HAND_DIAG_COLS, *DRUM_KICK_DIAG_COLS_1X, *DRUM_KICK_DIAG_COLS_2X]

DRUM_COLUMN_ORDER = [
    'Code', 'Song Title', 'Artist', 'Level', 'Type', 'Charter', 'Release', 'Official',
    'NoteCount_1x', 'NoteCount_2x', 'DurationS', 'Difficulty', 'D_1x', 'D_2x', 'RemapDiff', 'CalcTier',
    *DRUM_DIAG_COLS,
    *KEY_COLS,
]
DRUM_FLOAT_COLS = {*DRUM_DIAG_COLS, 'D_1x', 'D_2x'}
DRUM_HIDDEN_COLS = list(DRUM_DIAG_COLS)
DRUM_SCALED_COLS = ['D_1x', 'D_2x', 'RemapDiff', 'CalcTier']

# Vocals: headline metadata + D, plus the diagnostic breakdown
# Harmonies rows fill VOCAL_DIAG_COLS from the hardest part
# HARMONY_DIAG_COLS - every part's own D
VOCAL_DIAG_COLS = [
    'Pitches', 'maxPitch', 'talkieFrac',
    'pPPS', 'aPPS', 'medPPS', 'stdPPS',
    'pSPS', 'aSPS', 'medSPS', 'stdSPS',
    'P', 'R', 'S', 'CoV', 'STAM',
]

# per-part harmony D, labelled H1-H3
HARMONY_PART_LABELS = {'harm1': 'H1', 'harm2': 'H2', 'harm3': 'H3'}
HARMONY_DIAG_COLS = ['D_H1', 'D_H2', 'D_H3']

VOCAL_COLUMN_ORDER = [
    'Code', 'Song Title', 'Artist', 'Type', 'Charter', 'Release', 'Official',
    'NoteCount', 'DurationS', 'Difficulty', 'D', 'RemapDiff', 'CalcTier',
    *VOCAL_DIAG_COLS,
    *HARMONY_DIAG_COLS,
    *KEY_COLS,
]
VOCAL_HIDDEN_COLS = [*VOCAL_DIAG_COLS, *HARMONY_DIAG_COLS]
VOCAL_FLOAT_COLS = {*VOCAL_DIAG_COLS, *HARMONY_DIAG_COLS, 'D'} - {'Pitches', 'maxPitch'}
VOCAL_SCALED_COLS = ['D', 'RemapDiff', 'CalcTier']

# Band: one row per song
BAND_COLUMN_ORDER = [
    'Song Title', 'Artist', 'Release', 'Difficulty', 'Instruments',
    'RemapBandDiff', 'CalcBandTier',
]
BAND_HIDDEN_COLS = []
BAND_FLOAT_COLS = set()
BAND_SCALED_COLS = ['RemapBandDiff', 'CalcBandTier']

_FRET_PROFILE = SheetProfile(FRET_COLUMN_ORDER, FRET_HIDDEN_COLS, FRET_FLOAT_COLS, FRET_SCALED_COLS, 'D')
_DRUM_PROFILE = SheetProfile(DRUM_COLUMN_ORDER, DRUM_HIDDEN_COLS, DRUM_FLOAT_COLS, DRUM_SCALED_COLS, 'D_1x')
_VOCAL_PROFILE = SheetProfile(VOCAL_COLUMN_ORDER, VOCAL_HIDDEN_COLS, VOCAL_FLOAT_COLS, VOCAL_SCALED_COLS, 'D')
_BAND_PROFILE = SheetProfile(BAND_COLUMN_ORDER, BAND_HIDDEN_COLS, BAND_FLOAT_COLS, BAND_SCALED_COLS, 'CalcBandTier')

# one profile per sheet - keys must match SHEET_GROUPS above
SHEET_PROFILES = {
    'Guitar': _FRET_PROFILE,
    'Bass':   _FRET_PROFILE,
    'Keys':   _FRET_PROFILE,
    'Drums':  _DRUM_PROFILE,
    'Vocals': _VOCAL_PROFILE,
    'Band':   _BAND_PROFILE,
}
assert SHEET_PROFILES.keys() == SHEET_GROUPS.keys(), "SHEET_PROFILES and SHEET_GROUPS must name the same sheets"

# per-row label for 'Type' column
TYPE_LABELS = {
    'guitar':    'Lead',
    'coop':      'Co-op',
    'rhythm':    'Rhythm',
    'bass':      'Bass',
    'keys':      'Keys',
    'drums':     'Drums',
    'vocals':    'Lead',
    'harmonies': 'Harmonies',
}


# --------------------------------------------------------------------------
# Terminal reporting - shared by BUILD's cache summary and ANALYZE's row count
# --------------------------------------------------------------------------
# counts:     {instrument_key: {level_key: int}}
# levels:     which levels to show as columns
#             ANALYZE passes its XLSX_LEVELS selection here
# skip_empty: drop instrument rows with no counts in the shown levels
#             BUILD shows all, ANALYZE skips based on filters
def level_matrix(counts, levels=None, skip_empty=False):
    levels = list(levels) if levels is not None else list(LEVEL_KEYS)
    if not levels:
        return ''

    name_width = max(len(DISPLAY_NAMES[key]) for key in INSTRUMENT_KEYS)
    labels = [LEVEL_DISPLAY_NAMES[level] for level in levels]
    col_width = max(max(len(label) for label in labels), 5) + 2

    lines = [" " * (name_width + 4) + "".join(label.rjust(col_width) for label in labels)]

    for instrument_key in INSTRUMENT_KEYS:
        row = counts[instrument_key]
        if skip_empty and not any(row[level] for level in levels):
            continue
        lines.append(
            f"    {DISPLAY_NAMES[instrument_key]:<{name_width}}"
            + "".join(str(row[level]).rjust(col_width) for level in levels)
        )

    return "\n".join(lines)