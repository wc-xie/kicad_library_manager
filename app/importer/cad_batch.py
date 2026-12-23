"""Match and add CAD assets without replacing or appending to any existing library file."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Event

from app.importer.batch_update import Result, _create
from app.importer.cad import Asset, KINDS, catalog, pads_of, pins_of, stage_easy, stage_file
from app.importer.easyeda import normalize_number, validate_name
from app.library.inventory import LibraryInventory
from app.library.supplements import missing
from app.models.component import ComponentRecord
from app.parsers.mod_file import FootprintFile
from app.parsers.sexp import SExpQuery as Q, SExpParser
from app.parsers.sym_file import SymLibraryFile


def needs(rec):
    return [k for k, exists in zip(KINDS, (rec.has_symbol, rec.has_footprint, rec.has_3d_model))
            if not exists]


def exact(term, rows):
    """Never merge MPNs by dropping suffixes or punctuation."""
    return [r for r in rows if r.mpn.casefold() == term.casefold()]


def package_code(value):
    if missing(value):
        return ""
    return re.sub("[^A-Z0-9]", "", value.upper())


@dataclass
class Match:
    target: str
    options: dict[str, list[Asset]] = field(default_factory=lambda: {k: [] for k in KINDS})
    picks: dict[str, Asset] = field(default_factory=dict)
    checked: bool = False
    review: str = ""
    error: str = ""
    status: str = ""
    existing: bool = False
    number: str = ""

    def include(self, assets):
        for asset in assets:
            choices = self.options[asset.kind]
            if not any(a.digest == asset.digest for a in choices):
                choices.append(asset)

    def prepare(self, rows, auto_new=False):
        matches = exact(self.target, rows)
        rec = matches[0] if matches else ComponentRecord(self.target)
        self.target = rec.mpn
        self.existing = bool(matches)
        self.number = rec.jlc_no
        self.picks = {k: self.options[k][0] for k in needs(rec) if len(self.options[k]) == 1}
        self.status = ""
        self.evaluate(rec)
        self.checked = bool(self.picks and (matches or auto_new) and not self.error
                            and not any(w in self.review for w in ("differs", "Choose")))

    def evaluate(self, rec):
        self.error = self.review = ""
        try:
            validate_name(self.target)
        except ValueError as exc:
            self.error = str(exc)
            return
        warnings = []
        for kind in needs(rec):
            if len(self.options[kind]) > 1 and kind not in self.picks:
                warnings.append(f"Choose {KINDS[kind]}")
        sym, fp = self.picks.get("symbol"), self.picks.get("footprint")
        if sym and fp and sym.pins and fp.pins and sym.pins != fp.pins:
            self.error = "Pin / pad numbers differ"
        for asset in self.picks.values():
            if asset.mpn and asset.mpn.casefold() != self.target.casefold():
                warnings.append("MPN differs")
            if asset.number and rec.jlc_no and asset.number.upper() != rec.jlc_no.upper():
                self.error = "LCSC numbers differ"
        if sym and package_code(rec.package) and package_code(sym.package):
            if package_code(rec.package) != package_code(sym.package):
                warnings.append("Package differs")
        if "model" in self.picks and rec.has_footprint:
            warnings.append("Existing footprint kept. Check STEP link.")
        if "footprint" in self.picks and rec.has_symbol:
            if not rec.footprint_ref or rec.footprint_ref.split(":")[-1] != self.target:
                warnings.append("Check existing symbol reference")
        self.review = " · ".join(warnings)


def scan(paths, folder, hint="", stop=None, progress=None):
    groups, errors = [], []
    for i, path in enumerate(paths):
        if stop and stop.is_set():
            break
        if progress:
            progress(i, len(paths), path.name)
        try:
            name, assets, warnings = stage_file(path, folder, hint)
            groups.append((name, assets))
            errors.extend(warnings)
        except Exception as exc:
            errors.append(f"{path.name} · {exc}")
    return groups, errors


def match_online(records, folder, stop, progress, search=catalog, stage=stage_easy):
    """Only fetch exact, unambiguous MPN hits or a known supplier number."""
    groups, notes = [], []
    for i, rec in enumerate(records):
        if stop.is_set():
            break
        progress(i, len(records), rec.mpn)
        if not needs(rec):
            continue
        try:
            if rec.jlc_no:
                number = normalize_number(rec.jlc_no)
            else:
                hits = [r for r in search(rec.mpn) if r["model"].strip().casefold() == rec.mpn.casefold()]
                if len(hits) != 1:
                    notes.append(f"{rec.mpn} · {len(hits)} exact results. Try SnapEDA or Ultra Librarian.")
                    continue
                hit = hits[0]
                pkg, pkg2 = package_code(rec.package), package_code(hit.get("package") or "")
                if pkg and pkg2 and pkg != pkg2:
                    notes.append(f"{rec.mpn} · Package differs ({hit['package']}). Review manually.")
                    continue
                number = normalize_number(hit["lcsc"])
            if stop.is_set():
                break
            name, assets, issues = stage(number, folder, needs(rec))
            notes.extend(issues)
            if not rec.jlc_no and name.casefold() != rec.mpn.casefold():
                notes.append(f"{rec.mpn} · Online MPN differs. Skipped.")
            elif assets:
                groups.append((rec.mpn, assets))
        except Exception as exc:
            notes.append(f"{rec.mpn} · {exc}")
    return groups, notes


def check_pair(manager, rec, picks):
    """Verify incoming pins against the actual linked footprint, including other local names."""
    sym, fp = picks.get("symbol"), picks.get("footprint")
    pins, pads = sym.pins if sym else None, fp.pins if fp else None
    if fp and rec.has_symbol:
        pins = pins_of(manager.symbol_owner(rec.mpn).get_symbol(rec.mpn))
    if sym and rec.has_footprint:
        path = manager.get_footprint_path(rec.mpn)
        if not path.is_file():
            path = manager.get_footprint_path(rec.footprint_ref.split(":")[-1])
        pads = pads_of(FootprintFile.load(path))
    if pins and pads and pins != pads:
        raise ValueError(f"Pin / pad numbers differ ({len(pins)} pins, {len(pads)} pads)")


def _symbol(manager, rec, asset, linked):
    lib = SymLibraryFile.load(asset.path)
    sym = lib.extract_single_symbol()
    sym.rename(rec.mpn)
    sym.set_property("Footprint", f"{manager.library_name}:{rec.mpn}" if linked else "")
    if rec.jlc_no:
        sym.set_property("LCSC", rec.jlc_no)
    for key, val in (("MF", rec.manufacturer), ("PACKAGE", rec.package),
                     ("Description", rec.description), ("Datasheet", rec.datasheet)):
        if not missing(val):
            sym.set_property(key, val)
    return sym


def _footprint(manager, name, asset):
    fp = FootprintFile.load(asset.path)
    fp.rename(name)
    model = manager.existing_model(name)
    if model:
        fp.relink_model(manager.build_model_ref(name).rsplit("/", 1)[0] + "/" + model.name)
    else:
        Q.remove_all(fp.node, "model")
    return SExpParser().serialize([fp.node]).encode("utf-8")


def apply(manager, matches, stop=None, progress=None, *, archive_zips=True):
    """Recheck the live inventory, then create files exclusively. Keep a per-asset receipt."""
    stop = stop or Event()
    validate_name(manager.library_name)
    root = manager.library_root.resolve()
    if not root.is_dir():
        raise ValueError("Select an existing library directory in Settings and save it first.")
    if not manager.updates_dir.resolve().is_relative_to(root):
        raise ValueError("Invalid updates directory")
    rows = LibraryInventory(manager).scan(read_cloud=True)
    if manager.get_metadata().load_error:
        raise ValueError("Cannot safely read metadata.json")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:10]
    results, receipts, pending, seen = [], [], {}, set()
    symbols = SymLibraryFile.new_empty()
    archives = {}
    for i, match in enumerate(matches):
        if stop.is_set():
            break
        if not match.checked:
            continue
        name = match.target
        result = Result(name)
        results.append(result)
        if progress:
            progress(i, len(matches), name)
        try:
            validate_name(name)
            found = exact(name, rows)
            if len(found) > 1 or name.casefold() in seen:
                raise ValueError("Ambiguous component name")
            seen.add(name.casefold())
            if bool(found) != match.existing or (found and found[0].jlc_no != match.number):
                raise ValueError("Component changed. Preview again.")
            rec = found[0] if found else ComponentRecord(name)
            match.evaluate(rec)
            if match.error:
                raise ValueError(match.error)
            picks = {k: a for k, a in match.picks.items() if k in needs(rec)}
            if not picks:
                continue
            for asset in picks.values():
                if hashlib.sha256(asset.path.read_bytes()).hexdigest() != asset.digest:
                    raise ValueError("Staged file changed. Preview again.")
            check_pair(manager, rec, picks)
            if "model" in picks and not manager.existing_model(name):
                _create(root, manager.get_model_path(name), picks["model"].path.read_bytes())
                result.added.append("model")
            if "footprint" in picks:
                data = _footprint(manager, name, picks["footprint"])
                _create(root, manager.get_footprint_path(name), data)
                result.added.append("footprint")
            if "symbol" in picks:
                linked = rec.has_footprint or "footprint" in result.added
                symbols.merge_symbol(_symbol(manager, rec, picks["symbol"], linked))
                pending[name] = result
            if match.review:
                result.notes.append(match.review)
        except Exception as exc:
            result.errors.append(str(exc))
    if pending:
        try:
            manager.invalidate_cache()
            if any(manager.has_symbol(n) for n in pending):
                raise ValueError("Symbol appeared during import. Preview again.")
            path = manager.updates_dir / f"CAD-{stamp}.kicad_sym"
            _create(root, path, symbols.as_bytes())
            for result in pending.values():
                result.added.append("symbol")
        except Exception as exc:
            for result in pending.values():
                result.errors.append(str(exc))
    by_target = {m.target: m for m in matches if m.checked}
    for result in results:
        for kind in result.added:
            asset = by_target[result.name].picks[kind]
            receipts.append(dict(mpn=result.name, kind=kind, source=asset.source,
                                 file=asset.origin, sha256=asset.digest))
            if archive_zips and manager.archive_zips and asset.archive:
                archives.setdefault(asset.archive, result)
    for archive, result in archives.items():
        try:
            data = archive.read_bytes()
            target = manager.source_dir / f"{result.name[:70]}-{hashlib.sha256(data).hexdigest()[:12]}.zip"
            if not target.exists():
                _create(root, target, data)
        except Exception as exc:
            result.errors.append(f"ZIP archive · {exc}")
    if receipts:
        try:
            _create(root, manager.updates_dir / f"sources-{stamp}.json",
                    json.dumps(receipts, indent=2, ensure_ascii=False).encode("utf-8"))
        except Exception as exc:
            for r in results:
                if r.added:
                    r.errors.append(f"Source record · {exc}")
    manager.invalidate_cache()
    return results
