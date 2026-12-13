"""
KEYS - the hidden key columns written on every analyze run, so D Level can join a sheet's charts to game scores

    md5 / md5_alt      MD5 of the notes file the song was parsed from / the other notes file's, or the .sng container's
    sha1 / sha1_alt    SHA-1 of the same notes file / the other notes file's
    rb_song_id         RB3's numeric song id (text song ids get RB3Enhanced's number), blank for other songs
    copy_keys          every copy's MD5s and SHA-1s, minus the row's own keys, space-separated
    games              the games that load the song: 'ch yarg', 'yarg', or blank (no game loads it)
"""

from functions.instruments import KEY_COLS  # noqa: F401 (the column list lives with the sheet profiles)

GAME_ORDER = ('ch', 'yarg')
ALL_GAMES = 'ch yarg'
PACK_DTA = 'songs.dta'
PACK_FOLDER = 'songs'


# ----------
# identity
# ----------

def _pair(checksums, parsed, candidates, prefix=""):
    alt = next((checksums[prefix + k] for k in candidates if k != parsed and prefix + k in checksums), "")
    return checksums.get(prefix + parsed, ""), alt


# the notes file parsed
def parsed_name(song):
    return 'notes.chart' if song.get('source_format') == 'chart' else 'notes.mid'


def md5_pair(song):
    return _pair(song.get('checksums') or {}, parsed_name(song), ('notes.mid', 'notes.chart', 'sng'))


def sha1_pair(song):
    return _pair(song.get('checksums') or {}, parsed_name(song), ('notes.mid', 'notes.chart'), 'sha1:')


# every copy's MD5s and SHA-1s (the .sng container MD5 included), minus the row's own keys
def copy_keys(song, own=()):
    own = {k for k in own if k}
    keys = [value for copy in song.get('copies') or () for value in (copy.get('checksums') or {}).values()]
    return " ".join(k for k in dict.fromkeys(keys) if k and k not in own)


# -------
# games
# -------

# one path -> the games that load it ('' = none)
def path_games(song_path, walked=None):
    song_path = str(song_path)
    if song_path.count('::') > 1:
        return ''
    if '::' not in song_path:
        return ALL_GAMES
    parts = str(walked or song_path).split('::', 1)[0].replace('\\', '/').rstrip('/').split('/')
    if parts[-1].lower() == PACK_DTA:
        return 'yarg' if len(parts) > 1 and parts[-2].lower() == PACK_FOLDER else ''
    return 'yarg'


# the union over the kept song and its copies, in GAME_ORDER
def song_games(song_path, song):
    found = set(path_games(song_path, song.get('found_at')).split())
    for copy in song.get('copies') or ():
        found.update(path_games(copy.get('path') or '', copy.get('found_at')).split())
    return " ".join(game for game in GAME_ORDER if game in found)


# ------------
# per song
# ------------

# the key columns for one cached song
def song_keys(song_path, song):
    md5, md5_alt = md5_pair(song)
    sha1, sha1_alt = sha1_pair(song)
    return {
        'md5': md5, 'md5_alt': md5_alt, 'sha1': sha1, 'sha1_alt': sha1_alt,
        'rb_song_id': (song.get('meta') or {}).get('SongId'),
        'copy_keys': copy_keys(song, (md5, md5_alt, sha1, sha1_alt)),
        'games': song_games(song_path, song),
    }


def keys_by_song(cache):
    return {song_path: song_keys(song_path, song) for song_path, song in cache['songs'].items()}