"""Keyless CAD sources. Stage immutable inputs before showing anything to the user."""
from __future__ import annotations

import hashlib
import re
import shutil
import stat
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode

from app.importer.easyeda import convert_footprint, convert_symbol, download_step, lookup
from app.importer.easyeda_importer import _properties
from app.importer.source_detector import SourceDetector
from app.models.component import ComponentSource
from app.parsers.mod_file import FootprintFile
from app.parsers.sexp import SExpQuery as Q
from app.parsers.sym_file import SymLibraryFile

KINDS = {"symbol": "Symbol", "footprint": "Footprint", "model": "STEP"}
EXT = {".kicad_sym": "symbol", ".kicad_mod": "footprint", ".step": "model", ".stp": "model"}
SNAP = ComponentSource.SNAPEDA.value
UL = ComponentSource.ULTRA_LIBRARIAN.value
EASY = ComponentSource.EASYEDA.value
PORTALS = {
    SNAP: ("https://www.snapeda.com/search/", "q"),
    UL: ("https://app.ultralibrarian.com/search", "queryText"),
}
MAX_FILE = 64 * 1024 * 1024
MAX_ARCHIVE = 192 * 1024 * 1024


def portal_url(source: str, term: str) -> str:
    if not term.strip():
        raise ValueError("Enter a part number or keyword.")
    site, key = PORTALS[source]
    return site + "?" + urlencode({key: term.strip()})


def catalog(term, api=None):
    if api is None:
        from easyeda2kicad import EasyedaApi
        api = EasyedaApi()
    return [r for r in api.search_jlcpcb_components(term.strip())["results"]
            if r.get("model") and re.fullmatch(r"C\d+", r.get("lcsc") or "")]


def pins_of(sym) -> frozenset:
    pins = [p for unit in [sym.node, *Q.find_all(sym.node, "symbol")]
            for p in Q.find_all(unit, "pin")]
    return frozenset(n[1] for p in pins if (n := Q.find_first(p, "number")) and len(n) > 1 and n[1])


def pads_of(fp) -> frozenset:
    return frozenset(p[1] for p in Q.find_all(fp.node, "pad") if len(p) > 1 and p[1])


@dataclass(frozen=True)
class Asset:
    kind: str
    path: Path
    name: str
    source: str
    origin: str
    digest: str
    pins: frozenset = frozenset()
    package: str = ""
    mpn: str = ""
    number: str = ""
    archive: Path | None = None


def inspect_file(path, source, origin, archive=None):
    """Keep ambiguous libraries out of automatic selection. Never execute archive content."""
    kind = EXT[path.suffix.lower()]
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    name = PurePosixPath(origin.split(" → ")[-1]).stem
    if kind == "model":
        if not data.lstrip().startswith(b"ISO-10303-21;") or b"END-ISO-10303-21;" not in data[-512:]:
            raise ValueError("Not a complete STEP file")
        return Asset(kind, path, name, source, origin, digest, archive=archive)
    if kind == "footprint":
        fp = FootprintFile.load(path)
        if not Q.find_all(fp.node, "pad"):
            raise ValueError("No footprint pads found")
        return Asset(kind, path, fp.name, source, origin, digest, pads_of(fp), archive=archive)
    lib = SymLibraryFile.load(path)
    syms = [s for s in lib.symbols() if not Q.find_first(s.node, "extends")]
    if len(syms) != 1:
        raise ValueError("Choose a KiCad library containing one base symbol per file")
    sym = syms[0]
    if not pins_of(sym):
        raise ValueError("No symbol pins found")
    mpn = next((v.strip() for key in ("MPN", "Manufacturer Part Number", "Manufacturer_Part_Number",
                                      "Manufacturer Part", "Part Number", "Mfr Part #")
                if (v := sym.get_property(key)) and v.strip() not in ("", "~", "-")), sym.name)
    return Asset(kind, path, sym.name, source, origin, digest, pins_of(sym),
                 sym.package(), mpn, sym.jlc_no(), archive)


def _check_zip(z):
    members = z.infolist()
    if len(members) > 2048 or sum(m.file_size for m in members) > MAX_ARCHIVE:
        raise ValueError("Archive too large")
    seen = set()
    for m in members:
        path = PurePosixPath(m.filename.replace("\\", "/"))
        if (path.is_absolute() or ".." in path.parts or ":" in m.filename
                or stat.S_ISLNK(m.external_attr >> 16) or m.flag_bits & 1
                or m.file_size > MAX_FILE or str(path).casefold() in seen):
            raise ValueError("Unsafe, encrypted, oversized or duplicate ZIP entry")
        seen.add(str(path).casefold())
    return [m for m in members if not m.is_dir() and "__MACOSX" not in m.filename
            and not PurePosixPath(m.filename).name.startswith("._")
            and PurePosixPath(m.filename).suffix.lower() in EXT]


def stage_file(path: Path, folder: Path, hint=""):
    """Copy only bounded data to generated names in a private temporary directory."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Choose a regular file")
    source, warnings, assets = hint or "Local", [], []
    archive = None

    def stage(stream, name):
        suffix = Path(name).suffix.lower()
        output = folder / (uuid.uuid4().hex + suffix)
        with output.open("xb") as dest:
            shutil.copyfileobj(stream, dest, length=128 * 1024)
        try:
            assets.append(inspect_file(output, source, name, archive))
        except Exception as exc:
            warnings.append(f"{name} · {exc}")

    if path.suffix.lower() == ".zip":
        if path.stat().st_size > MAX_ARCHIVE:
            raise ValueError("ZIP exceeds 192 MiB")
        archive = folder / (uuid.uuid4().hex + ".zip")
        shutil.copyfile(path, archive)
        with zipfile.ZipFile(archive) as z:
            members = _check_zip(z)
            detected = SourceDetector().detect_from_namelist([path.name, *z.namelist()])
            if detected != ComponentSource.UNKNOWN:
                source = detected.value
            if not members:
                raise ValueError("No KiCad 6+ or STEP files in ZIP")
            for m in members:
                with z.open(m) as f:
                    stage(f, path.name + " → " + m.filename)
    else:
        if path.suffix.lower() not in EXT or path.stat().st_size > MAX_FILE:
            raise ValueError("Unsupported file type or file exceeds 64 MiB")
        with path.open("rb") as f:
            stage(f, path.name)
    if not assets:
        raise ValueError(" · ".join(warnings) or "No usable files")
    # A single component ZIP may include several alternative packages or models.
    ids = {a.mpn for a in assets if a.mpn}
    if len(ids) > 1:
        raise ValueError("Multiple components in ZIP. Import the individual files.")
    stem = re.sub(r"^(?:ul|ultralibrarian|snapeda|snapmagic)[ _-]+", "", path.stem, flags=re.I)
    name = next(iter(ids), stem)
    return name, assets, warnings


def stage_easy(number, folder, wanted=tuple(KINDS), fetch=lookup, step=download_step):
    """Use exactly the same preview and exclusive import as for a downloaded ZIP."""
    part = fetch(number)
    assets, notes = [], []
    for kind, ext in (("symbol", ".kicad_sym"), ("footprint", ".kicad_mod"), ("model", ".step")):
        if kind not in wanted:
            continue
        path = folder / (uuid.uuid4().hex + ext)
        try:
            if kind == "symbol":
                lib = SymLibraryFile.new_empty()
                sym = convert_symbol(part, lib.version)
                sym.rename(part.suggested_name)
                _properties(sym, part)
                lib.merge_symbol(sym)
                lib.save(path)
            elif kind == "footprint":
                fp = convert_footprint(part, path)
                fp.rename(part.suggested_name)
                fp.save(path)
            else:
                path.write_bytes(step(part))
            assets.append(inspect_file(path, EASY, number + " → " + part.suggested_name + ext))
        except Exception as exc:
            notes.append(f"{number} · {kind} · {exc}")
    return part.suggested_name, assets, notes
