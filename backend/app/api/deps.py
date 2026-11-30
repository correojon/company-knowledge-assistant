"""Request dependencies shared by the API routes."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import Engine
from sqlmodel import Session

from app.config import Settings


def get_session(request: Request) -> Iterator[Session]:
    """A session on the engine that startup put on ``app.state.app_state``."""
    with Session(request.app.state.app_state.engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def get_settings(request: Request) -> Settings:
    """The settings ``create_app`` was built with, kept on ``app.state.settings``."""
    return request.app.state.settings


def get_engine(request: Request) -> Engine:
    """The engine startup put on ``app.state.app_state``."""
    return request.app.state.app_state.engine


SettingsDep = Annotated[Settings, Depends(get_settings)]
EngineDep = Annotated[Engine, Depends(get_engine)]
