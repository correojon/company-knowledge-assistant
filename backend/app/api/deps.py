"""Request dependencies shared by the API routes."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlmodel import Session


def get_session(request: Request) -> Iterator[Session]:
    """A session on the engine that startup put on ``app.state.app_state``."""
    with Session(request.app.state.app_state.engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
