"""
BUILD - longest part of the process - builds a library cache for analysis/visualization

Parses every song in a library's song folders (config.py: LIBRARY_PATH / MORE_LIBRARIES, or --path),
joins them by file path, and writes one consolidated timestamped cache
Every recognized instrument is extracted from each song's chart/mid file at every level (EMHX)

A library's songs come from a folder, a list of folders, or the folders the games list:
    "games" = CH + YARG, "ch" = Clone Hero only, "yarg" = YARG only (nightly + release)

Additionally backs up every song's original diff_* values w/ instrument columns to {header}_BackupData.csv
Existing backup rows are never overwritten - only their blank cells get filled from the current song.ini
(Analyze never writes to a blank cell, so a blank cell still holds the original)

The library is walked once:
 - song.ini / notes.chart / notes.mid combinations built out by the parsers
 - .sng / rb3con containers are unpacked in memory and reshaped to go into the cache
 - loose songs.dta packs (unpacked GH2 ARKs, Onyx DIY folders) are read song by song from the .dta + each song's .mid

The walk follows symlinked/junctioned folders, each real folder visited once (see library_walk),
and matches song.ini / notes.* names case-insensitively on every platform

DUPLICATES: the same chart in more than one place is parsed and cached once - see functions/duplicates.py

folders with a chart/mid but no song.ini plus unsupported .yargsong files are counted in the report

Run this once or whenever your song library changes significantly

    python build.py
    python build.py --header Pack2026
    python build.py --header Library Pack2026
    python build.py --path "M:/Rhythm Game Songs" --header FullTest
    python build.py --path games --header Games

midi preferred if both chart & mid exist per game convetions, chart is a fallback for unparseable midi
"""

import argparse
import concurrent.futures
import csv
import functools
import hashlib
import os
import pathlib

import tqdm

import config
from functions import cache as cache_mod, duplicates, ini_updater, instruments, libraries, library_walk, timestamp
from parsers import chart_parser, dta_parser, ini_parser, mid_parser, pool, rb3con_parser, sng_parser

# The ini columns that survive to the metrics spreadsheet, aside from per-instrument Difficulty
META_KEYS = ('Name', 'Artist', 'Charter', 'Release', 'Official')

# names matched case-insensitively on every platform (Linux included)
_INI_NAME = "song.ini"
_CHART_NAME = "notes.chart"
_MID_NAME = "notes.mid"

# .sng (Clone Hero container)
SNG_EXTS = ('.sng',)

# .yargsong deliberately excluded due to licensing encryption
UNSUPPORTED_EXTS = ('.yargsong',)

CON_EXTS = ('',)

HASH_WORKERS = 8

# folder -> its resolved path
@functools.lru_cache(maxsize=None)
def _resolved_dir(folder):
    return str(pathlib.Path(folder).resolve())

# notes file -> its song folder, resolved
def _folder(notes_file):
    return _resolved_dir(str(pathlib.Path(notes_file).parent))

# One walk of the library: file lists for the parsers + counts for the terminal report
# 'found_at' maps each song folder / container file, resolved, to the path the walk found it at
def scan_library(roots):
    ini_files, chart_files, mid_files, sng_files, rb3con_files, dta_files = [], [], [], [], [], []
    unsupported = {ext: 0 for ext in UNSUPPORTED_EXTS}
    ini_dirs, note_dirs = set(), set()
    found_at = {}

    def found(path):
        found_at.setdefault(str(pathlib.Path(path).resolve()), str(path))

    # bar counts folders, so a big library shows it's moving
    walk = tqdm.tqdm(library_walk.walk_library(roots), desc="Scanning library", unit=" folders")
    for dirpath, _dirnames, filenames in walk:
        for name in filenames:
            key = name.lower()
            if key == _INI_NAME:
                ini_files.append(pathlib.Path(dirpath, name))
                ini_dirs.add(dirpath)
            elif key == _CHART_NAME:
                chart_files.append(pathlib.Path(dirpath, name))
                note_dirs.add(dirpath)
            elif key == _MID_NAME:
                mid_files.append(pathlib.Path(dirpath, name))
                note_dirs.add(dirpath)
            elif dta_parser.is_dta_pack_filename(name):
                # one songs.dta per pack, its .mid files are found from the dta entries
                dta_files.append(pathlib.Path(dirpath, name))
                found(dta_files[-1])
            elif rb3con_parser.is_rb3con_filename(name):
                # name fast path - no file read needed
                rb3con_files.append(pathlib.Path(dirpath, name))
                found(rb3con_files[-1])
            else:
                ext = os.path.splitext(name)[1].lower()
                if ext in SNG_EXTS:
                    sng_files.append(pathlib.Path(dirpath, name))
                    found(sng_files[-1])
                elif ext in unsupported:
                    unsupported[ext] += 1
                elif ext in CON_EXTS and rb3con_parser.sniff_rb3con(os.path.join(dirpath, name)):
                    # rb3con, matched by STFS magic
                    rb3con_files.append(pathlib.Path(dirpath, name))
                    found(rb3con_files[-1])

    song_dirs = ini_dirs | note_dirs
    for dirpath in tqdm.tqdm(song_dirs, total=len(song_dirs), desc="Resolving song folders", unit=" folders",
                             leave=False):
        # resolved once here and cached
        found_at.setdefault(_resolved_dir(str(pathlib.Path(dirpath))), str(dirpath))

    return {
        'ini': ini_files,
        'chart': chart_files,
        'mid': mid_files,
        'sng': sng_files,
        'rb3con': rb3con_files,
        'dta': dta_files,
        'no_ini_folders': len(note_dirs - ini_dirs),
        'unsupported': unsupported,
        'found_at': found_at,
    }

# song_path -> the path walk found
def found_at_for(scan, song_path):
    return scan['found_at'].get(str(song_path).split('::', 1)[0], str(song_path))

# one notes file -> ((MD5, SHA-1), None), or (None, the error reading it)
def _hash_notes(notes_file):
    try:
        data = pathlib.Path(notes_file).read_bytes()
    except OSError as exc:
        return None, exc
    return (hashlib.md5(data).hexdigest(), hashlib.sha1(data).hexdigest()), None

# MD5 + 'sha1:'-prefixed SHA-1 of every notes file
def notes_checksums(scan, errors=None):
    files = [(kind, notes_file) for kind in ('mid', 'chart') for notes_file in scan[kind]]
    checksums = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=HASH_WORKERS) as threads:
        results = threads.map(_hash_notes, [notes_file for _kind, notes_file in files])
        for (kind, notes_file), (sums, exc) in zip(files, tqdm.tqdm(results, total=len(files),
                                                                    desc="Hashing notes", unit="file")):
            if exc is not None:
                if errors is not None:
                    errors.append((str(notes_file), 'ChecksumError', str(exc) or repr(exc)))
                continue
            folder = _folder(notes_file)
            checksums.setdefault(folder, {})[f'notes.{kind}'] = sums[0]
            checksums[folder][f'sha1:notes.{kind}'] = sums[1]
    return checksums


# parse mid & chart files into per-instrument note streams keyed to song folder path
# each stream contains every recognized instrument (at least 1 must be present)
# each split into whichever EMHX levels that instrument has charted
#
# A folder with both notes.mid and notes.chart uses the midi
# chart fallback when midi fails to parse
def build_note_index(scan, errors):
    mid_streams = mid_parser.mid_loop(scan['mid'], errors, max_workers=config.PARSE_MAX_WORKERS)

    # keyed the same way the parsers key song_path
    mid_dirs = {_folder(f) for f in scan['mid']}
    charts_to_parse = []
    for chart_file in scan['chart']:
        folder = _folder(chart_file)
        if folder in mid_streams:
            errors.append((str(chart_file), 'MultipleChart',
                           "folder also has notes.mid - notes.mid used, notes.chart ignored"))
            continue
        charts_to_parse.append(chart_file)

    chart_streams = chart_parser.chart_loop(charts_to_parse, errors, max_workers=config.PARSE_MAX_WORKERS)

    # chart fallback
    for song_path in chart_streams:
        if song_path in mid_dirs:
            errors.append((song_path, 'ChartFallback',
                           "notes.mid failed to parse - using notes.chart instead"))

    note_index = {}
    note_index.update(chart_streams)
    note_index.update(mid_streams)  # never overlaps, charts next to a parsed midi are skipped above
    return note_index

# the cached metadata: META_KEYS + Difficulty, and a RB SongId when it has one
def _meta(row):
    meta = {k: row[k] for k in META_KEYS} | {'Difficulty': row['Difficulty']}
    if row.get('SongId') is not None:
        meta['SongId'] = row['SongId']
    return meta


# -----------
# duplicates
# -----------

# one copy record for the kept song's 'copies'
def _copy_record(scan, path, checksums):
    return {'path': path, 'found_at': found_at_for(scan, path), 'kind': duplicates.kind_of(path),
            'checksums': dict(checksums or {})}


# pass 1 - loose song folders
def skip_duplicate_folders(scan, ini_rows, errors):
    checksums = notes_checksums(scan, errors)
    files_by_folder = {}
    for notes_file in scan['mid'] + scan['chart']:
        files_by_folder.setdefault(_folder(notes_file), []).append(notes_file)

    candidates = []
    for folder, files in files_by_folder.items():
        if folder not in ini_rows:
            continue  # no song.ini: not a song
        notes = duplicates.game_notes_file(files)
        sha1 = checksums.get(folder, {}).get(duplicates.sha1_key(pathlib.PurePath(str(notes)).name)) if notes else ""
        candidates.append(duplicates.Candidate(folder, sha1 or "", "folder"))

    groups = duplicates.group(candidates)
    dropped = duplicates.skipped(groups)
    copies = {kept: [_copy_record(scan, other, checksums.get(other)) for other in others]
              for kept, others in groups.items()}

    def keep(notes_file):
        return _folder(notes_file) not in dropped

    scan['mid'] = [f for f in scan['mid'] if keep(f)]
    scan['chart'] = [f for f in scan['chart'] if keep(f)]
    return {folder: sums for folder, sums in checksums.items() if folder not in dropped}, copies


# the SHA-1 of the notes file a parsed song was read from
def song_key(song):
    checksums = song.get('checksums') or {}
    name = 'notes.chart' if song.get('source_format') == 'chart' else 'notes.mid'
    return checksums.get(duplicates.sha1_key(name), "")


# pass 2 - every parsed song
def skip_duplicate_songs(scan, songs, copies):
    candidates = [duplicates.Candidate(path, song_key(song), duplicates.kind_of(path)) for path, song in songs.items()]
    groups = duplicates.group(candidates)
    for kept, others in groups.items():
        for other in others:
            song = songs.pop(other)
            copies.setdefault(kept, []).append(_copy_record(scan, other, song.get('checksums')))
            copies[kept].extend(copies.pop(other, []))
    return len(duplicates.skipped(groups))


# ------
# build
# ------

# every parser loop in the build shares one process pool
def build_cache(roots, header=None, source=None, out_dir=None, notes=()):
    with pool.shared(config.PARSE_MAX_WORKERS) as executor:
        # start the worker processes now
        for _ in range(os.cpu_count() or 1):
            executor.submit(int)
        return _build_cache(roots, header, source, out_dir, notes)


def _build_cache(roots, header=None, source=None, out_dir=None, notes=()):
    _resolved_dir.cache_clear()
    roots = library_walk.library_roots(roots)
    header = timestamp.validate_header(header or config.HEADER)
    source = source if source is not None else [str(r) for r in roots]

    errors = []

    print(f"\nHeader: {header}")
    print(f"Songs from: {libraries.source_label(source)}")
    for note in notes:
        print(f"  {note}")
    print(f"\nBuilding {header} cache")

    # a backup CSV with an unrecognised header is refused now, not after the parse
    backup_csv = ini_updater.backup_csv_path(header)
    ini_updater.migrate_backup_header(backup_csv)
    new_backup = not backup_csv.exists()

    scan = scan_library(roots)

    # parse song.ini files into metadata rows keyed to song folder path
    # every song.ini is read
    ini_rows = ini_parser.ini_loop(scan['ini'], errors)
    folder_ini_count = len(ini_rows)

    # duplicates, pass 1: folders holding the same notes file as another are dropped before parsing
    folder_checksums, copies = skip_duplicate_folders(scan, ini_rows, errors)
    dropped_folders = sum(len(c) for c in copies.values())

    # parse .sng / rb3con / songs.dta containers into metadata rows + note streams keyed to song folder path
    sng_ini_rows, sng_note_streams = sng_parser.sng_loop(
        scan['sng'], errors, max_workers=config.PARSE_MAX_WORKERS)
    ini_rows.update(sng_ini_rows)

    rb3con_ini_rows, rb3con_note_streams = rb3con_parser.rb3con_loop(
        scan['rb3con'], errors, max_workers=config.PARSE_MAX_WORKERS)
    ini_rows.update(rb3con_ini_rows)

    dta_ini_rows, dta_note_streams = dta_parser.dta_loop(
        scan['dta'], errors, max_workers=config.PARSE_MAX_WORKERS)
    ini_rows.update(dta_ini_rows)

    if not ini_rows:
        raise libraries.LibrarySkip(f"No parseable song files found in {libraries.source_label(source)}",
                                    "no parseable song files found")

    note_index = build_note_index(scan, errors)
    note_index.update(sng_note_streams)
    note_index.update(rb3con_note_streams)
    note_index.update(dta_note_streams)

    songs = {}
    for song_path, ini_row in ini_rows.items():
        stream = note_index.get(song_path)
        if stream is None:
            continue  # ini exists but no parseable chart or mid (or a duplicate folder, dropped above)

        songs[song_path] = {
            'song_path': song_path,
            'meta': _meta(ini_row),
            'source_format': stream['source_format'],
            'instruments': stream['instruments'],
            # drum roll lanes
            'roll_spans': stream.get('roll_spans', {}),
            'checksums': stream.get('checksums') or folder_checksums.get(song_path, {}),
            'found_at': found_at_for(scan, song_path),
        }

    # duplicates, pass 2: every parsed song, containers included
    dropped_songs = skip_duplicate_songs(scan, songs, copies)
    for song_path, song in songs.items():
        song['copies'] = copies.get(song_path, [])

    # every parser only returns levels with notes, and raises on a file with no usable instrument
    instrument_counts = {
        key: {level: 0 for level in instruments.LEVEL_KEYS}
        for key in instruments.INSTRUMENT_KEYS
    }
    for song in songs.values():
        for instrument_key, levels in song['instruments'].items():
            for level_key in levels:
                instrument_counts[instrument_key][level_key] += 1

    # every song.ini this backup covers: the kept songs and their copies that have one
    backed_paths = list(songs) + [copy['path'] for song in songs.values() for copy in song['copies']
                                  if copy['kind'] == 'folder' and copy['path'] in ini_rows]

    # first backup under this header - warn if another header already backs these songs up,
    # since any values Analyze wrote under that header would be captured here as originals
    if new_backup:
        for other_header, count in ini_updater.other_header_overlap(header, backed_paths).items():
            print(f"\nWarning: {count} of these songs are already backed up under header '{other_header}'. "
                  f"If Analyze has written difficulties to them, this new '{header}' backup holds the "
                  f"written values, not the originals - Restore from '{other_header}' first.")

    backed_up, backup_filled = ini_updater.backup_data(_backup_pairs(songs, ini_rows), header)

    # codes assigned per (song, instrument, level) present
    triples = [
        (song_path, instrument_key, level_key)
        for song_path, song in songs.items()
        for instrument_key, levels in song['instruments'].items()
        for level_key in levels
    ]
    triple_codes = cache_mod.assign_codes(triples)
    for (song_path, instrument_key, level_key), code in triple_codes.items():
        codes_for_song = songs[song_path].setdefault('codes', {})
        codes_for_song.setdefault(instrument_key, {})[level_key] = code

    built = {
        'header': header,
        'generated_at': timestamp.timestamp(),
        'search_paths': [str(r) for r in roots],
        'library_source': libraries.source_label(source),
        'library_games': libraries.source_games(source),
        'codes': {code: song_path for (song_path, _instrument_key, _level_key), code in triple_codes.items()},
        'songs': songs,
    }

    cache_path = timestamp.output_path('cache', header, out_dir=out_dir, ext='pkl')
    cache_mod.save(built, cache_path)

    # terminal report
    print(f"\n{header} cache complete:")
    print(f"    Song.ini count        {folder_ini_count}")
    if scan['sng']:
        print(f"    .sng count            {len(scan['sng'])}")
    if scan['rb3con']:
        print(f"    rb3con count          {len(scan['rb3con'])} ({len(rb3con_ini_rows)} songs)")
    if scan['dta']:
        print(f"    songs.dta count       {len(scan['dta'])} ({len(dta_ini_rows)} songs)")
    if scan['no_ini_folders']:
        print(f"    Chart/mid, no ini     {scan['no_ini_folders']}")
    for ext, count in scan['unsupported'].items():
        if count:
            print(f"    {ext + ' (unsupported)':<22}{count}")
    print(f"    Duplicates skipped    {dropped_folders + dropped_songs}")
    print(f"    Errors                {len(errors)}")
    print(f"    Diffs backed up       {backed_up}")
    if backup_filled:
        print(f"    Backup cells filled   {backup_filled}")
    print(f"    Cached songs          {len(songs)}")

    print(f"\nSongs per instrument/level:")
    print(instruments.level_matrix(instrument_counts))

    if errors:
        errors_path = timestamp.output_path('errors', header, out_dir=out_dir, ext='csv')
        with open(errors_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(['path', 'error', 'message'])
            writer.writerows(errors)
        print(f"\nError detail: {errors_path.resolve()}")

    print(f"\nCache written:  {cache_path.resolve()}")
    print()

    return built


# (song_path, {instrument: song.ini value}) for every song and every copy with a song.ini
# a copy backs up its own song.ini values for the kept song's instruments ('band' for restores)
def _backup_pairs(songs, ini_rows):
    for song_path, song in songs.items():
        wanted = set(song['instruments']) | {'band'}
        yield song_path, {k: v for k, v in ini_rows[song_path]["Difficulty"].items() if k in wanted}
        for copy in song['copies']:
            row = ini_rows.get(copy['path']) if copy['kind'] == 'folder' else None
            if row is not None:
                yield copy['path'], {k: v for k, v in row["Difficulty"].items() if k in wanted}


# one library: its source -> song folders -> cache
def build_library(header, cli_paths=None, out_dir=None):
    source = libraries.source_for(header, cli_paths)
    setting = "--path" if cli_paths else libraries.setting_name(header)
    try:
        roots, notes = libraries.resolve(source, setting)
    except libraries.LibrarySkip as exc:
        print(f"\nHeader: {header}")
        print(f"Songs from: {libraries.source_label(source)}")
        for note in exc.notes:
            print(f"  {note}")
        raise
    return build_cache(roots, header, source, out_dir=out_dir, notes=notes)


def main():
    parser = argparse.ArgumentParser(description="Build a notestream cache from a song library.")
    parser.add_argument('--header', nargs='+', default=None, metavar='NAME',
                        help="the library (or libraries) to build: HEADER or names in MORE_LIBRARIES "
                             "(default: config.HEADER)")
    parser.add_argument('--path', nargs='+', default=None, metavar='PATH',
                        help="build a one-off library from these folders (or games / ch / yarg) - needs one --header")
    args = parser.parse_args()

    try:
        libraries.check_config()
        if args.path and not args.header:
            raise libraries.LibraryError("--path needs --header to name the library")
        if args.path and len(args.header) > 1:
            raise libraries.LibraryError("--path builds one library - give one --header")
        headers = libraries.headers_from(args.header)
        with pool.shared(config.PARSE_MAX_WORKERS):     # one pool for every library built
            skipped = libraries.run_each(headers, lambda header: build_library(header, args.path))
    except ValueError as exc:
        raise SystemExit(f"\n{exc}\n")
    if skipped:
        raise SystemExit(1)


if __name__ == '__main__':
    main()