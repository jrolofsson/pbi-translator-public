"""Bounded, deterministic TMDL discovery that rejects symlink inputs."""
from __future__ import annotations

import os
from pathlib import Path

from .limits import Limits
from .safe_io import stat_regular_no_follow


def find_tmdl_files(root: Path, limits: Limits | None = None) -> list[Path]:
    limits = limits or Limits()
    limits.validate()
    if root.is_symlink():
        raise ValueError(f"Symlinked source directory is not allowed: {root}")
    results: list[Path] = []
    total = 0
    for current, directories, filenames in os.walk(root, followlinks=False):
        current_path = Path(current)
        safe_directories: list[str] = []
        for directory in sorted(directories):
            path = current_path / directory
            if directory.lower() == "cultures":
                continue
            if path.is_symlink():
                raise ValueError(f"Symlinked source directory is not allowed: {path}")
            safe_directories.append(directory)
        directories[:] = safe_directories
        for filename in sorted(filenames):
            if not filename.lower().endswith(".tmdl"):
                continue
            path = current_path / filename
            if path.is_symlink():
                raise ValueError(f"Symlinked source file is not allowed: {path}")
            size = stat_regular_no_follow(path).st_size
            if size > limits.max_tmdl_file_bytes:
                raise ValueError(f"TMDL file exceeds {limits.max_tmdl_file_bytes} bytes: {path}")
            total += size
            if total > limits.max_tmdl_total_bytes:
                raise ValueError(
                    f"Aggregate TMDL input exceeds {limits.max_tmdl_total_bytes} bytes."
                )
            results.append(path)
            if len(results) > limits.max_tmdl_files:
                raise ValueError(f"TMDL file count exceeds {limits.max_tmdl_files}.")
    return sorted(results)
