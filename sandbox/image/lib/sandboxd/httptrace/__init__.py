"""The recorder of the HTTP requests that leave the container."""

from .configuration import Config
from .service import main

__all__ = ["Config", "main"]
