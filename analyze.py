"""
ANALYZE - Loads the cache for config.HEADER & computes density metrics + difficulty values
for every instrument/EMHX-level present in the cache
Using Restore skips the calculations/spreadsheet generation and only restores song.inis to backed up values

pairs cache and spreadsheet together
    FullTest_cache_08052026-0330.pkl  ->  FullTest_metrics_08052026-0330.xlsx

    python analyze.py
    python analyze.py --header FullTest
    python analyze.py --header Library Pack2026      (one spreadsheet per library, from existing caches)
    python analyze.py --cache FullTest_cache_08052026-0330.pkl
    python analyze.py --diff-mode CalcTier
    python analyze.py --diff-mode Restore
    python analyze.py --diff-mode None        (writes nothing this run, DIFF_WRITE_OVERRIDES included)

Several libraries: each header's latest cache, one after another - a header with no cache is skipped with a note
song.ini reqrites can only be run on one library

Output is a single .xlsx spreadsheet, one tab per instrument group that has data in the cache
(EMHX levels share the same tab as a filterable 'Level' column - see xlsx_format.py - not
separate tabs per level)

Formatted via xlsx_format.py

Run with DIFF_WRITE_MODE options to write calculated difficulty to song.inis or restore backed-up values (all instruments at once).
    - modes and DIFF_WRITE_OVERRIDES are validated before anything else runs
    - overrides apply on top of DIFF_WRITE_MODE, including when it's None (only the overridden instruments write)
    - Restore always restores every instrument - overrides are ignored (and 'Restore' isn't a valid override)
    - song.inis are written last, after the spreadsheet is saved, and only where the backup holds the original
    - every copy of a song (the same chart in another folder, see build.py) is written with it
    - unchanged values aren't rewritten
    - .sng/rb3con/songs.dta pack songs are not rewritten, so diff writeback is skipped for these (reported as 'skipped (container)')

The cache's own header (stored by Build, or read from the cache filename) names the spreadsheet and
picks the backup CSV - --cache accepts a full path or a bare filename from the caches folder

EMHX / RemapDiff & CalcTier anchor to expert, since only 1 diff value per instrument in song.ini
D remains calculated per level - every instrument with an Expert anchor can be written, whatever XLSX_LEVELS shows
"""
import argparse
import datetime
import pathlib
import time

import pandas as pd
import tqdm

import config
from formulas import band_formula, drum_density, drum_formula, fret_density, fret_formula, vocal_density, vocal_formula
from functions import anchors, cache as cache_mod, ini_updater, instruments, keys, libraries, timestamp, xlsx_format


#----------------
# ROW BUILDERS
#----------------

# shared row-metadata block for fret/drum/vocal rows - each instrument's own row shape follows it
# (vocals have no Level column, the sheet's column order drops it)
def _row_meta(meta, instrument_key, level_key):
    return {
        'Song Title': meta.get('Name'),
        'Artist': meta.get('Artist'),
        'Charter': meta.get('Charter'),
        'Type': instruments.TYPE_LABELS[instrument_key],
        'Level': instruments.LEVEL_DISPLAY_NAMES[level_key],
        'Difficulty': (meta.get('Difficulty') or {}).get(instrument_key, '-1'),
        'Release': meta.get('Release'),
        'Official': meta.get('Official'),
    }


# metrics: pre-computed density metrics for this level (expert)
def _fret_row(code, meta, notes, instrument_key, level_key, anchor_remap, anchor_tier,
              metrics=None):
    if metrics is None:
        metrics = fret_density.calc_metrics(notes)
    if metrics is None:
        return None
    nvcov = fret_formula.calc_nvcov(metrics)

    return {
        'Code': code,
        **_row_meta(meta, instrument_key, level_key),
        **metrics,
        **nvcov,
        'DurationS': int(metrics['DurationS']),
        'RemapDiff': anchor_remap,
        'CalcTier': anchor_tier,
    }


# kick-rate diagnostics for a chart with no kick notes (K = 0)
NO_KICKS = {'pKPS': 0.0, 'aKPS': 0.0, 'medKPS': 0.0, 'stdKPS': 0.0}


# one kick reading's (1x/2x) diagnostic columns, suffixed
def _kick_reading_diag(reading, r, suffix):
    source = {**(reading or NO_KICKS), **r}
    return {f'{base}_{suffix}': source.get(base) for base in instruments.DRUM_KICK_DIAG_BASE}


# One EMHX level's drum row: D_1x/D_2x live as sibling columns on one row
# Returns None if there's no usable hand data at this level - a chart with no kicks
# (e.g. RB-style Easy drums) still gets a row, scored with K = 0
def _drum_row(code, meta, notes, instrument_key, level_key, anchor_remap, anchor_tier,
              roll_spans=None, metrics=None):
    if metrics is None:
        metrics = drum_density.calc_drum_metrics(notes, roll_spans=roll_spans)
    hand = metrics['hand']
    reading_1x = metrics['1x']
    if hand is None:
        return None

    reading_2x = metrics['2x']
    r1x = drum_formula.calc_drum_d(metrics, '1x')

    # Hand-side diagnostics (pHPS.../STAM)
    hand_source = {**hand, **r1x}
    row = {
        'Code': code,
        **_row_meta(meta, instrument_key, level_key),
        # NoteCount is split by reading (1x/2x)
        'NoteCount_1x': metrics['NoteCount_1x'],
        'DurationS': int(metrics['DurationS']),
        'D_1x': r1x['D'],
        # Tiers anchored to Expert's D_1x
        'RemapDiff': anchor_remap,
        'CalcTier': anchor_tier,
        **{col: hand_source[col] for col in instruments.DRUM_HAND_DIAG_COLS},
        **_kick_reading_diag(reading_1x, r1x, '1x'),
    }

    if reading_2x is not None:
        r2x = drum_formula.calc_drum_d(metrics, '2x')
        row['D_2x'] = r2x['D']
        row['NoteCount_2x'] = metrics['NoteCount_2x']
        row.update(_kick_reading_diag(reading_2x, r2x, '2x'))
    else:
        row['D_2x'] = None
        row['NoteCount_2x'] = None
        row.update({k: None for k in instruments.DRUM_KICK_DIAG_COLS_2X})

    return row


# One vocals row, no EMHX so Expert only
def _vocal_row(code, meta, vocal_entry, metrics=None, d=None):
    if metrics is None:
        metrics = vocal_density.calc_vocal_metrics(
            vocal_entry['notes'], vocal_entry['talkie'], vocal_entry['percussion']
        )
    if metrics is None:
        return None
    if d is None:
        d = vocal_formula.calc_vocal_d(metrics)

    return {
        'Code': code,
        **_row_meta(meta, 'vocals', 'expert'),
        **metrics,
        **d,
        'DurationS': int(metrics['DurationS']),
    }


# One harmonies row
# hardest part (the part the harmony D is), plus every part's own D (D_H1-D_H3)
# NoteCount is syllables across all parts, DurationS is the longest part
def _harmony_row(code, meta, harmony):
    hardest = harmony['parts'][harmony['hardest']]
    part_ds = {
        f'D_{label}': harmony['parts'][part_key]['d']['D'] if part_key in harmony['parts'] else None
        for part_key, label in instruments.HARMONY_PART_LABELS.items()
    }
    return {
        'Code': code,
        **_row_meta(meta, 'harmonies', 'expert'),
        **hardest['metrics'],
        **hardest['d'],
        'NoteCount': sum(part['metrics']['NoteCount'] for part in harmony['parts'].values()),
        'DurationS': int(max(part['metrics']['DurationS'] for part in harmony['parts'].values())),
        **part_ds,
    }


# One Band row per song. placements_by_instrument: {instrument_key: {'RemapDiff', 'CalcTier'}}, from difficulties_by_instrument
# no row for single insturment songs / non-core band combos
def _band_row(meta, charted_instruments, placements_by_instrument):
    band_result = band_formula.calc_band(placements_by_instrument)
    if band_result['RemapBandDiff'] is None:
        return None

    difficulty_meta = meta.get('Difficulty') or {}
    instrument_letters = '/'.join(
        instruments.CODE_SUFFIX[key]
        for key in band_formula.BAND_ROLE_ORDER
        if key in charted_instruments
    )

    return {
        'Song Title': meta.get('Name'),
        'Artist': meta.get('Artist'),
        'Release': meta.get('Release'),
        'Difficulty': difficulty_meta.get('band', '-1'),
        'Instruments': instrument_letters,
        **band_result,
    }



# Per-family setup for one (song, instrument): the Expert anchor + a row builder for each level
# Each returns (RemapDiff, CalcTier, build_row) - build_row(code, level_key, level_entry) -> row or None
# Expert's metrics are computed once here and reused for the Expert row
def _fret_family(song, instrument_key, levels):
    expert = levels.get('expert')
    metrics, remap, tier = anchors.fret(expert['notes'] if expert else None, instrument_key)

    def build_row(code, level_key, entry):
        return _fret_row(code, song['meta'], entry['notes'], instrument_key, level_key, remap, tier,
                         metrics=metrics if level_key == 'expert' else None)
    return remap, tier, build_row


def _drum_family(song, instrument_key, levels):
    spans = song.get('roll_spans', {}).get('drums', {})
    expert = levels.get('expert')
    metrics, remap, tier = anchors.drum(expert['notes'] if expert else None, spans.get('expert', []))

    def build_row(code, level_key, entry):
        return _drum_row(code, song['meta'], entry['notes'], instrument_key, level_key, remap, tier,
                         roll_spans=spans.get(level_key, []),
                         metrics=metrics if level_key == 'expert' else None)
    return remap, tier, build_row


# vocals are Expert only - D, RemapDiff and CalcTier all come from the one entry
def _vocal_family(song, instrument_key, levels):
    expert = levels.get('expert')
    metrics = d = None
    if expert is not None:
        metrics = vocal_density.calc_vocal_metrics(expert['notes'], expert['talkie'], expert['percussion'])
        if metrics is not None:
            d = vocal_formula.calc_vocal_d(metrics)
    remap, tier = (d['RemapDiff'], d['CalcTier']) if d is not None else (None, None)

    def build_row(code, level_key, entry):
        is_expert = level_key == 'expert'
        return _vocal_row(code, song['meta'], entry,
                          metrics=metrics if is_expert else None, d=d if is_expert else None)
    return remap, tier, build_row


# Harmonies are Expert only so D, RemapDiff, and CalcTier are the hardest part's, using the vocal bins
def _harmony_family(song, instrument_key, levels):
    expert = levels.get('expert')
    harmony = vocal_formula.calc_harmony_d(expert) if expert is not None else None
    remap, tier = (harmony['RemapDiff'], harmony['CalcTier']) if harmony is not None else (None, None)

    def build_row(code, level_key, entry):
        if level_key != 'expert' or harmony is None:
            return None
        return _harmony_row(code, song['meta'], harmony)
    return remap, tier, build_row


# anything not listed is 5 fret
FAMILIES = {
    'drums': _drum_family,
    'vocals': _vocal_family,
    'harmonies': _harmony_family,
}



# Save clock, since that's slower than most of the analysis...
def _save_workbook(writer):
    start = time.time()
    print("Saving spreadsheet...", end='', flush=True)
    writer.close()
    end = time.time()
    print(f" done {end - start:.1f}s")

# Parses EMHX options from config
def _resolve_levels(spec):
    spec = (spec or 'ALL').strip().upper()
    if spec == 'ALL':
        return set(instruments.LEVEL_KEYS)
    selected = {instruments.SUFFIX_TO_LEVEL[ch] for ch in spec if ch in instruments.SUFFIX_TO_LEVEL}
    bad = [ch for ch in spec if ch not in instruments.SUFFIX_TO_LEVEL]
    if bad:
        raise ValueError(f"Unrecognized level letter(s) {bad} in XLSX_LEVELS '{spec}' (expected E/M/H/X or ALL)")
    if not selected:
        raise ValueError(f"XLSX_LEVELS '{spec}' resolved to no levels")
    return selected


# ---------------------------
# song.ini write-back modes and targets
# ---------------------------
WRITE_MODES = ("CalcTier", "RemapDiff")
WRITE_TARGETS = [*instruments.INSTRUMENT_KEYS, 'band']


# 'calctier' / 'CALCTIER' / 'None' etc -> canonical mode (or None), anything else is an error
def _normalize_mode(value, where):
    if value is None:
        return None
    if isinstance(value, str):
        wanted = value.strip().lower()
        if wanted == 'none':
            return None
        for mode in ini_updater.VALID_MODES:
            if wanted == mode.lower():
                return mode
    raise ValueError(f"Unknown diff mode {value!r} in {where} - expected None, "
                     f"{', '.join(repr(m) for m in ini_updater.VALID_MODES)}")


# DIFF_WRITE_MODE + DIFF_WRITE_OVERRIDES -> (global mode, {instrument_key: write mode})
# Raises before any work starts:
#   unknown mode / instrument key, or 'Restore' as a per-instrument override
# Restore ignores overrides (every instrument is restored)
def _resolve_diff_plan(diff_mode, diff_overrides, quiet=False):
    mode = _normalize_mode(diff_mode, "DIFF_WRITE_MODE / --diff-mode")

    overrides = {}
    for key, value in (diff_overrides or {}).items():
        instrument_key = str(key).strip().lower()
        if instrument_key not in WRITE_TARGETS:
            raise ValueError(f"Unknown instrument {key!r} in DIFF_WRITE_OVERRIDES - "
                             f"expected one of {', '.join(WRITE_TARGETS)}")
        override = _normalize_mode(value, f"DIFF_WRITE_OVERRIDES[{key!r}]")
        if override == "Restore":
            raise ValueError(f"DIFF_WRITE_OVERRIDES[{key!r}] = 'Restore' isn't supported - Restore always covers "
                             f"every instrument, use DIFF_WRITE_MODE = 'Restore' or --diff-mode Restore")
        overrides[instrument_key] = override

    if mode == "Restore":
        if overrides and not quiet:
            print("Note: DIFF_WRITE_OVERRIDES are ignored during Restore - every instrument is restored")
        return mode, {}

    plan = {key: overrides.get(key, mode) for key in WRITE_TARGETS}
    return mode, {key: m for key, m in plan.items() if m is not None}


# error if the path exists and isn't writable (open in Excel)
def _check_writable(path):
    path = pathlib.Path(path)
    if not path.exists():
        return
    try:
        with open(path, 'ab'):
            pass
    except PermissionError:
        raise PermissionError(f"Can't write {path} - close the spreadsheet and rerun") from None


# column order for a given sheet, with EXTRA_METRICS-gated hidden columns dropped
def _column_order_for(sheet_name):
    profile = instruments.SHEET_PROFILES[sheet_name]
    if config.EXTRA_METRICS:
        return profile.column_order
    return [c for c in profile.column_order if c not in profile.hidden_cols]


# where a cache's songs came from, as shown ('Clone Hero + YARG', or the path as written)
def _songs_from(cache):
    source = cache.get('library_source')
    if source is None:
        paths = cache.get('search_paths') or [cache.get('search_path', '?')]
        source = paths[0] if len(paths) == 1 else f"{len(paths)} folders"
    return source


# '12022026-1830' -> '12/02 18:30'
def _built_label(cache):
    stamp = cache.get('generated_at') or ''
    try:
        return datetime.datetime.strptime(stamp, timestamp.TS_FORMAT).strftime("%m/%d %H:%M")
    except ValueError:
        return stamp or '?'

#---------------------------
# ANALYZE LOOP
#---------------------------

# run the analysis - loading from selected/default cache
def analyze(cache=None, cache_path=None, header=None, out_dir=None, diff_mode=None,
            diff_overrides=None, xlsx_levels=None):
    explicit_header = header
    header = timestamp.validate_header(header or config.HEADER)
    diff_mode = diff_mode if diff_mode is not None else config.DIFF_WRITE_MODE
    diff_overrides = diff_overrides if diff_overrides is not None else config.DIFF_WRITE_OVERRIDES
    xlsx_levels = xlsx_levels if xlsx_levels is not None else config.XLSX_LEVELS
    selected_levels = _resolve_levels(xlsx_levels)

    # every mode/override is checked before any work starts
    global_mode, write_plan = _resolve_diff_plan(diff_mode, diff_overrides)

    if global_mode == "Restore":
        # Restore follows the same header rule as every other path
        if cache is not None or cache_path is not None:
            if cache_path is not None:
                cache_path = timestamp.resolve_cache_path(cache_path)
                cache = cache_mod.load(cache_path)
            header = cache_mod.resolve_header(cache or {}, cache_path, explicit_header, fallback=header)
        print(f"\nHeader: {header}")
        print(f"Restore mode - restoring {header} song.ini difficulties from backup (no spreadsheet this run)")
        result = ini_updater.sync_difficulty("Restore", header)
        print(libraries.rescan_line((cache or {}).get('library_games')))
        return result

    if cache is None:
        if cache_path is not None:
            cache_path = timestamp.resolve_cache_path(cache_path)
        else:
            try:
                cache_path = timestamp.latest_output('cache', header, out_dir, ext='pkl')
            except FileNotFoundError:
                raise libraries.missing_cache(header) from None
        cache = cache_mod.load(cache_path)

    # the cache's own header names the spreadsheet and picks the backup CSV
    header = cache_mod.resolve_header(cache, cache_path, explicit_header, fallback=header)
    _cache_header, ts = timestamp.split_cache_name(cache_path) if cache_path else (None, None)
    xlsx_out = timestamp.output_path('metrics', header, ts=ts, out_dir=out_dir, ext='xlsx')
    _check_writable(xlsx_out)

    print(f"\nHeader: {header}")
    cache_name = pathlib.Path(cache_path).name if cache_path else "(cache passed in)"
    print(f"Cache: {cache_name} (built {_built_label(cache)}), songs from: {_songs_from(cache)}")

    # writes only go where the backup already holds the original
    backup_rows = None
    if write_plan:
        if not ini_updater.backup_csv_path(header).exists():
            raise FileNotFoundError(
                f"No backup found for header '{header}' at {ini_updater.backup_csv_path(header)} - "
                f"run build.py before writing difficulties"
            )
        backup_rows = ini_updater.load_backup_rows(header)

    rows_by_instrument = {key: [] for key in WRITE_TARGETS}
    difficulties_by_instrument = {key: {} for key in WRITE_TARGETS}
    row_counts = {
        key: {level: 0 for level in instruments.LEVEL_KEYS}
        for key in instruments.INSTRUMENT_KEYS
    }
    total = 0

    # one item per (song, instrument) - EMHX levels are handled inside the loop
    all_song_instruments = [
        (song_path, instrument_key, levels)
        for song_path, song in cache['songs'].items()
        for instrument_key, levels in song.get('instruments', {}).items()
    ]

    # key columns (hashes, RB3 song id, copies, games): once per song, merged into each of its rows
    song_keys = keys.keys_by_song(cache)

    print(f"\nAnalyzing {header} cache")
    for song_path, instrument_key, levels in tqdm.tqdm(
        all_song_instruments, desc="Computing metrics", unit="songs"
    ):
        song = cache['songs'][song_path]
        codes_for_instrument = song.get('codes', {}).get(instrument_key, {})

        family = FAMILIES.get(instrument_key, _fret_family)
        anchor_remap, anchor_tier, build_row = family(song, instrument_key, levels)
        if anchor_remap is not None:
            difficulties_by_instrument[instrument_key][song_path] = {
                'RemapDiff': anchor_remap,
                'CalcTier': anchor_tier,
            }

        for level_key, inst_entry in levels.items():
            if level_key not in selected_levels:
                continue
            total += 1
            row = build_row(codes_for_instrument.get(level_key), level_key, inst_entry)
            if row is None:
                continue
            row.update(song_keys[song_path])
            rows_by_instrument[instrument_key].append(row)
            row_counts[instrument_key][level_key] += 1

    # Band: one row per song, built from the instruments' Expert-anchored RemapDiff/CalcTier
    for song_path, song in cache['songs'].items():
        charted_instruments = song.get('instruments', {})
        placements = {
            instrument_key: diffs[song_path]
            for instrument_key, diffs in difficulties_by_instrument.items()
            if instrument_key != 'band' and song_path in diffs
        }
        row = _band_row(song['meta'], charted_instruments, placements)
        if row is None:
            continue
        rows_by_instrument['band'].append(row)

        # band only exists (and is only written) where it has a real RemapBandDiff/CalcBandTier
        difficulties_by_instrument['band'][song_path] = {
            'RemapDiff': row['RemapBandDiff'],
            'CalcTier': row['CalcBandTier'],
        }

    # rows are grouped per sheet up front so the write bar knows its total before it starts
    sheet_rows = {
        sheet_name: [row for instrument_key in group_keys for row in rows_by_instrument[instrument_key]]
        for sheet_name, group_keys in instruments.SHEET_GROUPS.items()
    }
    sheet_rows = {sheet_name: rows for sheet_name, rows in sheet_rows.items() if rows}
    total_rows = sum(len(rows) for rows in sheet_rows.values())

    frames = {}
    if not sheet_rows:
        print(f"\nNo spreadsheet written - this cache has no rows for XLSX_LEVELS '{xlsx_levels}' "
              f"(check XLSX_LEVELS in config.py or --xlsx-levels)")
    else:
        _write_workbook(xlsx_out, sheet_rows, total_rows, frames)

    # analyze complete terminal output
    print(f"\n{header} analysis complete")
    print(f"{total} Rows written:")
    active_levels = [level for level in instruments.LEVEL_KEYS if level in selected_levels]
    print(instruments.level_matrix(row_counts, active_levels, skip_empty=True))

    if frames:
        print(f"\nSpreadsheet written: {pathlib.Path(xlsx_out).resolve()}")

    # song.ini write-back happens last, once the spreadsheet is safely saved
    # each instrument uses its resolved mode (override first, then DIFF_WRITE_MODE)
    # every copy of a song gets the song's value, where its own backup row holds the original
    if write_plan:
        modes = sorted(set(write_plan.values()))
        label = modes[0] if len(modes) == 1 else "difficulties"
        copies = {song_path: [copy['path'] for copy in song['copies']]
                  for song_path, song in cache['songs'].items() if song.get('copies')}
        print(f"\nWriting {label} to song.ini files - {header} (songs from: {_songs_from(cache)})")
        for instrument_key, instrument_mode in write_plan.items():
            diffs = difficulties_by_instrument[instrument_key]
            if not diffs:
                continue
            ini_updater.sync_difficulty(
                instrument_mode, header, instrument=instrument_key,
                difficulties=diffs, backup_rows=backup_rows, copies=copies,
            )
        print(libraries.rescan_line(cache.get('library_games')))
    print()

    return frames


# one tab per sheet group, styled - frames collects each written DataFrame by sheet name
def _write_workbook(xlsx_out, sheet_rows, total_rows, frames):
    writer = pd.ExcelWriter(xlsx_out, engine='openpyxl')
    try:
        # counted in rows
        with tqdm.tqdm(total=total_rows, desc="Writing spreadsheet", unit="rows") as write_bar:
            for sheet_name, rows in sheet_rows.items():
                write_bar.set_postfix_str(sheet_name)

                profile = instruments.SHEET_PROFILES[sheet_name]

                df = pd.DataFrame(rows)

                # Difficulty comes from song.ini as a string, convert to numeric and fill missing with -1
                df['Difficulty'] = pd.to_numeric(df['Difficulty'], errors='coerce').fillna(-1).astype(int)

                # EXTRA_METRICS = False drops the hidden diagnostic columns
                column_order = _column_order_for(sheet_name)
                df = df.reindex(columns=column_order)

                # RB3 song ids as whole numbers, not floats (blanks stay blank) - Band has no key columns
                if 'rb_song_id' in df:
                    df['rb_song_id'] = pd.to_numeric(df['rb_song_id'], errors='coerce').astype('Int64')

                # rounding reads the same per-sheet float-column (X.XX formatting)
                float_cols = [c for c in df.columns if c in profile.float_cols or c == profile.sort_col]
                df[float_cols] = df[float_cols].apply(pd.to_numeric, errors='coerce').round(2)
                df = df.sort_values(profile.sort_col, ascending=False)

                sheet = sheet_name[:31]  # Excel sheet-name limit
                df.to_excel(writer, sheet_name=sheet, index=False)
                xlsx_format.style_sheet(writer.sheets[sheet], df, sheet_name=sheet_name)
                write_bar.update(len(df))
                frames[sheet_name] = df
    except BaseException:
        writer.close()
        raise

    # workbook save clock call
    _save_workbook(writer)


def main():
    parser = argparse.ArgumentParser(description="Compute metrics from a note stream cache.")
    parser.add_argument('--header', nargs='+', default=None, metavar='NAME',
                        help="the library (or libraries) to analyze, from each one's latest cache "
                             "(default: config.HEADER)")
    parser.add_argument('--cache', default=None, help="explicit cache path (overrides header lookup, one library)")
    parser.add_argument('--diff-mode', default=None,
                         help="CalcTier | RemapDiff | Restore | None. "
                              "Write CalcTier/RemapDiff into each instrument's own diff_* tag "
                              "(anchored to the Expert-level D - see module docstring), or "
                              "Restore every instrument's originals from backup (skips metrics/"
                              "spreadsheet generation entirely), or None to write nothing this run "
                              "(DIFF_WRITE_OVERRIDES included). Default: config.DIFF_WRITE_MODE. "
                              "Per-instrument exceptions are config-only, see DIFF_WRITE_OVERRIDES. "
                              "Writes run on one library at a time.")
    parser.add_argument('--xlsx-levels', default=None,
                         help="Which EMHX levels to emit, e.g. X, EX, EMHX, or ALL. "
                              "Default: config.XLSX_LEVELS.")
    args = parser.parse_args()

    # --diff-mode None is a hard off switch for this run - overrides don't write either
    diff_off = args.diff_mode is not None and args.diff_mode.strip().lower() == 'none'
    diff_overrides = {} if diff_off else None

    try:
        libraries.check_config()
        headers = libraries.headers_from(args.header)
        if len(headers) > 1:
            if args.cache:
                raise libraries.LibraryError("--cache picks one cache - use it with one --header or none")
            mode = args.diff_mode if args.diff_mode is not None else config.DIFF_WRITE_MODE
            overrides = diff_overrides if diff_overrides is not None else config.DIFF_WRITE_OVERRIDES
            global_mode, write_plan = _resolve_diff_plan(mode, overrides, quiet=True)
            if global_mode or write_plan:
                raise libraries.LibraryError("song.ini writes run on one library at a time - pick one --header")

        def run(header):
            analyze(cache_path=args.cache, header=header if args.header else None, diff_mode=args.diff_mode,
                    diff_overrides=diff_overrides, xlsx_levels=args.xlsx_levels)

        skipped = libraries.run_each(headers, run)
    except (FileNotFoundError, PermissionError, ValueError) as exc:
        raise SystemExit(f"\n{exc}\n")
    if skipped:
        raise SystemExit(1)


if __name__ == '__main__':
    main()