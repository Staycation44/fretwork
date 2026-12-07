# Fretwork - Full Band Difficulty Analyzer <!-- omit in toc -->

Fretwork is an analysis tool to calculate difficulty values for **Full Band (Guitar / Bass / Keys / Drums / Vocals)** from song files for **Guitar Hero / Rock Band / Clone Hero / YARG** using metrics derived directly from the charted notes (See Methodology.md for details)

[Explainer video with some historical context](https://youtu.be/emoWMpDJ4ls)

[Part 2 reviewing the 1.1 version](https://www.youtube.com/watch?v=3cfN8sTGJek)

Libraries required: **pandas, numpy, tqdm, mido, matplotlib, and openpyxl** 

![Render Example](https://github.com/Staycation44/fretwork/blob/main/renders/02139802XG_Dragonforce%20-%20Through%20The%20Fire%20Flames.png)

## Using Fretwork <!-- omit in toc -->
To use the tool setup **config** and run these in order:

1. **Build** - Scan a library, save everything into a cache file, & create a backup of original difficulties
2. **Analyze** - Turn Build's cache into an .xlsx spreadsheet including song metadata and calculated metrics for every song/instrument combo.
Optionally, applies calculated difficulty to `song.ini` files for use in-game (container files are skipped), or restores them back to their originals from the backup
3. **Render** - Output a PNG graph of metrics over time for one or more song/instrument combos based on a retrieval code from the spreadsheet

## Index <!-- omit in toc -->
- [1. Setting up Config](#1-setting-up-config)
- [2. Building a cache](#2-building-a-cache)
- [3. Analyzing a cache](#3-analyzing-a-cache)
- [4. Rendering song graphs](#4-rendering-song-graphs)
- [5. Extension Ideas](#5-extension-ideas)
- [Third-Party Attributions](#third-party-attributions)
- [License](#license)

---

## 1. Setting up Config

If you have a standard install and are running just your libraries as set in CH or YARG you should no longer need to set a file path.

You may need to make some changes if you have a portable install

| Setting | What it does | Example |
|---|---|---|
| `LIBRARY_PATH` | Your song library: a folder, a list of folders, or the folders the games use | `r"C:\Users\[user]\Documents\Clone Hero\Songs"` or `"games"` (default, no issues if you only play one or the other) |
| `HEADER` | A short name for the library, becomes the prefix on every output file | `"Library"` (default) |
| `MORE_LIBRARIES` | Optional: more libraries set as {"header": "path",} | `{"Pack2026": r"C:\Downloads\Pack 2026"}` |
| `CH_PORTABLE_PATH` / `YARG_DATA_PATH` | Only for `"games"` / `"ch"` / `"yarg"`, for portable installs | `None` (default) |
| `DIFF_WRITE_MODE` | Change from None to allow Analyze to write/restore your `song.ini` files | `"CalcTier"` |

This tool has only been tested on windows devices, but should work on Mac/Linux with OS-correct file paths.

`HEADER` is how Build defines a cache of song data, and how Analyze & Render search that cache. If you keep multiple libraries, add them to `MORE_LIBRARIES` and pick them with `--header`.

All outputs are named: `{header}_{kind}_{timestamp}.{ext}`

ex. `Library_cache_08052026-0330.pkl`, `Library_metrics_08052026-0330.xlsx`.

---

## 2. Building a cache

`build.py` walks the library's song folders, finds every `song.ini`, `notes.chart`, and `notes.mid` (now supports `.sng`, `rb3con`, and `dta` formats like extracted `ARK`, `con`, & `pkg`), reads them, and writes one cache file containing every song's note timing and metadata. A CSV containing per instrument original difficulties is also saved.

By default this will run on the `LIBRARY_PATH` & `HEADER` set in the config.

**Outputs in `/caches` folder:**

- `{header}_cache_{timestamp}.pkl`: The main output used by Analyze and Render
- `{header}_errors_{timestamp}.csv`: Only generated if some songs failed to parse, this lists which file failed and why (e.g. missing valid instruments, corrupt midi file)
- `{header}_BackupData.csv`: A backup that stores all difficulties that were found at the time of building

**Optional arguments:**
- `--header NAME [NAME ...]`: build other libraries (`HEADER` or names in `MORE_LIBRARIES`)
- `--path PATH [PATH ...] --header NAME`: build a one-off library that isn't in `config.py` (folders, or `games` / `ch` / `yarg`)

---

## 3. Analyzing a cache

`analyze.py` loads the most recent cache for your config's `HEADER`, computes difficulty metrics for every song/instrument/selected level combo, and writes a **.xlsx spreadsheet**.

Optionally, `analyze.py` can also update each instrument's `song.ini` `diff_*` tag for use in-game (container files are skipped: con, pkg, sng). You can also restore all of them to the original assigned value. This option runs via args or `DIFF_WRITE_MODE` in the config.

**Outputs in `/metrics` folder:**

An .xlsx spreadsheet named `{header}_metrics_{timestamp}.xlsx` with:
- **One tab per instrument group** that has data in the cache, filterable by `E`/`M`/`H`/`X` levels
- **Retrieval codes** - an 8-digit song hash plus level(`E`/`M`/`H`/`X`) and instrument (`G`/`C`/`R`/`B`/`K`/`D`/`V`/`H`), ex. `04821993XG` for an Expert Guitar song
- **Metadata** - Song Title, Artist, Level, Type (Instrument), Charter, Release/Source, Difficulty (song.ini diff tags)
- **D scores** & updated Remap/CalcTier numbers

Using `XLSX_LEVELS` in the config you can adjust the mix of Easy/Medium/Hard/Expert you want in the sheet.

The raw formula components are dropped by default but they can be included as hidden columns by using `EXTRA_METRICS = True` in the config.

**Full D formula, Remap tables, & CalcTier detail in `Methodology.md`**

In the metrics spreadsheet / render header, you'll see D translated two ways:
- **RemapDiff (0–6):** A manual grouping, calibrated to roughly match the percentage of official releases across the tiers. Capped at 6.
- **CalcTier:** A continuous, log-scaled tiering calculation. This value is not capped, so tiers can extend well past 6 as songs get harder.

**Optional arguments:**

- `--header NAME [NAME ...]`: analyze other libraries' most recent caches, one spreadsheet each (no rebuild). Any header with a cache works; one without a cache is skipped with a note
- `--cache`: point at a specific cache file, instead of most recent for the header
- `--diff-mode`: `CalcTier`, `RemapDiff`, `Restore`, or `None` (not case sensitive)
  - `CalcTier`/`RemapDiff` writes selected value into every song's own `diff_*` tag, per instrument
  - `Restore` returns every instrument's `diff_*` values back to its `{header}_BackupData.csv` original, throws errors for songs moved/deleted
  - `None` leaves every `song.ini` alone for this run, even if `DIFF_WRITE_MODE`/`DIFF_WRITE_OVERRIDES` would write
- `--xlsx-levels`: which EMHX levels go in the spreadsheet for this run, e.g. `X`, `EX`, `EMHX`, or `ALL` (default: `XLSX_LEVELS` in the config). This only filters rows - `song.ini` writes use the Expert anchor either way

**Per-instrument exceptions:** `DIFF_WRITE_OVERRIDES` in the config lets individual instruments use a different mode than `--diff-mode`/`DIFF_WRITE_MODE`, or skip writing.
- Overrides still apply when `DIFF_WRITE_MODE` is `None` - only the listed instruments are written
- `Restore` always restores every instrument and ignores overrides
- An unknown mode or instrument key stops Analyze before anything runs

**`song.ini` writes run on one library:** with more than one `--header`, any write mode stops Analyze before it starts

**Note: After updating `song.ini` data, you MUST SCAN SONGS for the new metadata to work.**

---

## 4. Rendering song graphs

`python render.py [retrieval code]`

`render.py` draws one PNG graph of difficulty over time for a specific song/instrument/level combo, using its retrieval code.

**Make sure the header in config matches the spreadsheet/library you are rendering from!**

You can render several at once, any mix of instruments and levels:

`python render.py 04821993EG 71620045MB 09933120HD 23859937XV`

Or from a text file, one code per line:

`python render.py --codes-file picks.txt`

**Outputs:**

One PNG per code, named `{code}_{Artist} - {Song}.png`, showing:

**5 Fret**
- **D** - overall difficulty over time
- **Notes** - note density per second
- **Variability** - how much the fret pattern is changing per second

**Drums**
- **D** - overall difficulty over time
- **Hands** - Hand note density per second
- **Travel** - how much movement across the pads is happening per second
- **Kicks** - Kick note density per second

**Vocals**
- **D** - overall difficulty over time
- **Pitch** - Pitch movement density per second
- **Syllables** - Sung notes + Talkies per second
- **Percussion** - Percussion hit density per second (only rendered if present)
  
Graphs are available in light or dark mode depending on `functions/render_config.py`.

**Optional arguments:**
- `--header NAME [NAME ...]` / `--cache`: pick which library/cache to pull from
- `--out-dir`: where to save the PNGs (defaults to `RENDER_DIR` in `config.py`)

---

## 5. Extension Ideas

**Extension Ideas:**
- .sng / rb3con diff writeback
- Pro Instruments
- Scoring by totals (as opposed to average), type of notes (singles by type/state, chords by type)
- D by section + Section names for renders
- Including strum/hopo/tap state by note in the cache
- Actually doing something with note state once it exists
- Star Power Difficulty (how hard are SP phrases to hit?)
- Rhythm changes/variability possibly easier than pattern recognition?
- Pattern recognition (chords, trills, runs, zigs, quads, quints, anchoring, etc) / Ngrams
- A strain-based difficulty metric splitting strum vs fret
- DDR Groove Radar style scoring (probably tied to patterns)

---

## Third-Party Attributions

Fretwork's own code is MIT-licensed (see below), but a few pieces of format documentation and one adapted implementation came from other projects:

| Source | Used for | License | Notes |
|---|---|---|---|
| [TheNathannator/ChartFormats](https://github.com/TheNathannator/GuitarGame_ChartFormats) | `.chart`/`.mid` track, section, and pitch-block details used throughout `instruments.py`, `mid_parser.py`, `chart_parser.py`, `vocal_parser.py` | CC0 1.0 Universal | Reference |
| [mdsitton/SngFileFormat](https://github.com/mdsitton/SngFileFormat) | `.sng` container spec for `sng_parser.py` | MIT | Reference |
| [Free60 project](https://free60.org/System-Software/Formats/STFS/) | STFS format details for `rb3con_parser.py` | ??? | Reference |
| [Rock Band Customs Project](https://rock-band-customs.gitlab.io/authoring-dtas.html) | `songs.dta` field reference for `rb3con_parser.py` | ??? | Reference|
| [arkem/py360](https://github.com/arkem/py360) | STFS block-address math used in `rb3con_parser.py` adapted from py360's `stfs.py` | BSD | Copyright notice reproduced in `rb3con_parser.py` per the license's terms |
| [mtolly/onyx](https://github.com/mtolly/onyx) | RB3 rank-to-tier values for `rb3con_parser.py` | GPL-3.0 | Threshold Reference |
| [StackOverflow0x/RB3-Difficulty-Slider](https://github.com/StackOverflow0x/RB3-Difficulty-Slider) | RB3 rank-to-tier values for `rb3con_parser.py` | ??? | Threshold Reference |
| [mariteaux GH2 modding tutorials](https://mariteaux.somnolescent.net/modding/guitar-hero/tutorials/adding-new-song-definitions/) | GH2 `songs.dta` layout and pack structure for `dta_parser.py` + tools to unpack `ARKs` and convert `songs.dtb` | ??? | Reference |

## License
**MIT** - see LICENSE for details.
