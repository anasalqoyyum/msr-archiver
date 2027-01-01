# msr-archiver

Archive Arknights soundtracks from Monster Siren with album metadata, PNG cover art, lyrics, lossless FLAC conversion, and track-level crash recovery.

Built as a single native executable in [Blood](https://blood-lang.org/) (`0.0.30`). The previous Go and Bun implementations remain preserved on the [`legacy/go-bun`](https://github.com/anasalqoyyum/msr-archiver/tree/legacy/go-bun) branch and the `v0.0.1` release.

## Requirements

Runtime dependencies on `PATH`:

- `curl` (HTTPS transfers)
- `ffmpeg` and `ffprobe` (WAV to FLAC conversion, cover art, tagging, and offline verification)
- A filesystem that supports hard links for atomic file publication

Build dependencies:

- Blood `0.0.30`
- Clang (`16+` on Linux x86-64, `18+` on Linux arm64, Apple Clang `17+` on macOS 15+)

## Platform support

| Platform | Status | Notes |
| --- | --- | --- |
| Linux x86-64 | Supported | Tested locally and in CI with glibc 2.27+ |
| Linux arm64 | Supported | Built and tested in CI |
| macOS 15+ (Apple Silicon) | Supported | Built and tested in CI |
| Windows x86-64 | Unsupported | Blood `0.0.30` lists Windows as experimental; use [`legacy/go-bun`](https://github.com/anasalqoyyum/msr-archiver/tree/legacy/go-bun) or `v0.0.1` |
| macOS (Intel) | Unsupported | Not listed as a Blood host; use [`legacy/go-bun`](https://github.com/anasalqoyyum/msr-archiver/tree/legacy/go-bun) or `v0.0.1` |

## Build from source

Install Blood `0.0.30`, fetch dependencies, and compile the release binary:

```sh
blood pkg fetch
blood --frozen build --release -o msr-archiver
```

For portable binaries across older CPUs, set `BLOOD_CPU=generic`.

## Usage

### Interactive terminal browser

Run `./msr-archiver` in an interactive terminal to open the Monster Siren library browser:

```sh
./msr-archiver
./msr-archiver --output ./MonsterSiren --workers 4
```

The browser opens immediately with a loading spinner while fetching the Monster Siren catalog, then switches to a split-pane view showing album status (`New`, `Ready`, `Incomplete`, `Complete`), track lists, and Kitty or Ghostty cover art previews.

| Key | Action |
| --- | --- |
| Arrows or `j` / `k` | Move or scroll |
| Page Up/Down or `Ctrl+U` / `Ctrl+D` | Jump a page |
| `1` / `2` / `3` / `4` | Filter All / New / Incomplete / Complete |
| `/` | Search title, artist, or CID (`Enter` accepts, `Esc` clears) |
| `Space` or `x` | Toggle selection on the focused album |
| `Ctrl+A` | Toggle all visible albums while keeping hidden selections |
| `d` | Open track details (works on narrow terminals) |
| `y` | Copy the focused album title via OSC52 |
| `i` | Redraw cover artwork in Kitty or Ghostty |
| `Enter` | Open dry-run review; press `Enter` again to start archiving |
| `Esc` | Return to the browser before starting |
| `Ctrl+C` | Stop active downloads/conversions and restore the terminal |
| `r` / `b` / `q` | Retry failed albums, return to the browser, or quit |

Inside `tmux`, cover graphics and OSC52 clipboard require passthrough enabled in your `tmux` configuration.

### Command-line automation

Redirected input requires an explicit scope so scripts never start a full download by accident.

```sh
# Preview changes for one album
./msr-archiver --album "酸橙色信笺" --dry-run

# Archive by CID or unique partial title
./msr-archiver --album 5197 --output ./MonsterSiren
./msr-archiver --albums "5197,6647" --workers 4

# Archive every missing or incomplete album
./msr-archiver --all --output ./MonsterSiren

# Resume interrupted albums or restore deleted tracks
./msr-archiver --incomplete --output ./MonsterSiren

# Verify tags, artwork, lyrics, and audio decoding offline
./msr-archiver verify --output ./MonsterSiren
```

Options:

- `--output DIR`: Destination library directory (default `./MonsterSiren`).
- `--album NAME_OR_CID`: Select one album; repeat for titles containing commas.
- `--albums CSV`: Comma-separated album names or CIDs.
- `--all` or `--choose-albums=false`: Archive all albums in the catalog.
- `--incomplete`: Process only started, incomplete, or legacy-recorded albums.
- `--dry-run`: Fetch metadata and report planned writes and conflicts without downloading media or modifying disk.
- `--workers N`: Concurrent album workers (default is `max(2, CPU count)`). Up to two FFmpeg jobs run concurrently.
- `--http-timeout DURATION`: Per-request HTTP timeout such as `2m` or `30s` (default `2m`).
- `--refresh-albums`: Force a catalog refresh from Monster Siren.
- `--album-cache-ttl DURATION`: Catalog cache lifetime such as `24h`, `30m`, or `0` to disable expiry (default `24h`).
- `--album-cache FILE`: Path to a legacy `albums_cache.json` for migration checks.
- `--catalog FILE`: Archive from a local JSON catalog and local WAV/MP3 files instead of Monster Siren.

Exit codes: `0` on success, `1` on failure or unresolved conflicts, `2` on invalid arguments, and `130` on `Ctrl+C` interruption.

## State and recovery

`msr-archiver` writes durable state under `<output>/.msr/`:

- `.msr/catalog.json`: Cached catalog snapshot used to detect newly added albums and fall back if a refresh fails.
- `.msr/albums/<hex-cid>.json`: Per-album manifest recording assigned directory, track order, format markers, and published file attributes (`size`, `inode`, `mtime`). Temporary signed CDN URLs are never written to disk.
- `.msr/writer.lock`: Exclusive lock preventing concurrent writers from corrupting the same library.

Each track streams to a private staging directory on the destination filesystem, encodes and verifies via `ffmpeg` and `ffprobe`, updates the manifest atomically, and publishes with a no-clobber hard link. Interrupting an album leaves finished tracks intact so the next run fetches only remaining tracks. Unknown or modified files in the destination are never overwritten.

## Migrating from Go or Bun

Back up your existing `MonsterSiren` directory before switching writers, and do not alternate between old and new binaries on the same folder.

1. Keep your existing `completed_albums.json` and `albums_cache.json` inside `<output>`. `msr-archiver` reads them without modifying them.
2. Run a dry run first to confirm which existing folders match cleanly:

   ```sh
   ./msr-archiver --all --dry-run --output ./MonsterSiren
   ```

3. Run `./msr-archiver --incomplete --output ./MonsterSiren` (or `--all`) to adopt verified legacy albums. Adoption checks legacy filename sanitization (`_` for spaces and apostrophes), codecs, artwork, lyrics, tags, and full audio decoding without moving or rewriting existing files.
4. Run `./msr-archiver verify --output ./MonsterSiren` offline to confirm integrity.

To roll back, remove `<output>/.msr` and continue using the previous binary from [`legacy/go-bun`](https://github.com/anasalqoyyum/msr-archiver/tree/legacy/go-bun) with your untouched `completed_albums.json`.

## Testing and offline demo

Run the offline TUI demo with 12 generated CJK albums (deleted on exit):

```sh
uv run --no-project demo.py
```

Run compiler checks, linter, Blood unit tests, and the Python integration suite:

```sh
blood --frozen check
blood --frozen lint
blood --frozen test
blood --frozen build --release -o msr-archiver
python3 -m unittest -v test_archive test_tui test_msr
```

On Linux, you can also run the Phase 0 process-control and terminal restoration trial:

```sh
blood --frozen build msr.trial.main --release -o msr_trial
python3 trial.py
```
