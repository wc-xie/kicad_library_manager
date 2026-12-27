"""Backed-up, add-only writes to the registered symbol library."""
from __future__ import annotations

import copy
import os
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

from app.parsers.sexp import SExpQuery as Q
from app.parsers.sym_file import SymLibraryFile


@contextmanager
def _locked(manager):
    root = manager.library_root.resolve()
    target = manager.sym_lib_path
    if not root.is_dir() or target.is_symlink() or not target.resolve().is_relative_to(root):
        raise ValueError("Invalid primary symbol library path.")
    lock = root / ".klm-symbol-write.lock"
    with lock.open("x") as stream:
        stream.write("Symbol write in progress.\n")
    try:
        yield
    finally:
        lock.unlink()


def backup_symbols(manager, paths):
    folder = manager.library_root / "backups" / ("symbols-" + uuid.uuid4().hex)
    if not folder.resolve().is_relative_to(manager.library_root.resolve()):
        raise ValueError("Invalid backup path.")
    folder.mkdir(parents=True)
    for path, data in paths.items():
        if path.is_symlink():
            raise ValueError("Symbol files must not be symlinks.")
        with (folder / path.name).open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    return folder


def _write(manager, symbols, version, snapshots):
    target = manager.sym_lib_path
    previous = snapshots.get(target)
    library = SymLibraryFile.load(target) if previous is not None else SymLibraryFile.new_empty()
    existing = {str(s.name).casefold() for s in library.symbols()}
    incoming = set()
    for sym in symbols:
        key = str(sym.name).casefold()
        if key in existing or key in incoming:
            raise ValueError(f"Symbol already exists: {sym.name}")
        incoming.add(key)
    if not incoming:
        return None
    originals = copy.deepcopy([s.node for s in library.symbols()])
    for sym in symbols:
        library.merge_symbol(copy.deepcopy(sym))
    # Newer incoming syntax requires a corresponding library version.
    Q.find_first(library._lib_node, "version")[1] = str(max(library.version, version))
    backup = backup_symbols(manager, snapshots)
    with tempfile.TemporaryDirectory(prefix=".klm-symbols-", dir=manager.library_root) as folder:
        stage = Path(folder) / target.name
        library.save(stage)
        checked = SymLibraryFile.load(stage)
        assert [s.node for s in checked.symbols()][:len(originals)] == originals
        if target.exists():
            os.chmod(stage, target.stat().st_mode & 0o777)
        with stage.open("rb+") as stream:
            os.fsync(stream.fileno())
        for path, data in snapshots.items():
            if path.is_symlink() or path.read_bytes() != data:
                raise ValueError("Symbol library changed. Retry after refreshing.")
        if previous is None:
            # A hard link publishes an absent destination exclusively and atomically.
            os.link(stage, target)
        else:
            os.replace(stage, target)
    manager.invalidate_cache()
    return backup


def append_symbols(manager, library):
    """Append a staged library. Preserve every existing definition."""
    with _locked(manager):
        manager.invalidate_cache()
        if any(manager.has_symbol(s.name) for s in library.symbols()):
            raise ValueError("Symbol appeared during import. Preview again.")
        snapshots = {manager.sym_lib_path: manager.sym_lib_path.read_bytes()} if manager.sym_lib_path.exists() else {}
        return _write(manager, library.symbols(), library.version, snapshots)


def consolidate(manager):
    """Merge legacy deltas once, then retain them as .merged archives."""
    with _locked(manager):
        manager.invalidate_cache()
        primary = manager.get_sym_library()
        snapshots = {manager.sym_lib_path: manager.sym_lib_path.read_bytes()} if manager.sym_lib_path.exists() else {}
        candidates, added, duplicates = {}, [], []
        version = primary.version
        for library in manager.supplements():
            path = library.source_path
            if path.is_symlink() or not path.resolve().is_relative_to(manager.library_root.resolve()):
                raise ValueError("Invalid supplemental symbol library path.")
            snapshots[path] = path.read_bytes()
            version = max(version, library.version)
            for sym in library.symbols():
                key = str(sym.name).casefold()
                old = primary.get_symbol(sym.name)
                if old:
                    if old.node != sym.node:
                        raise ValueError(f"Conflicting symbol: {sym.name}. Existing definitions were kept.")
                    duplicates.append(str(sym.name))
                    continue
                if any(str(s.name).casefold() == key for s in primary.symbols()):
                    raise ValueError(f"Symbol capitalization conflict: {sym.name}")
                if key in candidates:
                    if candidates[key].node != sym.node:
                        raise ValueError(f"Conflicting supplemental symbol: {sym.name}")
                else:
                    candidates[key] = sym
                    added.append(str(sym.name))
        sources = [p for p in snapshots if p != manager.sym_lib_path]
        for path in sources:
            if path.with_suffix(path.suffix + ".merged").exists():
                raise ValueError("A legacy archive already exists. Review it before merging.")
        backup = _write(manager, list(candidates.values()), version, snapshots)
        if sources and backup is None:
            backup = backup_symbols(manager, snapshots)
        for path in sources:
            if path.read_bytes() != snapshots[path]:
                raise ValueError("A supplemental library changed. Refresh and retry.")
            path.rename(path.with_suffix(path.suffix + ".merged"))
        manager.invalidate_cache()
        return added, backup, duplicates
