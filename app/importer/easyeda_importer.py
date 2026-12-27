"""Selective EasyEDA updates, staged alongside the library before replacement."""
from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.importer.easyeda import (
    EasyPart, convert_footprint, convert_symbol, download_step, validate_name,
)
from app.library.library_manager import LibraryManager
from app.library.symbol_store import backup_symbols
from app.parsers.mod_file import FootprintFile
from app.parsers.sexp import SExpQuery
from app.parsers.sym_file import SymbolDefinition, SymLibraryFile


@dataclass(frozen=True)
class ImportChoices:
    info: bool = True
    symbol: bool = False
    footprint: bool = False
    model: bool = False
    link_model: bool = False
    overwrite: bool = False


def _properties(sym: SymbolDefinition, part: EasyPart) -> None:
    # Respect existing keys used by SnapEDA, Ultra Librarian and the editor.
    fields = (
        (("MF", "Manufacturer", "MANUFACTURER"), part.manufacturer),
        (("PACKAGE", "Package"), part.package),
        (("Description", "DESCRIPTION", "ki_description"), part.description),
        (("Datasheet",), part.datasheet),
        (("LCSC", "LCSC Part"), part.number),
        (("MPN",), part.mpn),
    )
    for aliases, value in fields:
        if value:
            existing = [key for key in aliases if sym.get_property(key) is not None]
            for key in existing or aliases[:1]:
                sym.set_property(key, value)
    if sym.get_property("LCSC") is None:
        sym.set_property("LCSC", part.number)


def _stamp(path: Path):
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return st.st_ino, st.st_mtime_ns, st.st_size


def _commit(files: dict[Path, Path], stamps: dict) -> None:
    """Use same-volume replacements. Restore previous bytes on a partial failure."""
    backups = {}
    for dest, staged in files.items():
        if dest.exists():
            backup = staged.with_suffix(".original")
            shutil.copy2(dest, backup)
            backups[dest] = backup

    changed = []
    try:
        for dest, staged in files.items():
            if _stamp(dest) != stamps[dest]:
                raise RuntimeError(f"{dest.name} changed during import. Refresh the library and retry.")
            os.replace(staged, dest)
            changed.append(dest)
    except Exception:
        for dest in reversed(changed):
            if dest in backups:
                os.replace(backups[dest], dest)
            else:
                dest.unlink()
        raise


def import_part(manager: LibraryManager, part: EasyPart, name: str,
                choices: ImportChoices, api=None) -> str:
    validate_name(name)
    validate_name(manager.library_name)
    if not any((choices.info, choices.symbol, choices.footprint, choices.model)):
        raise ValueError("Choose information or at least one file.")
    if choices.link_model and (not choices.model or choices.footprint):
        raise ValueError("Linking an existing footprint requires a standalone STEP download.")

    manager.invalidate_cache()
    library = manager.symbol_owner(name)
    sym_path, meta_path = library.source_path, manager.metadata_path
    fp_path, step_path = manager.get_footprint_path(name), manager.get_model_path(name)
    paths = [sym_path, meta_path, fp_path, step_path]
    root = manager.library_root.resolve()
    if any(p.is_symlink() or not p.resolve().is_relative_to(root) for p in paths):
        raise ValueError("The selected files must be inside the library folder.")
    stamps = {path: _stamp(path) for path in paths}
    old = library.get_symbol(name)
    if old is None and any(s.name.casefold() == name.casefold() for s in library.symbols()):
        raise ValueError("A symbol with different capitalization already exists. Use its exact name.")
    exists = old is not None or fp_path.exists() or step_path.exists()
    if not choices.overwrite and (
        (old and choices.symbol) or (fp_path.exists() and choices.footprint)
        or (step_path.exists() and choices.model) or choices.link_model
    ):
        raise FileExistsError("Confirm replacement of existing files first.")
    if not exists and not (choices.symbol or choices.footprint or choices.model):
        raise ValueError("Choose a file to create a new component.")
    if choices.link_model and not fp_path.exists():
        raise ValueError("No local footprint to link.")

    metadata = manager.get_metadata(reload=True)
    if metadata.load_error:
        raise ValueError(f"Cannot read {meta_path.name}. {metadata.load_error}")
    entry = metadata.components.setdefault(name, {})
    previous = entry.get("easyeda", {})
    number = old.jlc_no() if old else previous.get("number")
    if number and number.upper() != part.number and not (choices.info and choices.overwrite):
        raise ValueError(f"This component is linked to {number}. Confirm a change of LCSC number first.")

    step = download_step(part, api) if choices.model else None
    manager.ensure_structure()
    try:
        with tempfile.TemporaryDirectory(dir=root, prefix=".easyeda-") as folder:
            tmp = Path(folder)
            files = {}
            if step:
                files[step_path] = tmp / "model.step"
                files[step_path].write_bytes(step)
            if choices.footprint or choices.link_model:
                stage = tmp / "part.kicad_mod"
                if choices.footprint:
                    fp = convert_footprint(part, stage)
                    fp.rename(name)
                    if step or step_path.exists():
                        fp.relink_model(manager.build_model_ref(name))
                    else:
                        SExpQuery.remove_all(fp.node, "model")
                else:
                    fp = FootprintFile.load(fp_path)
                    if not fp.get_model_path():
                        # Recover the original transform for a previously unlinked download.
                        converted = convert_footprint(part, tmp / "placement.kicad_mod")
                        model = SExpQuery.get_model_node(converted.node)
                        if model:
                            fp.node.append(model)
                    fp.relink_model(manager.build_model_ref(name))
                fp.save(stage)
                FootprintFile.load(stage)
                files[fp_path] = stage

            if choices.symbol:
                sym = convert_symbol(part, library.version)
                sym.rename(name)
                sym.set_footprint_ref(manager.library_name, name)
                if old:
                    # Preserve custom BOM fields when replacing symbol geometry.
                    for prop in SExpQuery.find_all(old.node, "property"):
                        if prop[1] not in ("Reference", "Value", "Footprint"):
                            sym.node.append(prop)
                library.merge_symbol(sym, overwrite=choices.overwrite)
            else:
                sym = old
            if sym and (choices.symbol or choices.info):
                if choices.info or not old:
                    _properties(sym, part)
                stage = tmp / "library.kicad_sym"
                library.save(stage)
                if not SymLibraryFile.load(stage).has_symbol(name):
                    raise ValueError("The staged symbol could not be read back.")
                files[sym_path] = stage

            # A symbol remains authoritative for editable values. Keep a fallback
            # for standalone files so a later lookup can find them by number.
            info = {"number": part.number}
            if not sym:
                info.update(previous)
                if choices.info or not previous:
                    for key in ("number", "manufacturer", "package", "description", "datasheet"):
                        value = getattr(part, key)
                        if value:
                            info[key] = value
            if previous != info:
                entry["easyeda"] = info
                files[meta_path] = tmp / "metadata.json"
                metadata.save(files[meta_path])
            if sym_path in files and sym_path == manager.sym_lib_path and sym_path.exists():
                backup_symbols(manager, {sym_path: sym_path.read_bytes()})
            _commit(files, stamps)
    finally:
        manager.invalidate_cache()

    done = [label for flag, label in (
        (choices.info, "information"), (choices.symbol, "symbol"),
        (choices.footprint, "footprint"), (choices.model, "STEP"),
        (choices.link_model, "model link"),
    ) if flag]
    return f"Saved {name} ({part.number}) · " + ", ".join(done)
