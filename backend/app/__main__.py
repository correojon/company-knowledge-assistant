"""``python -m app``: load settings, prepare the store, then serve (FR-008).

Bad configuration ends with one readable line per problem and exit code 2. Startup
runs before uvicorn so a broken store ends with one readable line and exit code 1,
not a lifespan traceback (contracts/configuration.md "Startup errors").
"""

import sys

import uvicorn
from pydantic import ValidationError

from app.config import format_settings_errors, load_settings, startup_notice
from app.db import StartupError
from app.main import create_app, startup

HOST = "0.0.0.0"
PORT = 8000


def main() -> None:
    try:
        settings = load_settings()
    except ValidationError as exc:
        for line in format_settings_errors(exc):
            print(line, file=sys.stderr)
        sys.exit(2)
    notice = startup_notice(settings)
    if notice is not None:
        print(notice, flush=True)

    try:
        state = startup(settings)
    except StartupError as exc:
        print(f"Startup failed: {str(exc).rstrip('.')}.", file=sys.stderr)
        sys.exit(1)
    print(state.migration_summary, flush=True)
    print(state.recovery.summary, flush=True)

    try:
        uvicorn.run(create_app(settings, state=state), host=HOST, port=PORT)
    finally:
        state.engine.dispose()


if __name__ == "__main__":
    main()
