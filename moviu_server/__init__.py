"""Local ESC/POS printing server package."""

from .config import AppConfig, load_config, save_config

__all__ = [
    "AppConfig",
    "load_config",
    "save_config",
    "create_api",
]


def __getattr__(name: str):
    # The Windows queue helper only needs the spooler. Loading FastAPI and
    # the document renderers for every poll would make it expensive to start.
    if name == "create_api":
        from .server import create_api

        return create_api
    raise AttributeError(name)
