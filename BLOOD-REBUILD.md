# MSR Archiver in Blood

Proposed product and engineering spec | January 2027

Build one Blood executable called `msr-archiver`. Give interactive users a library browser and scripts a predictable batch command. Both use the same selection rules, work plan, download engine and completion records. Rebuild the application from scratch. Keep existing libraries usable without moving or rewriting their files.

The first milestone succeeds when a user can interrupt a three-track album after track two, rerun the same command and finish with exactly three correctly tagged files. The second run must request audio only for track three.

## What changes for the user

| Situation | Proposed behavior |
| --- | --- |
| I come back after a month | Open on new and unfinished albums. Show the catalog age, last successful refresh and a shortcut to show everything. Distinguish newly discovered releases from older albums I never selected. |
| I want a few albums | Filter by title, artist or CID. Keep selections when the filter changes. Show how many selected albums are hidden. |
| I want to know what will change | Review the destination, albums, tracks to fetch, existing tracks to keep and conflicts. Show unknown sizes as unknown. |
| A transfer fails | Keep other albums moving. Show the failed track, stage, reason and next action. Offer retry for failed work only. |
| I deleted a file | Show the album as incomplete. Offer to restore the missing file without touching its siblings. |
| I run a scheduled job | Use an explicit scope and a stable exit code. Send progress to stderr and an optional JSON result to stdout. |

### Interactive flow

1. **Browse.** With an empty library, show the whole catalog. On later visits, default to New and Incomplete, with All one key away. If the filtered list is empty, show "You're up to date" and the number of other albums available. New means first seen since the previous successful catalog refresh. Keep that marker across cached launches. Never treat a failed refresh as a new baseline.
2. **Inspect.** Show the focused album's artists, ordered tracks, local status and cover. Wait 150 ms after movement before requesting details. Cancel superseded requests or discard late replies by CID. On narrow terminals, open details with `d` in place of the list. A failed preview leaves the picker usable.
3. **Select.** Keep arrows, `j/k`, page keys, `Ctrl+U/D`, `/`, `Space` or `x`, and `Ctrl+A` for visible rows. Escape clears the filter. Enter reviews the entire selection. Offer a single-key switch between All, New, Incomplete and Complete. Show shortcuts in the footer.
4. **Review.** Resolve track lists for selected albums. Group work under Download, Keep and Needs attention. Show the actual output directory. For example, "3 albums selected. Download 4 tracks, keep 17, resolve 1 conflict." Enter starts eligible work. Escape returns with selection and scroll position intact. Never interpret an empty selection as all albums.
5. **Transfer.** Show completed tracks over planned tracks, active albums, current stage, transfer rate, bytes and retry countdown. Show percentages only with a known total. Keep a scrollable log. Ctrl+C stops scheduling, cancels children, saves finished work and restores the terminal.
6. **Finish.** Count saved, skipped, failed and unresolved tracks separately. Show the output path. Press `r` to retry failures, `b` to browse or `q` to quit. Print a plain summary after leaving the full-screen view.

Preserve Kitty and Ghostty cover previews, manual redraw with `i`, tmux passthrough where enabled, and OSC52 copy for user-selected text. Leave tmux settings alone. Fall back to text when graphics are unavailable. Keep embedded artwork independent of terminal support.

### Command contract

```sh
msr-archiver
msr-archiver --albums "A Walk in the Dust,ab12cd34" --dry-run
msr-archiver --all --output ./MonsterSiren --workers 4 --json
msr-archiver --incomplete
msr-archiver verify --output ./MonsterSiren
```

- With an interactive terminal and no scope, open the picker. With redirected input and no scope, print usage and exit 2. Never start a full archive by accident.
- Retain `--choose-albums` and `--choose-albums=false`. The latter means all albums when no explicit selection is present. Add `--all` as a shorter spelling. Explicit `--albums` bypasses the picker. Reject conflicting explicit scopes.
- Match each comma-separated query by exact CID, then exact case-insensitive name, then unique partial name or CID. Deduplicate by CID. List ambiguous candidates with IDs. Resolve every query before starting transfers. Accept repeated `--album` for titles containing commas.
- `--incomplete` selects previously started or damaged albums. `--all` includes never-selected albums. Both skip intact tracks. Neither deletes files when releases disappear upstream.
- `--dry-run` may fetch metadata. It makes no filesystem changes and fetches no media. `verify` checks local records, expected files, tags and readable audio offline. Report discrepancies without repairs. Rerunning a download scope repairs missing files. Require explicit review before replacing an existing damaged file.
- Preserve `--output ./MonsterSiren`, `--workers` defaulting to the greater of two and the CPU count, `--http-timeout 2m`, `--refresh-albums`, `--album-cache` and `--album-cache-ttl 24h`. A nonpositive TTL disables expiry. Keep the default cache at `<output>/albums_cache.json`.
- With `--json`, emit one versioned object containing scope, destination, counts, warnings and per-track outcomes with IDs, stage, relative path and error code. Omit signed URLs. Exit 0 for success or no work, 1 for failures or unresolved conflicts, 2 for invalid input or missing prerequisites and 130 for interruption.

## Archive contract

Use the Monster Siren catalog, album track order and song details as the source of truth for selected releases. Treat IDs as opaque strings. Key tracks by album CID and song CID so one recording can appear on multiple albums.

| Input | Required result |
| --- | --- |
| Album | Preserve the existing sanitized album folder and `cover.png`. Reuse one cover across its tracks. |
| WAV | Encode losslessly to `<title>.flac`. |
| MP3 | Preserve the MP3 audio stream in `<title>.mp3`. |
| Published lyrics | Keep `<title>.lrc` and embed the lyrics. An absent lyric URL is valid. A failed advertised asset remains retryable. |
| Metadata | Write album, title, album artists, track artists, one-based track number and cover art. Preserve Unicode and artist order. |
| Unexpected response | Reject empty media, HTML error bodies and unsupported formats. Report the affected track. Never publish a partial file. |

Keep existing filenames where possible. Sanitize paths before writing. Reject traversal and paths outside the destination. If two new names collide after sanitization or case folding, append a stable CID suffix. Never overwrite an unrelated existing file. Show the proposed alternate name in review.

### State and recovery

Use a versioned JSON manifest per album under `<output>/.msr/albums/`, with a filesystem-safe encoding of the CID. Store the display name, assigned directory, ordered track IDs, expected assets, relative paths, sizes and last successful stage. Keep temporary URLs out of durable state. Only one process may write a library at a time.

1. Read the existing catalog cache and `completed_albums.json` without modifying completion history. A name match is a hint. Match a unique album, then check its expected files and metadata before adopting them. Flag ambiguous or unverifiable matches. Never silently adopt a different release.
2. On ordinary startup, check recorded paths and sizes locally. Fetch current track lists for selected albums before skipping them. A newly added track reopens the album. Keep removed tracks on disk. Treat an empty remote track list as unresolved.
3. Stream to temporary files on the destination filesystem. Convert, tag and inspect the result before publishing it by rename. Record each finished track through an atomic manifest replacement. Derive album completion from all expected tracks and assets.
4. If a crash occurs between rename and manifest update, inspect the existing file on restart and adopt it if it matches. Retry an interrupted track from the beginning. Byte-range resume is outside the first release.
5. Refresh an expired or explicitly refreshed catalog. Validate the response before replacing the cache. On failure, show the age of the last valid cache and continue with a warning. Without a usable cache, fail with the specific cause.

The old executables will not see new completion records. Keep separate output roots during testing. Back up the library before switching writers. Rollback means returning to the prior executable and its saved state. Do not alternate writers on one live library.

## Blood implementation

[Blood's homepage](https://blood-lang.org/) describes an early pre-alpha language with typed effects, JSON and CLI derivation, and model checking. It warns against production use of its unaudited TLS. The [official repository](https://github.com/anomalyco/blood) lists terminal packages and supported hosts. Pin the compiler version that passes the prototype. Record it with the test results.

| Responsibility | Proposed implementation | What to prove first |
| --- | --- | --- |
| Selection and planning | Pure Blood functions turn catalog data, local observations and user intent into ordered actions with reasons. | The picker, dry run and batch mode produce identical plans for identical inputs. |
| External operations | Use typed effects for clock, catalog access, filesystem and child processes. Supply deterministic test implementations. | A test can inject a timeout or interrupted write without real network access. |
| HTTPS | Start with system curl and certificate verification enabled. Pass arguments directly. Restrict requests and redirects to HTTPS. Stream to disk and collect status, length and progress. | Cancel a slow transfer, reap the child and keep memory bounded. If progress is inadequate, evaluate libcurl behind the same interface. |
| Media | Use FFmpeg for conversion, image processing and tags. Use ffprobe for inspection. Check dependencies before starting work. | Verify a synthetic WAV and MP3 with artwork, multiple artists and multiline lyrics. |
| Scheduling | Bound active albums by `--workers`. Process tracks in album order. Start with two concurrent FFmpeg jobs at most. One coordinator owns state updates and emits progress events. | Cancellation under load leaves no orphan process or false completion. |
| Terminal | Prototype Blood's `tui` and `terminal` packages. Render the same events as the plain logger. | Exercise resize, Unicode widths, key handling, terminal restoration and image placement inside tmux. |

Retry transient network errors, HTTP 408, 429 and 5xx up to three total attempts. Respect Retry-After when supplied. Otherwise back off with jitter. Do not retry invalid data, permission errors or disk exhaustion. A failed track must not cancel unrelated albums.

The runtime cost of this approach is a dependency on curl and ffprobe alongside FFmpeg. It keeps the product logic in Blood and gives the experiment a clear test of process control. Do not assume faster downloads because of language benchmarks.

## Delivery and release criteria

| Milestone | Deliverable | Pass condition |
| --- | --- | --- |
| 0. Toolchain trial | Linux x86-64 project with pinned Blood, local fixture server and synthetic media | Parse catalog JSON, cancel a streaming child, rename a file atomically and restore a resized terminal after Ctrl+C. Record any compiler or package blockers. |
| 1. One album | Headless selection, media pipeline and manifest | Pass the three-track interruption test. Independently inspect tags, artwork, lyrics and codecs. A third run transfers no media. |
| 2. Existing libraries | Import, cache, parallel work, dry run and verification | Adopt a complete legacy folder without changing its files. Restore one missing track. Distinguish duplicate titles. Survive failed refresh, disk full and a crash after rename. |
| 3. Interactive parity | Browser, review, progress, retry and terminal integrations | Hidden selections survive filtering. Rapid navigation never displays the wrong track list. The same selection produces the batch plan. Test graphics and text-only terminals. |
| 4. Replacement | Versioned packages, checksums and migration guide | Run the acceptance suite on every advertised platform. Compare a disposable legacy library before and after adoption. Publish the exact support matrix and dependency versions. |

Use fabricated catalog responses and generated test tones for repeatable tests. Model-check a small two-track album with success, failure, cancellation and restart. Assert that incomplete work cannot become complete and a retry cannot replace a verified sibling. Use filesystem fault tests for crash behavior outside that model.

Start on Linux x86-64. Then test Linux arm64 and Apple Silicon. Blood lists Windows x86-64 as experimental and does not list Intel macOS as a supported host. The existing release workflow targets both. Keep the prior releases available until those users have a tested replacement or an explicit support decision.

Defer a desktop GUI, playback, cloud sync and a custom codec stack. The most useful result of this experiment is evidence that Blood can run a recoverable terminal application across the intended platforms.
