"""Planning, conservative semantic merge, and race-safe atomic transactions.

@decision DEC-PR-008
@title Directory-descriptor anchored output transaction
@status accepted
@rationale All traversal and mutation is anchored to O_DIRECTORY/O_NOFOLLOW file
           descriptors. Directory identity is rechecked through commit, so an
           ancestor or destination-directory swap cannot redirect writes.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import secrets
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .dictionary import GlobalDictionary
from .emitter import emit_culture
from .limits import Limits
from .models import Coverage, GenerationPlan, ModelInventory, PlannedFile
from .tmdl import (
    culture_declaration_keyword,
    decode_name,
    decode_value,
    encode_name,
    encode_property,
    validate_generated,
)

_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_FILE_READ_FLAGS = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | _NOFOLLOW
_FILE_WRITE_FLAGS = (
    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_CLOEXEC", 0) | _NOFOLLOW
)


class OutputSafetyError(ValueError):
    """An output path could not be accessed without violating safety rules."""


@dataclass
class _Node:
    kind: str
    name: str
    indent: int
    properties: dict[str, str] = field(default_factory=dict)
    children: list["_Node"] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str]:
        return self.kind, self.name


@dataclass
class _DirectoryHandle:
    path: Path
    fd: int
    device: int
    inode: int

    def verify_identity(self) -> None:
        check_fd = _open_directory(self.path, create=False)
        try:
            check = os.fstat(check_fd)
            if (check.st_dev, check.st_ino) != (self.device, self.inode):
                raise ValueError(f"Output directory identity changed during commit: {self.path}")
        finally:
            os.close(check_fd)
        held = os.fstat(self.fd)
        if (held.st_dev, held.st_ino) != (self.device, self.inode):
            raise ValueError(f"Output directory handle changed during commit: {self.path}")


@dataclass
class _Prepared:
    item: PlannedFile
    directory: _DirectoryHandle
    temp_name: str
    backup_name: Optional[str] = None
    destination_existed: bool = False
    replaced: bool = False


def _absolute_parts(path: Path) -> tuple[Path, list[str]]:
    raw_absolute = os.path.abspath(os.fspath(path))
    # macOS exposes its per-user temporary directory through the stable /var
    # system alias. Canonicalize only that OS-owned alias; arbitrary caller
    # symlink ancestors remain visible and are rejected component-by-component.
    temp_alias = os.path.abspath(tempfile.gettempdir())
    real_temp = os.path.realpath(temp_alias)
    if real_temp != temp_alias and (
        raw_absolute == temp_alias or raw_absolute.startswith(temp_alias + os.sep)
    ):
        raw_absolute = real_temp + raw_absolute[len(temp_alias):]
    absolute = Path(raw_absolute)
    anchor = Path(absolute.anchor or os.sep)
    return anchor, [part for part in absolute.parts if part not in {absolute.anchor, os.sep}]


def _open_directory(path: Path, *, create: bool) -> int:
    """Open *path* component-by-component without following any symlink."""
    anchor, parts = _absolute_parts(path)
    fd = os.open(anchor, _DIR_FLAGS | _NOFOLLOW)
    try:
        for part in parts:
            try:
                next_fd = os.open(part, _DIR_FLAGS | _NOFOLLOW, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(part, mode=0o755, dir_fd=fd)
                next_fd = os.open(part, _DIR_FLAGS | _NOFOLLOW, dir_fd=fd)
            except OSError as exc:
                raise OutputSafetyError(
                    f"Output directory is unsafe; ancestor is a symlink or non-directory "
                    f"for {path}: {part}"
                ) from exc
            os.close(fd)
            fd = next_fd
        return fd
    except Exception:
        os.close(fd)
        raise


def _directory_handle(path: Path, *, create: bool) -> _DirectoryHandle:
    fd = _open_directory(path, create=create)
    info = os.fstat(fd)
    return _DirectoryHandle(
        path=Path(os.path.abspath(path)),
        fd=fd,
        device=info.st_dev,
        inode=info.st_ino,
    )


def _secure_read(path: Path) -> tuple[Optional[str], Optional[str]]:
    """Read a regular file through a no-follow parent descriptor."""
    try:
        directory = _directory_handle(path.parent, create=False)
    except FileNotFoundError:
        return None, None
    try:
        try:
            info = os.stat(path.name, dir_fd=directory.fd, follow_symlinks=False)
        except FileNotFoundError:
            return None, None
        if not stat.S_ISREG(info.st_mode):
            raise OutputSafetyError(f"Destination is not a regular file: {path}")
        fd = os.open(path.name, _FILE_READ_FLAGS, dir_fd=directory.fd)
        try:
            opened = os.fstat(fd)
            if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                raise OutputSafetyError(f"Destination changed while it was being opened: {path}")
            chunks: list[bytes] = []
            while True:
                chunk = os.read(fd, 1024 * 1024)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            os.close(fd)
        data = b"".join(chunks)
        return data.decode("utf-8"), hashlib.sha256(data).hexdigest()
    finally:
        os.close(directory.fd)


def _parse_document(text: str, culture: str) -> list[_Node]:
    validate_generated(text, culture)
    roots: list[_Node] = []
    stack: list[_Node] = []
    for line in text.splitlines()[2:]:
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip("\t"))
        stripped = line.strip()
        if ":" in stripped and stripped.split(":", 1)[0] in {
            "caption", "description", "displayFolder"
        }:
            name, raw = stripped.split(":", 1)
            stack[-1].properties[name] = decode_value(
                raw, always_quote=name == "caption"
            )
            continue
        kind, raw_name = stripped.split(None, 1)
        node = _Node(kind=kind, name=decode_name(raw_name), indent=indent)
        while stack and stack[-1].indent >= indent:
            stack.pop()
        if stack:
            stack[-1].children.append(node)
        else:
            roots.append(node)
        stack.append(node)
    return roots


def _merge_node(generated: _Node, existing: _Node, *, existing_wins: bool) -> int:
    preserved = 0
    if existing_wins:
        for name, value in existing.properties.items():
            if generated.properties.get(name) != value:
                preserved += 1
            generated.properties[name] = value
    existing_children = {child.key: child for child in existing.children}
    generated_keys: set[tuple[str, str]] = set()
    for child in generated.children:
        generated_keys.add(child.key)
        old = existing_children.get(child.key)
        if old:
            preserved += _merge_node(child, old, existing_wins=existing_wins)
    for child in existing.children:
        if child.key not in generated_keys:
            generated.children.append(child)
            preserved += sum(1 for _ in _iter_properties(child))
    return preserved


def _iter_properties(node: _Node):
    yield from node.properties.items()
    for child in node.children:
        yield from _iter_properties(child)


def _has_translations(node: _Node) -> bool:
    """Keep only ancestors that lead to nonempty TOM translations."""
    return any(node.properties.values()) or any(_has_translations(child) for child in node.children)


def _render_node(node: _Node, lines: list[str]) -> None:
    if not any(node.properties.values()) and not any(_has_translations(c) for c in node.children):
        return
    prefix = "\t" * node.indent
    lines.append(f"{prefix}{node.kind} {encode_name(node.name)}")
    for name in ("caption", "description", "displayFolder"):
        if name in node.properties and node.properties[name] != "":
            property_prefix = "\t" * (node.indent + 1)
            lines.append(
                f"{property_prefix}{name}: "
                f"{encode_property(node.kind, node.name, name, node.properties[name])}"
            )
    if node.properties:
        lines.append("")
    for child in node.children:
        _render_node(child, lines)


def _render_document(
    roots: list[_Node], culture: str, *, declaration_keyword: str = "culture"
) -> str:
    lines = [f"{declaration_keyword} {culture}", "\ttranslations"]
    for root in roots:
        _render_node(root, lines)
    lines = [line for line in lines if line]
    if len(lines) == 2:
        lines = lines[:1]
    result = "\n".join(lines) + "\n\n"
    validate_generated(result, culture)
    return result


def _merge_existing(
    generated: str, existing: str, culture: str, *, existing_wins: bool
) -> tuple[str, int]:
    new_roots = _parse_document(generated, culture)
    old_roots = _parse_document(existing, culture)
    declaration_keyword = culture_declaration_keyword(existing, culture)
    old_by_key = {node.key: node for node in old_roots}
    new_keys: set[tuple[str, str]] = set()
    preserved = 0
    for node in new_roots:
        new_keys.add(node.key)
        old = old_by_key.get(node.key)
        if old:
            preserved += _merge_node(node, old, existing_wins=existing_wins)
    for node in old_roots:
        if node.key not in new_keys:
            new_roots.append(node)
            preserved += sum(1 for _ in _iter_properties(node))
    return _render_document(
        new_roots, culture, declaration_keyword=declaration_keyword
    ), preserved


def _planned_file(
    destination: Path,
    content: str,
    *,
    culture: Optional[str],
    artifact_type: str,
    action_override: Optional[str] = None,
) -> PlannedFile:
    existing, digest = _secure_read(destination)
    before = existing or ""
    action = action_override or ("replace" if existing is not None else "create")
    diff = "".join(difflib.unified_diff(
        before.splitlines(keepends=True), content.splitlines(keepends=True),
        fromfile=str(destination) if existing is not None else "/dev/null",
        tofile=str(destination), lineterm="\n",
    ))
    return PlannedFile(
        culture=culture,
        destination=destination,
        content=content,
        action=action,
        diff=diff,
        artifact_type=artifact_type,
        expected_digest=digest,
    )


def build_generation_plan(
    inventory: ModelInventory,
    output_dir: Path,
    cultures: list[str],
    *,
    dictionary: GlobalDictionary | None = None,
    dictionary_only: bool = False,
    preserve_technical_names: bool = False,
    replace_existing: bool = False,
    force_replace_file: bool = False,
    limits: Limits | None = None,
) -> GenerationPlan:
    limits = limits or Limits()
    files: list[PlannedFile] = []
    coverage_map: dict[str, Coverage] = {}
    for culture in cultures:
        coverage = Coverage(culture)
        content = emit_culture(
            inventory, culture, dictionary, dictionary_only, coverage,
            preserve_technical_names,
        )
        if dictionary:
            coverage.metadata = [
                {
                    "source": metadata.source,
                    "row": metadata.row,
                    "domain": metadata.domain,
                    "owner": metadata.owner,
                    "description": metadata.description,
                    "is_master_data": metadata.is_master_data,
                }
                for (_, entry_culture), items in sorted(dictionary.provenance.items())
                if entry_culture == culture
                for metadata in items
            ]
        destination = output_dir / "cultures" / f"{culture}.tmdl"
        existing, _ = _secure_read(destination)
        action = "create"
        if existing is not None:
            action = "replace" if force_replace_file else "merge"
            if not force_replace_file:
                content, preserved = _merge_existing(
                    content, existing, culture, existing_wins=not replace_existing
                )
                if preserved:
                    coverage.counts["preserved_existing"] = preserved
        validate_generated(content, culture)
        if len(content.encode("utf-8")) > limits.max_generated_bytes:
            raise ValueError(
                f"Generated {culture} document exceeds {limits.max_generated_bytes} bytes."
            )
        files.append(_planned_file(
            destination, content, culture=culture, artifact_type="culture",
            action_override=action,
        ))
        coverage_map[culture] = coverage
    return GenerationPlan(files=files, coverage=coverage_map)


def add_text_artifact(plan: GenerationPlan, destination: Path, content: str) -> None:
    """Add a non-culture report to the same prevalidated output transaction."""
    plan.files.append(_planned_file(
        destination, content, culture=None, artifact_type="text"
    ))


def _current_digest(directory: _DirectoryHandle, name: str) -> Optional[str]:
    try:
        info = os.stat(name, dir_fd=directory.fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Destination is not a regular file: {directory.path / name}")
    fd = os.open(name, _FILE_READ_FLAGS, dir_fd=directory.fd)
    try:
        opened = os.fstat(fd)
        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            raise ValueError(f"Destination changed while being verified: {directory.path / name}")
        digest = hashlib.sha256()
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
        return digest.hexdigest()
    finally:
        os.close(fd)


def _new_name(prefix: str, suffix: str) -> str:
    return f".{prefix}.{secrets.token_hex(12)}{suffix}"


def _write_temp(directory: _DirectoryHandle, item: PlannedFile) -> str:
    name = _new_name(item.destination.name, ".tmp")
    fd = os.open(name, _FILE_WRITE_FLAGS, 0o644, dir_fd=directory.fd)
    try:
        data = item.content.encode("utf-8")
        offset = 0
        while offset < len(data):
            offset += os.write(fd, data[offset:])
        os.fsync(fd)
    finally:
        os.close(fd)
    return name


def _copy_to_backup(directory: _DirectoryHandle, source_name: str) -> str:
    backup_name = _new_name(source_name, ".rollback")
    source_fd = os.open(source_name, _FILE_READ_FLAGS, dir_fd=directory.fd)
    backup_fd = os.open(backup_name, _FILE_WRITE_FLAGS, 0o600, dir_fd=directory.fd)
    try:
        while True:
            chunk = os.read(source_fd, 1024 * 1024)
            if not chunk:
                break
            offset = 0
            while offset < len(chunk):
                offset += os.write(backup_fd, chunk[offset:])
        os.fsync(backup_fd)
    finally:
        os.close(source_fd)
        os.close(backup_fd)
    return backup_name


def _replace(directory: _DirectoryHandle, source: str, destination: str) -> None:
    os.replace(
        source, destination, src_dir_fd=directory.fd, dst_dir_fd=directory.fd
    )


def commit_generation_plan(plan: GenerationPlan) -> None:
    """Commit every culture and report as one rollback-capable transaction."""
    if not plan.files:
        return
    handles: dict[Path, _DirectoryHandle] = {}
    prepared: list[_Prepared] = []
    try:
        for item in plan.files:
            key = Path(os.path.abspath(item.destination.parent))
            directory = handles.get(key)
            if directory is None:
                directory = _directory_handle(key, create=True)
                handles[key] = directory
            directory.verify_identity()
            if item.artifact_type == "culture":
                if item.culture is None:
                    raise ValueError("Culture artifact is missing its culture identifier.")
                validate_generated(item.content, item.culture)
            actual_digest = _current_digest(directory, item.destination.name)
            if actual_digest != item.expected_digest:
                raise ValueError(f"Destination changed after planning: {item.destination}")
            prepared.append(_Prepared(
                item=item,
                directory=directory,
                temp_name=_write_temp(directory, item),
                destination_existed=actual_digest is not None,
            ))

        for entry in prepared:
            entry.directory.verify_identity()
            if entry.destination_existed:
                entry.backup_name = _copy_to_backup(
                    entry.directory, entry.item.destination.name
                )

        for entry in prepared:
            entry.directory.verify_identity()
            current_digest = _current_digest(
                entry.directory,
                entry.item.destination.name,
            )
            if current_digest != entry.item.expected_digest:
                raise ValueError(f"Destination changed during commit: {entry.item.destination}")
            _replace(entry.directory, entry.temp_name, entry.item.destination.name)
            entry.replaced = True

        for directory in handles.values():
            directory.verify_identity()
            os.fsync(directory.fd)
    except Exception:
        for entry in reversed(prepared):
            if not entry.replaced:
                continue
            if entry.backup_name:
                _replace(entry.directory, entry.backup_name, entry.item.destination.name)
                entry.backup_name = None
            else:
                try:
                    os.unlink(entry.item.destination.name, dir_fd=entry.directory.fd)
                except FileNotFoundError:
                    pass
        for directory in handles.values():
            try:
                os.fsync(directory.fd)
            except OSError:
                pass
        raise
    finally:
        for entry in prepared:
            for name in (entry.temp_name, entry.backup_name):
                if not name:
                    continue
                try:
                    os.unlink(name, dir_fd=entry.directory.fd)
                except FileNotFoundError:
                    pass
        for directory in handles.values():
            os.close(directory.fd)


def coverage_json(plan: GenerationPlan) -> str:
    payload = {
        culture: {
            "counts": coverage.counts,
            "by_kind_property": coverage.by_kind_property,
            "percent": round(coverage.percent, 2),
            "metadata": coverage.metadata,
        }
        for culture, coverage in sorted(plan.coverage.items())
    }
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
