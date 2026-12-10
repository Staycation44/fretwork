"""
POOL - shared plumbing for every parser's *_loop

LOOP POOL LOOP POOL

Each parser keeps its own small module-level worker returning (result, error):
    error_row()       one (label, error type, message) row for the build errors CSV
    run_parallel()    process pool + progress bar, yields each worker's (result, error)
    collect_streams() note-stream results (mid/chart) -> {song_path: stream}
    collect_songs()   container results (sng/rb3con/dta) -> ({song_path: meta_row}, {song_path: stream})

ONE POOL PER BUILD: shared() keeps one process pool open per library

Warnings ride along inside each note stream and are moved into errors here
"""

import concurrent.futures as cf
import contextlib
import os
import threading

import tqdm

_SHARED = None

# one row for the build errors CSV
def error_row(label, exc):
    return (str(label), type(exc).__name__, str(exc) or repr(exc))


# max_workers=None -> leave one core free (uncapped maxes out CPU lol)
def resolve_workers(max_workers):
    if max_workers is not None:
        return max(1, int(max_workers))
    return max(1, (os.cpu_count() or 1) - 1)

# one process pool for the whole library build
@contextlib.contextmanager
def shared(max_workers=None):
    global _SHARED
    if _SHARED is not None:
        yield _SHARED[0]
        return
    workers = resolve_workers(max_workers)
    pool = cf.ProcessPoolExecutor(max_workers=workers)
    _SHARED = (pool, workers)
    try:
        yield pool
    finally:
        _SHARED = None
        pool.shutdown(cancel_futures=True)


def current():
    return _SHARED[0] if _SHARED is not None else None

# worker(item) -> (result, error)
# chunksize: items per task; None picks one from the item count (at most MAX_CHUNK),
# 1 for items of very different sizes (packages)
def run_parallel(worker, items, desc, unit, max_workers=None, chunksize=None):
    items = list(items)
    if not items:
        return
    if _SHARED is not None:
        pool, workers = _SHARED
        yield from _mapped(pool, worker, items, workers, desc, unit, chunksize)
        return
    workers = resolve_workers(max_workers)
    with cf.ProcessPoolExecutor(max_workers=workers) as pool:
        yield from _mapped(pool, worker, items, workers, desc, unit, chunksize)


# items go out in chunks of at most this many, so the bar moves as work finishes, not only when a big chunk does
MAX_CHUNK = 16

# a chunk of items in one task (fewer round trips for many small files)
def _run_chunk(worker, chunk):
    return [worker(item) for item in chunk]

# results come back in the items' order
# so one slow item (a CON with hundreds of songs) holds back the results after it but not the bar
def _mapped(pool, worker, items, workers, desc, unit, chunksize=None):
    if chunksize is None:
        chunksize = max(1, min(len(items) // (workers * 4), MAX_CHUNK))
    chunks = [items[i:i + chunksize] for i in range(0, len(items), chunksize)]
    lock = threading.Lock()
    with tqdm.tqdm(total=len(items), desc=desc, unit=unit) as bar:
        def done(future, n):
            with lock:
                bar.update(n)
        futures = []
        try:
            for chunk in chunks:
                future = pool.submit(_run_chunk, worker, chunk)
                future.add_done_callback(lambda f, n=len(chunk): done(f, n))
                futures.append(future)
            for future in futures:
                yield from future.result()
        finally:
            for future in futures:
                future.cancel()

# mid/chart results: result is one note stream
def collect_streams(results, errors=None):
    errors = errors if errors is not None else []
    streams = {}
    for stream, error in results:
        if stream is None:
            errors.append(error)
            continue
        errors.extend(stream.pop('warnings', []))
        streams[stream['song_path']] = stream
    return streams

# container results: result is (songs, song_errors), songs a list of (meta_row, note_stream)
def collect_songs(results, errors=None):
    errors = errors if errors is not None else []
    ini_rows, note_index = {}, {}
    for result, error in results:
        if result is None:
            errors.append(error)
            continue
        songs, song_errors = result
        errors.extend(song_errors)
        for meta_row, note_stream in songs:
            errors.extend(note_stream.pop('warnings', []))
            song_path = meta_row['SongPath']
            ini_rows[song_path] = meta_row
            note_index[song_path] = note_stream
    return ini_rows, note_index