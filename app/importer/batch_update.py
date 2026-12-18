"""Two-phase, additive EasyEDA updates. No batch write opens an existing file for writing."""
from __future__ import annotations

import json
import os
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from http.client import HTTPException
from pathlib import Path
from threading import Event

from app.importer.easyeda import (
    EasyPart, convert_footprint, convert_symbol, download_step, lookup,
    normalize_number, validate_name,
)
from app.importer.easyeda_importer import _properties
from app.library.inventory import LibraryInventory
from app.library.library_manager import LibraryManager
from app.library.supplements import FIELDS, missing
from app.models.component import ComponentRecord
from app.parsers.mod_file import FootprintFile
from app.parsers.sexp import SExpQuery
from app.parsers.sym_file import SymLibraryFile


@dataclass(frozen=True)
class Options:
    info: bool = True
    category: bool = True
    symbol: bool = True
    footprint: bool = True
    model: bool = True


@dataclass
class Plan:
    record: ComponentRecord
    part: EasyPart | None = None
    details: dict[str, str] = field(default_factory=dict)
    assets: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    error: str = ""

    @property
    def changes(self) -> list[str]:
        return [*self.details, *self.assets]


@dataclass
class Result:
    name: str
    added: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _needed(rec: ComponentRecord, options: Options):
    if options.info:
        for key in FIELDS:
            if missing(getattr(rec, key)):
                yield key
    if options.category and not rec.catalog:
        yield "catalog"
    if options.symbol and not rec.has_symbol:
        yield "symbol"
    if options.footprint and not rec.has_footprint:
        yield "footprint"
    if options.model and not rec.has_3d_model:
        yield "model"


def _make_plan(rec: ComponentRecord, part: EasyPart, options: Options) -> Plan:
    plan = Plan(rec, part)
    if part.number != normalize_number(rec.jlc_no):
        plan.error = "LCSC number mismatch"
        return plan
    available = {"symbol": part.has_symbol, "footprint": part.has_footprint,
                 "model": bool(part.model_uuid)}
    for key in _needed(rec, options):
        if key in available:
            if available[key]:
                plan.assets.append(key)
            else:
                plan.notes.append(f"No {key} returned")
        else:
            value = getattr(part, key)
            if not missing(value):
                plan.details[key] = value
    if "footprint" in plan.assets and rec.footprint_ref:
        if rec.footprint_ref.split(":")[-1] != rec.mpn:
            plan.notes.append("Existing symbol kept. Check its footprint reference in KiCad.")
    if "model" in plan.assets and rec.has_footprint:
        plan.notes.append("Existing footprint kept. Check STEP link and alignment in KiCad.")
    return plan


def preview(records: list[ComponentRecord], options: Options = Options(), *,
            stop=None, progress=None, fetch=partial(lookup, render_previews=False)) -> list[Plan]:
    """Deduplicate requests by normalized number and retain input ordering."""
    stop = stop or Event()
    plans = [Plan(r) for r in records]
    pending = {}
    for i, rec in enumerate(records):
        if not rec.jlc_no:
            plans[i].notes.append("No LCSC number")
            continue
        try:
            validate_name(rec.mpn)
            number = normalize_number(rec.jlc_no)
        except ValueError as exc:
            plans[i].error = str(exc)
            continue
        if not any(_needed(rec, options)):
            plans[i].notes.append("Complete")
            continue
        pending.setdefault(number, []).append(i)

    def search(number):
        if stop.is_set():
            return None
        try:
            part = fetch(number)
        except (ValueError, OSError, HTTPException):
            return None if stop.is_set() else fetch(number)
        if not part.cad and not stop.is_set():
            try:
                retry = fetch(number)
                if retry.cad:
                    return retry
            except (ValueError, OSError, HTTPException):
                pass  # The first response still has useful catalog fields.
        return part

    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {pool.submit(search, number): number for number in pending}
        for count, job in enumerate(as_completed(jobs), 1):
            number = jobs[job]
            if stop.is_set():
                for future in jobs:
                    future.cancel()
                break
            for i in pending[number]:
                try:
                    part = job.result()
                    plans[i] = _make_plan(records[i], part, options)
                except Exception as exc:
                    plans[i].error = str(exc) or "Lookup failed"
            if progress:
                progress(count, len(jobs), number)
    return plans


def _create(root: Path, path: Path, data: bytes) -> None:
    """Exclusive creation also protects against files arriving after the preview."""
    if not path.resolve().is_relative_to(root) or path.is_symlink():
        raise ValueError("Unsafe library path")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        try:
            stream.write(data)
            stream.flush()
        except Exception:
            # Only remove the file created by this invocation.
            if os.path.samestat(os.fstat(stream.fileno()), path.lstat()):
                path.unlink()
            raise


def _new_footprint(manager, rec, part, path):
    fp = convert_footprint(part, path)
    fp.rename(rec.mpn)
    model = manager.existing_model(rec.mpn)
    if model:
        ref = manager.build_model_ref(rec.mpn)
        fp.relink_model(ref.rsplit("/", 1)[0] + "/" + model.name)
    else:
        SExpQuery.remove_all(fp.node, "model")
    fp.save(path)
    FootprintFile.load(path)
    return path.read_bytes()


def _save_assets(manager, root, rec, plan, result, tmp, symbols, step_fetch):
    name, part = rec.mpn, plan.part
    if "model" in plan.assets and not manager.existing_model(name):
        try:
            try:
                data = step_fetch(part)
            except (OSError, ValueError, HTTPException):
                data = step_fetch(part)
            _create(root, manager.get_model_path(name), data)
            result.added.append("model")
        except Exception as exc:
            result.errors.append(f"STEP: {exc}")

    if "footprint" in plan.assets and not rec.has_footprint:
        try:
            data = _new_footprint(manager, rec, part, tmp / "new.kicad_mod")
            _create(root, manager.get_footprint_path(name), data)
            result.added.append("footprint")
        except Exception as exc:
            result.errors.append(f"Footprint: {exc}")

    if "symbol" in plan.assets and not rec.has_symbol:
        try:
            sym = convert_symbol(part, symbols.version)
            sym.rename(name)
            sym.set_footprint_ref(manager.library_name, name)
            _properties(sym, part)
            for key, prop in (("manufacturer", "MF"), ("package", "PACKAGE"),
                              ("datasheet", "Datasheet"), ("description", "Description")):
                if not missing(getattr(rec, key)):
                    sym.set_property(prop, getattr(rec, key))
            symbols.merge_symbol(sym)
        except Exception as exc:
            result.errors.append(f"Symbol: {exc}")


def apply_batch(manager: LibraryManager, plans: list[Plan], *, stop=None,
                progress=None, step_fetch=download_step) -> list[Result]:
    """Recheck the live library, add missing assets and publish one delta per batch."""
    stop = stop or Event()
    validate_name(manager.library_name)
    root = manager.library_root.resolve()
    if not root.is_dir():
        raise ValueError("Library directory is unavailable.")
    if not manager.updates_dir.resolve().is_relative_to(root):
        raise ValueError("Invalid updates directory.")
    records = LibraryInventory(manager).scan(read_cloud=True)
    current = {r.mpn: r for r in records}
    if manager.get_metadata().load_error:
        raise ValueError("Cannot safely read metadata.json")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
    symbols = SymLibraryFile.new_empty()
    details = []
    results = []
    processed = set()
    with tempfile.TemporaryDirectory(prefix="klm-batch-") as folder:
        tmp = Path(folder)
        for index, plan in enumerate(plans):
            if stop.is_set():
                break
            name = plan.record.mpn
            result = Result(name, notes=plan.notes.copy())
            results.append(result)
            if progress:
                progress(index, len(plans), name)
            if plan.error:
                result.errors.append(plan.error)
                continue
            if not plan.changes or not plan.part:
                continue
            try:
                validate_name(name)
                rec = current.get(name)
                if not rec or normalize_number(rec.jlc_no) != plan.part.number:
                    raise ValueError("Record or LCSC number changed. Preview again.")
                if name.casefold() in processed:
                    raise ValueError("Duplicate component name")
                processed.add(name.casefold())
                _save_assets(manager, root, rec, plan, result, tmp, symbols, step_fetch)
                additions = {k: v for k, v in plan.details.items()
                             if k in (*FIELDS, "catalog") and missing(getattr(rec, k))}
                if additions:
                    details.append(dict(mpn=name, number=plan.part.number, **additions))
            except Exception as exc:
                result.errors.append(str(exc))
        by_name = {r.name: r for r in results}
        if symbols.symbols():
            path = tmp / "symbols.kicad_sym"
            try:
                symbols.save(path)
                check = SymLibraryFile.load(path)
                manager.invalidate_cache()
                if any(manager.has_symbol(s.name) for s in check.symbols()):
                    raise ValueError("New symbols appeared during download. Preview again.")
                target = manager.updates_dir / f"EasyEDA-{stamp}.kicad_sym"
                _create(root, target, path.read_bytes())
                for s in check.symbols():
                    by_name[s.name].added.append("symbol")
            except Exception as exc:
                for s in symbols.symbols():
                    by_name[s.name].errors.append(f"Symbol library: {exc}")
        if details:
            try:
                data = json.dumps({"parts": details}, ensure_ascii=False, indent=2).encode()
                _create(root, manager.updates_dir / f"batch-{stamp}.json", data)
                for row in details:
                    by_name[row["mpn"]].added.extend(k for k in row if k not in ("mpn", "number"))
            except Exception as exc:
                for row in details:
                    by_name[row["mpn"]].errors.append(f"Information: {exc}")
    manager.invalidate_cache()
    if progress:
        progress(len(results), len(plans), "Finished")
    return results
