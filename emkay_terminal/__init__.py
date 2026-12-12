"""Emkay Terminal – a shell into the Emkay (or any OpenVoiceOS) that's running.

    from emkay_terminal import Session
    s = Session(write=print_to_terminal)
    s.start()
    s.feed(keys_from_terminal)
"""
from importlib import metadata

try:   # the version lives in pyproject.toml only
    __version__ = metadata.version("emkay-terminal")
except metadata.PackageNotFoundError:
    __version__ = "dev"

from .session import Session  # noqa: E402

__all__ = ["Session", "__version__"]
