"""Local file protocol shared by ww_server and the host-side wwctl client."""
import json
import os
import re
import time
import uuid

from .paths import ensure

DIRECTORY = ensure("control")
_ID = re.compile(r"^[0-9a-f]{32}$")
MAX_REQUEST_BYTES = 16384


def ensure_directory():
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    return DIRECTORY


def request_path(request_id):
    if not _ID.fullmatch(request_id):
        raise ValueError("Invalid request ID.")
    return DIRECTORY / (request_id + ".request.json")


def response_path(request_id):
    if not _ID.fullmatch(request_id):
        raise ValueError("Invalid request ID.")
    return DIRECTORY / (request_id + ".response.json")


def write_json(path, value):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, allow_nan=False)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def request(operation, arguments, timeout=10):
    ensure_directory()
    request_id = uuid.uuid4().hex
    target = request_path(request_id)
    response = response_path(request_id)
    write_json(target, dict(operation=operation, arguments=arguments, expires=time.time() + timeout))
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            if response.exists():
                return json.loads(response.read_text(encoding="utf-8"))
            time.sleep(0.02)
        raise TimeoutError("Cemu did not respond; enable ww_server.py and run emulation.")
    finally:
        target.unlink(missing_ok=True)
        response.unlink(missing_ok=True)
