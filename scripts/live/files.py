"""Small atomic writes for private settings, context and derived exports."""

import json
import os
import tempfile
from pathlib import Path


def write_private(path: Path, text: str | bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".pending-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(text.encode("utf-8") if isinstance(text, str) else text)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def write_json(path: Path, data: object) -> None:
    write_private(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
