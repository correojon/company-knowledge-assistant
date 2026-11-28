# Backend

The FastAPI backend of the Company Knowledge Assistant. See the [root README](../README.md) for setup, configuration and troubleshooting.

Commands, run from this folder:

```bash
uv run python -m app                         # start the backend on http://localhost:8000
uv run pytest && uv run ruff check .         # tests and lint
uv run python -m app.llm.check "Say hello"   # dev check of the active language model
```
