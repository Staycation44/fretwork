"""
RB3CON_PARSER - Reads RB3 STFS packages into the same metadata-row / note-stream shapes expected by build.py

STFS block-address math (_fix_blocknum/_get_blockhash) is adapted from arkem/py360: https://github.com/arkem/py360
whose own credited source is the Free60 project's STFS documentation: https://free60.org/System-Software/Formats/STFS/

Only the .mid and songs.dta entries inside a song's folder are ever read
.mogg (audio) is never opened & often encrypted anyway

DTA metadata (songs.dta) reference: https://rock-band-customs.gitlab.io/authoring-dtas.html
DTA text parsing lives in parsers/dta.py (shared with dta_parser)

One container can hold multiple songs
each song folder under /songs/ is matched to its own entry in songs.dta by its internal song-id symbol
song_path for each is f"{container path}::{song_id}" since there's no per-song file to key against
A song that fails inside a multi-song pack is logged on its own, the rest should still load

Each song carries the MD5 + SHA-1 of its .mid

DIFFICULTY: DTA rank values -> 0-6 tiers live in parsers/dta.py (RANK_DIFF_MAPS, shared with dta_parser)

this module does no note-level work itself, just hands data to the parsers
RB3's core-instrument MIDI track names match what mid_parser expects unchanged
"""

import hashlib
import os
import pathlib
import struct

from parsers import dta, ini_parser, mid_parser, pool

STFS_MAGICS = (b'CON ', b'LIVE', b'PIRS')

# Fast path by name, an extensionless file is checked for STFS magic
FILENAME_SUFFIXES = ('_rb3con',)

# _Stfs reads this much header up front, so anything smaller can't be a valid package
STFS_HEADER_SIZE = 0x971A

class Rb3ConError(ValueError):
    """Raised for a malformed/unrecognized rb3con package."""


def is_rb3con_filename(name):
    lname = name.lower()
    return any(lname.endswith(suffix) for suffix in FILENAME_SUFFIXES)


# Content-based detection for packages without a _rb3con name
def sniff_rb3con(path):
    try:
        if os.path.getsize(path) < STFS_HEADER_SIZE:
            return False
        with open(path, 'rb') as f:
            return f.read(4) in STFS_MAGICS
    except OSError:
        return False


# ------------------------
# STFS container reading
# ------------------------

class _BlockHash:
    __slots__ = ('info', 'nextblock')

    def __init__(self, data):
        self.info = data[0x14]
        self.nextblock = struct.unpack(">I", b'\x00' + data[0x15:0x18])[0]


class _FileEntry:
    __slots__ = ('name', 'isdirectory', 'firstblock', 'pathindex', 'size')

    def __init__(self, data):
        self.name = data[:0x28].rstrip(b'\x00').decode('utf-8', errors='replace')
        if not self.name:
            raise Rb3ConError("empty filename in file table")
        self.isdirectory = (data[0x28] & 0x80) == 0x80
        self.firstblock = struct.unpack("<I", data[0x2F:0x2F + 3] + b'\x00')[0]
        self.pathindex = struct.unpack(">h", data[0x32:0x34])[0]
        self.size = struct.unpack(">I", data[0x34:0x38])[0]


# The block-address math in this class (_fix_blocknum, _get_blockhash, _read_filetable_chain)
# adapted from arkem/py360 (https://github.com/arkem/py360)
# py360 is used under its license:
#
#   Copyright 2011 Arkem. All rights reserved.
#
#   Redistribution and use in source and binary forms, with or without modification, are
#   permitted provided that the following conditions are met:
#
#   Redistributions of source code must retain the above copyright notice, this list of
#   conditions and the following disclaimer. Redistributions in binary form must reproduce the
#   above copyright notice, this list of conditions and the following disclaimer in the
#   documentation and/or other materials provided with the distribution.
#
#   THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT
#   NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
#   PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE AUTHOR OR CONTRIBUTORS BE LIABLE FOR ANY
#   DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT
#   NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS;
#   OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
#   CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
#   OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

class _Stfs:
    def __init__(self, path):
        self.path = path
        self.fd = open(path, 'rb')
        try:
            self._open()
        except BaseException:
            self.fd.close()
            raise

    def _open(self):
        magic = self.fd.read(4)
        if magic not in STFS_MAGICS:
            raise Rb3ConError(f"not an STFS package (bad magic {magic!r})")
        self.fd.seek(0)
        header = self.fd.read(STFS_HEADER_SIZE)
        if len(header) < STFS_HEADER_SIZE:
            raise Rb3ConError("truncated STFS header")

        entry_id = struct.unpack(">I", header[0x340:0x344])[0]
        self.table_size_shift = 0 if ((entry_id + 0xFFF) & 0xF000) >> 0xC == 0xB else 1
        self.table_step = 0xAC if self.table_size_shift else 0xAB     # blocks between level-0 hash tables

        self.filetable_blockcount = struct.unpack("<H", header[0x37C:0x37E])[0]
        self.filetable_blocknumber = struct.unpack("<I", header[0x37E:0x381] + b'\x00')[0]
        self.allocated_count = struct.unpack(">I", header[0x395:0x399])[0]

        self._parse_filetable()

    def close(self):
        self.fd.close()

    def _read_block(self, blocknum, length=0x1000):
        self.fd.seek(0xC000 + blocknum * 0x1000)
        return self.fd.read(length)

    def _fix_blocknum(self, block_num):
        adjust = 0
        if block_num >= 0xAA:
            adjust += ((block_num // 0xAA) + 1) << self.table_size_shift
        if block_num >= 0x70E4:
            adjust += ((block_num // 0x70E4) + 1) << self.table_size_shift
        return adjust + block_num

    def _get_blockhash(self, blocknum, table_offset=0):
        record = blocknum % 0xAA
        tablenum = blocknum // 0xAA * self.table_step
        if blocknum >= 0xAA:
            tablenum += (blocknum // 0x70E4 + 1) << self.table_size_shift
            if blocknum >= 0x70E4:
                tablenum += 1 << self.table_size_shift
        tablenum += table_offset - (1 << self.table_size_shift)
        hashdata = self._read_block(tablenum)
        return _BlockHash(hashdata[record * 0x18: record * 0x18 + 0x18])

    # File table's first block is conventionally block 0
    def _read_filetable_chain(self, firstblock, numblocks):
        buf = bytearray()
        block = firstblock
        for _ in range(numblocks):
            buf += self._read_block(self._fix_blocknum(block), 0x1000)
            blockhash = self._get_blockhash(block)
            if self.table_size_shift > 0 and blockhash.info < 0x80:
                blockhash = self._get_blockhash(block, 1)
            block = blockhash.nextblock
        return bytes(buf)

    def _read_chain(self, firstblock, size):
        buf = bytearray()
        block = firstblock
        info = 0x80
        remaining = size
        while remaining > 0 and 0 < block < self.allocated_count and info >= 0x80:
            readlen = min(0x1000, remaining)
            buf += self._read_block(self._fix_blocknum(block), readlen)
            remaining -= readlen
            blockhash = self._get_blockhash(block)
            if self.table_size_shift > 0 and blockhash.info < 0x80:
                blockhash = self._get_blockhash(block, 1)
            block = blockhash.nextblock
            info = blockhash.info
        return bytes(buf)

    def _parse_filetable(self):
        raw = self._read_filetable_chain(self.filetable_blocknumber, self.filetable_blockcount)
        entries = []
        for i in range(0, len(raw), 0x40):
            chunk = raw[i:i + 0x40]
            if len(chunk) < 0x40 or chunk[0] == 0:
                continue
            try:
                entries.append(_FileEntry(chunk))
            except Rb3ConError:
                continue

        self.paths = {}
        for entry in entries:
            parts = [entry.name]
            cur = entry
            while cur.pathindex != -1 and cur.pathindex < len(entries):
                cur = entries[cur.pathindex]
                parts.append(cur.name)
            parts.reverse()
            self.paths['/'.join(parts)] = entry

    def read_file(self, entry):
        return self._read_chain(entry.firstblock, entry.size)


# --------------------
# Song-level parsing
# --------------------

# MD5 + 'sha1:'-prefixed SHA-1 of a song's midi (the SHA-1 is the duplicate key)
def midi_checksums(mid_bytes):
    return {'notes.mid': hashlib.md5(mid_bytes).hexdigest(), 'sha1:notes.mid': hashlib.sha1(mid_bytes).hexdigest()}


# (folder, midi file name) from an entry's (song (name "songs/<folder>/<file>"))
def _song_folder(song_entry):
    song = dta.find(song_entry, 'song')
    name = dta.find_text(song, 'name') if song else None
    parts = str(name or '').replace('\\', '/').strip('/').split('/')
    if len(parts) >= 3 and parts[0].lower() == 'songs':
        return parts[1], parts[-1] + '.mid'
    return None, None


# mid_name: the .mid from songs.dta names, otherwise the folder's first .mid
def _rb3con_song(stfs, song_id, song_entry, folder_path, mid_name=None):
    song_path = f"{stfs.path}::{song_id}"

    meta_row = ini_parser.ini_metadata_from_pairs(dta.song_pairs(song_entry), song_path)
    if dta.custom_source(song_entry):
        meta_row['Official'] = False
    meta_row['SongId'] = dta.song_key(song_entry)

    in_folder = [(path, e) for path, e in stfs.paths.items()
                 if path.startswith(folder_path + '/') and path.lower().endswith('.mid') and not e.isdirectory]
    mid_entry = next((e for path, e in in_folder if mid_name and path.lower() == f"{folder_path}/{mid_name}".lower()),
                     None) or next((e for _, e in in_folder), None)
    if mid_entry is None:
        raise Rb3ConError(f"{song_path}: no .mid file found under {folder_path}")

    mid_bytes = stfs.read_file(mid_entry)
    note_stream = mid_parser.mid_notes_from_bytes(mid_bytes, song_path, warn_label=f"{song_path}!{mid_entry.name}")
    note_stream['checksums'] = midi_checksums(mid_bytes)
    return meta_row, note_stream


# Parses every song in one .rb3con -> (results, song_errors)
#   results:     list of (meta_row, note_stream) pairs, allows for multi songs packs
#   song_errors: (song_path, error, message) for songs in the pack that failed on their own
def rb3con_songs(path):
    path = str(pathlib.Path(path).resolve())
    stfs = _Stfs(path)
    try:
        dta_entry = next(
            (e for p, e in stfs.paths.items() if p.lower().endswith('songs.dta') and not e.isdirectory),
            None)
        if dta_entry is None:
            raise Rb3ConError(f"{path}: no songs.dta found in package")
        dta_text = stfs.read_file(dta_entry).decode('latin1')
        dta_songs = {entry[0]: entry for entry in dta.song_entries(dta.parse(dta_text))}

        song_folders = {
            p[len('songs/'):].lower(): p
            for p, e in stfs.paths.items()
            if e.isdirectory and p.lower().startswith('songs/') and p.count('/') == 1
        }

        results = []
        song_errors = []
        matched = 0
        for song_id, song_entry in dta_songs.items():
            folder, mid_name = _song_folder(song_entry)
            folder_path = song_folders.get((folder or song_id).lower()) or song_folders.get(song_id.lower())
            if folder_path is None:
                if dta.find(song_entry, 'song') is not None:
                    song_errors.append(pool.error_row(
                        f"{path}::{song_id}",
                        Rb3ConError(f"no song folder for {song_id} (songs/{folder or song_id}/ isn't in the package)")))
                continue
            matched += 1
            try:
                results.append(_rb3con_song(stfs, song_id, song_entry, folder_path, mid_name))
            except Exception as exc:
                # one broken song doesn't remove the pack
                song_errors.append(pool.error_row(f"{path}::{song_id}", exc))

        if not matched:
            raise Rb3ConError(f"{path}: no song folders matched an entry in songs.dta")
        return results, song_errors
    finally:
        stfs.close()


# -----------
# Search loop - parallel, same shape as sng_loop
# -----------

def _rb3con_worker(file):
    try:
        return rb3con_songs(file), None
    except Exception as exc:
        return None, pool.error_row(file, exc)


# rb3con packages -> (ini_rows, note_index): dicts keyed by song_path for build.py
def rb3con_loop(files, errors=None, max_workers=None):
    results = pool.run_parallel(_rb3con_worker, files, "Parsing rb3con", "file", max_workers, chunksize=1)
    return pool.collect_songs(results, errors)