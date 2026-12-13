"""Writable host locations for optional WWHD script artifacts."""
import os
from pathlib import Path
import tempfile


def data_directory():
    """Return a common writable location for Cemu and the host-side wwctl tool.

    Bundled scripts live inside the application package, which must be treated as
    read-only. `CEMU_WW_DATA_DIR` can select a durable location explicitly.
    """
    configured = os.environ.get("CEMU_WW_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    try:
        identity = str(os.getuid())
    except AttributeError:
        identity = os.environ.get("USERNAME") or os.environ.get("USER") or "default"
    return Path(tempfile.gettempdir()) / ("cemu-wwhd-scripting-" + identity)


def ensure(name):
    path = data_directory() / name
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    return path
