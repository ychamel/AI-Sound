# S2: index, descriptors and search

Start after S1 is merged into your base. Read: `briefs/COMMON.md`, `design/WORKER-RULES.md`, stubs `tide/store/{index,descriptors,search}.py`, the finished S1 modules (`layout`, `read`), and the search tests in `tests/sources/test_store_acceptance.py` (`corpus` fixture and the three search/index/similarity tests).

## Do
Files exclusive to you: `tide/store/{index,descriptors,search}.py`, `tests/sources/test_search_unit.py`.

- `descriptors.describe(rate, audio)`: mono mix, native rate, deterministic, finite for silence. 12 numbers: RMS dB (floor −120), crest factor dB, log2 spectral centroid (Hz), 85% rolloff (log2 Hz), spectral flatness, zero-crossing rate, then six octave-band energy fractions with edges scaled by min(rate/2, 24 kHz) (so a source and its resampled copy describe alike). `distance` is Euclidean after dividing by fixed per-dimension scales (document the scales as one constant table).
- `index`: SQLite at `layout.index_path`, plain tables (sources, tags, descriptors, meta schema version). `sync` keys on the sidecar's size, mtime-ns and SHA-256; adds, updates and removes rows; computes descriptors with `read_native` only for new or changed sources; an unreadable, corrupt or wrong-schema database file `.tide/index.sqlite3` (only that file) is deleted and rebuilt; `.tide/pins/` etc. are never touched. A sidecar that fails validation is skipped and reported on stderr, not fatal. Never write into `sources/`. Use one connection per call, WAL not required.
- `search`: syncs, then ranks in Python. Text tokens (lowercase, split on non-alphanumerics) are matched against tags (weight 3), prompt and origin (weight 1), holder (0.5); score is the weighted fraction of query tokens matched; ties break by `source_id`. Empty query lists everything ordered by `source_id`. `tags` filter requires every tag (lowercase compare). A query with no matching token returns no hit. `like=<source_id>` ranks by descriptor distance (score = 1/(1+distance)), excludes nothing; unknown id `MISSING_SOURCE`. Result item exactly as the docstring. `limit < 1` → `INVALID_INPUT`.

## Done when
`pytest tests/sources/test_store_acceptance.py tests/sources/test_search_unit.py -q` passes. Unit tests cover descriptor stability under silence/stereo/high rate, corrupt-database rebuild, stale entry removal, tag/like combinations, and an index sync on 200 tiny sources staying under a few seconds.
