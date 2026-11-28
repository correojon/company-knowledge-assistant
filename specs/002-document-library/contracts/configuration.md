# Contract: Configuration additions (Feature 002)

This extends [Feature 001's configuration contract](../../001-walking-skeleton/contracts/configuration.md). All earlier keys, messages and commands are unchanged.

## New environment variables

They go in `.env.example` after `DATA_DIR`, in this order. Each has a one-line comment, and `Settings` uses the same defaults (the existing parity test enforces this). The keys are also added to `CONFIG_KEYS` in `backend/tests/conftest.py`, so a developer's shell never leaks into tests.

| Key | Default | Read by | Meaning |
|---|---|---|---|
| `MAX_UPLOAD_MB` | `25` | backend | Largest accepted file, in megabytes (1 MB = 1 048 576 bytes). Integer, 1–1024 |
| `CHUNK_TARGET_TOKENS` | `500` | backend | Target and maximum size of one document piece, in tokens. Integer, 50–8192 |
| `CHUNK_OVERLAP_TOKENS` | `50` | backend | Overlap between consecutive pieces of the same section, in tokens. Integer, ≥ 0 and below `CHUNK_TARGET_TOKENS` |

A changed chunk setting affects documents processed afterwards. Existing documents keep their pieces until they are re-processed (documented in the README).

## New startup errors (exit code 2, same style as Feature 001)

| Condition | Message |
|---|---|
| Not an integer, or out of range | `Invalid configuration: MAX_UPLOAD_MB: <pydantic message>.` (likewise for the chunk keys) |
| Overlap not below target | `Invalid configuration: CHUNK_OVERLAP_TOKENS must be less than CHUNK_TARGET_TOKENS.` |

## Data directory layout

```text
DATA_DIR/
├── knowledge.sqlite3     # unchanged (Feature 001)
├── files/<sha256>        # original uploads, content-addressed (R2)
└── tmp/                  # in-flight uploads; emptied at startup (R7)
```

`prepare_data_dir` creates `files/` and `tmp/` and checks they are writable. A failure reuses the existing message: `Startup failed: data directory '<path>' is not writable.`

## New commands

| Purpose | Command |
|---|---|
| Upload from the command line (demo, quickstart) | `curl -F file=@samples/pump-manual.pdf localhost:8000/api/documents` |
