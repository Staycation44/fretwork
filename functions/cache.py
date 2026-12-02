"""
CACHE - The cache save/load pieces and retrieval code generation
BUILD writes a cache of all the song data needed from a library's song folders (config.py / --path)
ANALYZE and RENDER can read from caches to generate metrics/visuals

Shape:
    {
        'header':         str,                 # HEADER the cache was built under (used for backup/output names)
        'generated_at':   str,
        'search_paths':   [str],               # the song folders walked (resolved)
        'library_source': str,                 # where the songs came from, as shown: a path or "Clone Hero + YARG"
        'library_games':  ('ch', 'yarg') | ('ch',) | ('yarg',) | None,   # None: a folder source
        'codes':          {code: song_path},   # code = 8-digit song hash + level letter + instrument letter
        'songs': {
            song_path: {
                'song_path':     str,
                'meta':          {...},   # trimmed ini row, incl. per-instrument Difficulty dict (Expert-referenced,
                                          # None where song.ini has no diff_* tag)
                'source_format': 'chart' | 'mid' | 'dta',
                'checksums':     {'notes.mid': md5, 'sha1:notes.mid': sha1, ...},   # per notes file read
                'found_at':      str,     # the path the walk found it at (not resolved; a container's file)
                'copies':        [{'path', 'found_at', 'kind', 'checksums'}, ...],  # the same chart elsewhere,
                                          # not parsed (kind: 'folder' | 'sng' | 'pack'), empty when there are none
                'codes':         {instrument_key: {level_key: code, ...}, ...},
                'instruments': {
                    instrument_key: {
                        level_key: {
                            'notes': {
                                'time_ms': ndarray,   # sorted
                                'lanes':   ndarray uint8,  # bitmask, bit N = lane N
                            },
                        },
                        ...  # only levels actually charted for this instrument
                    },
                    ...  # only instruments actually present for this song
                    # 'drums' entries have two different streams (hands and kick)
                    #     'notes': {
                    #         'hand_mask': {'time_ms': ndarray, 'lanes': ndarray uint8},
                    #         'kick_mask': {'time_ms': ndarray, 'lanes': ndarray uint8},
                    #     }
                    # 'vocals' entries are Expert only, with three streams side by side at the level
                    #     'notes': {                           # sung, pitched, non-talkie
                    #         'time_ms':        ndarray,       # sorted
                    #         'end_ms':         ndarray,
                    #         'pitch':          ndarray uint8, # midi note 36-84
                    #         'is_placeholder': ndarray bool,  # '+$' hold filler, not a new syllable
                    #         'is_slide':       ndarray bool,  # '+' pitch glide, not a new syllable
                    #     },
                    #     'talkie': { # rap/spoken
                    #         'time_ms': ndarray,
                    #         'end_ms':  ndarray, # authored note-off (RB style), NaN for GH lyric-only
                    #                             # - not read by vocal_density, which uses a fixed talkie length
                    #     },
                    #     'percussion': {'time_ms': ndarray, 'end_ms': ndarray},   # note 96 taps, render only
                    # 'harmonies' entries are Expert only (2+ parts), one vocals-shaped entry per part
                    #     'parts': {'harm1': {notes/talkie/percussion}, 'harm2': {...}, 'harm3': {...}},
                },
                'roll_spans': {'drums': {level_key: [(start_ms, end_ms, 'single'|'double'), ...], ...}},
                # roll lanes available per level
            },
            ...
        },
    }

Every level charted for an instrument is cached (whatever combination of E/M/H/X)

Caches should be managed based on timestamp / generation time & date

When generated with errors, a CSV is produced alongside the cache with details

Retrieval codes are per the 8-digit song hash + a level (E/M/H/X) + instrument (G/C/R/B/K/D/V/H)
'04821993' + Expert + Bass -> '04821993XB'
Render uses the code to define the instrument/level

Drums requires roll spans to calculate correctly so those are paired to the code as well

Vocals only exist at Expert, talkie/percussion streams are carried with the code for render
"""

import hashlib
import pickle

from functions import instruments, timestamp

# Hash-derived retrieval codes digit length (pre level/instrument suffix)
CODE_LEN = 8
SUFFIX_LEN = 2  # level letter + instrument letter

# Retrieval codes
def _hash_code(song_path, digits):
    digest = hashlib.sha1(song_path.encode('utf-8')).hexdigest()
    return int(digest, 16) % (10 ** digits)

# assigns the numeric 8-digit code per song
def assign_song_codes(song_paths, digits=None):
    digits = digits or CODE_LEN
    span = 10 ** digits

    song_paths = list(song_paths)
    if len(song_paths) > span // 2:
        raise ValueError(
            f"{len(song_paths)} songs is too many for {digits}-digit codes; "
            f"raise cache.CODE_LEN"
        )

    taken = {}
    for song_path in sorted(song_paths):
        code_int = _hash_code(song_path, digits)
        while code_int in taken:
            code_int = (code_int + 1) % span
        taken[code_int] = song_path

    codes = {path: str(code).zfill(digits) for code, path in taken.items()}

    assert len(set(codes.values())) == len(codes), "code collision survived probing"
    return codes


# Builds the full song+instrument+level -> code map for every
# (song_path, instrument_key, level_key) triple present
def assign_codes(song_instrument_level_triples, digits=None):
    triples = list(song_instrument_level_triples)
    song_paths = sorted({song_path for song_path, _, _ in triples})
    song_codes = assign_song_codes(song_paths, digits)

    codes = {}
    for song_path, instrument_key, level_key in triples:
        suffix = (
            instruments.LEVEL_CODE_SUFFIX[level_key]
            + instruments.CODE_SUFFIX[instrument_key]
        )
        codes[(song_path, instrument_key, level_key)] = song_codes[song_path] + suffix

    assert len(set(codes.values())) == len(codes), "song+instrument+level code collision"
    return codes

# Header a loaded cache belongs to - stored in the cache by build
# else parsed from the {header}_cache_{ts} filename
def resolve_header(cache, cache_path=None, explicit_header=None, fallback=None):
    stored = cache.get('header')
    if stored is None and cache_path is not None:
        stored, _ts = timestamp.split_cache_name(cache_path)
    if stored is None:
        return explicit_header or fallback
    if explicit_header is not None and explicit_header != stored:
        print(f"Warning: --header '{explicit_header}' doesn't match this cache's header '{stored}' - using '{stored}'")
    return stored


# Persistence
def save(cache, cache_path):
    with open(cache_path, 'wb') as f:
        pickle.dump(cache, f, protocol=pickle.HIGHEST_PROTOCOL)
    return cache_path

def load(cache_path):
    with open(cache_path, 'rb') as f:
        return pickle.load(f)

# Lookup retrieval codes - str or int w/ zero padding
# '421XB' and '00000421XB' both work, Last 2 chars are level & instrument
def entries_by_code(cache, codes):
    entries = []
    missing = []

    for raw in codes:
        raw = str(raw).strip()

        if len(raw) < SUFFIX_LEN + 1 or not raw[-1].isalpha() or not raw[-2].isalpha():
            missing.append(raw)
            continue

        instrument_letter = raw[-1].upper()
        level_letter = raw[-2].upper()

        if (instrument_letter not in instruments.SUFFIX_TO_INSTRUMENT
                or level_letter not in instruments.SUFFIX_TO_LEVEL):
            missing.append(raw)
            continue

        digits_part = raw[:-SUFFIX_LEN].zfill(CODE_LEN)
        full_code = digits_part + level_letter + instrument_letter

        song_path = cache['codes'].get(full_code)
        if song_path is None:
            missing.append(raw)
            continue

        song = cache['songs'].get(song_path)
        instrument_key = instruments.SUFFIX_TO_INSTRUMENT[instrument_letter]
        level_key = instruments.SUFFIX_TO_LEVEL[level_letter]

        instrument_levels = (song or {}).get('instruments', {}).get(instrument_key, {})
        inst_entry = instrument_levels.get(level_key)
        if inst_entry is None:
            missing.append(raw)
            continue

        # RemapDiff/CalcTier are anchored to Expert row's data
        expert_notes = instrument_levels.get('expert', {}).get('notes')

        # Roll spans - drums only to calc metrics correctly
        instrument_roll_spans = song.get('roll_spans', {}).get(instrument_key, {})
        roll_spans = instrument_roll_spans.get(level_key)
        expert_roll_spans = instrument_roll_spans.get('expert')

        entries.append({
            **inst_entry,
            'code': full_code,
            'song_path': song_path,
            'instrument': instrument_key,
            'level': level_key,
            'meta': song['meta'],
            'source_format': song['source_format'],
            'expert_notes': expert_notes,
            'roll_spans': roll_spans,
            'expert_roll_spans': expert_roll_spans,
            'song_instruments': song['instruments'] if instrument_key in ('vocals', 'harmonies') else None,
        })

    return entries, missing