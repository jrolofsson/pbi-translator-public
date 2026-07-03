"""No-follow file reads for untrusted local inputs."""
from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_FILE_READ_FLAGS = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | _NOFOLLOW


def _absolute_parts(path: Path) -> tuple[Path, list[str]]:
    raw_absolute = os.path.abspath(os.fspath(path))
    temp_alias = os.path.abspath(tempfile.gettempdir())
    real_temp = os.path.realpath(temp_alias)
    if real_temp != temp_alias and (
        raw_absolute == temp_alias or raw_absolute.startswith(temp_alias + os.sep)
    ):
        raw_absolute = real_temp + raw_absolute[len(temp_alias):]
    absolute = Path(raw_absolute)
    anchor = Path(absolute.anchor or os.sep)
    return anchor, [part for part in absolute.parts if part not in {absolute.anchor, os.sep}]


def _open_directory(path: Path) -> int:
    anchor, parts = _absolute_parts(path)
    fd = os.open(anchor, _DIR_FLAGS | _NOFOLLOW)
    try:
        for part in parts:
            next_fd = os.open(part, _DIR_FLAGS | _NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except Exception:
        os.close(fd)
        raise


def stat_regular_no_follow(path: Path) -> os.stat_result:
    """Return file stat after rejecting symlinks and non-regular files."""
    directory = _open_directory(path.parent)
    try:
        info = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Source file is not a regular file: {path}")
        return info
    finally:
        os.close(directory)


def read_text_no_follow(path: Path, *, encoding: str = "utf-8") -> str:
    """Read a regular file without following symlinks in the path or leaf."""
    directory = _open_directory(path.parent)
    try:
        info = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Source file is not a regular file: {path}")
        fd = os.open(path.name, _FILE_READ_FLAGS, dir_fd=directory)
        try:
            opened = os.fstat(fd)
            if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                raise ValueError(f"Source file changed while it was being opened: {path}")
            chunks: list[bytes] = []
            while True:
                chunk = os.read(fd, 1024 * 1024)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            os.close(fd)
        return b"".join(chunks).decode(encoding)
    finally:
        os.close(directory)
