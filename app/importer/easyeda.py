"""Adapter for easyeda2kicad 1.0.1. All network and conversion work runs off the UI thread."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

from app.parsers.mod_file import FootprintFile
from app.parsers.sexp import SExpParser, SExpQuery
from app.parsers.sym_file import SymbolDefinition


def normalize_number(text: str) -> str:
    number = text.strip().upper()
    if not re.fullmatch(r"C?[0-9]{1,12}", number):
        raise ValueError("Enter an LCSC number such as C2040 or 2040.")
    return "C" + number.removeprefix("C")


_INVALID_NAME = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|{}$]')


def validate_name(name: str) -> None:
    if (not name or name.startswith(".") or name != name.strip()
            or name.endswith(".") or PureWindowsPath(name).is_reserved()
            or _INVALID_NAME.search(name) or len(name.encode()) > 220):
        raise ValueError("Enter a valid library name without path separators or special characters.")


def _first(*values) -> str:
    for value in values:
        if isinstance(value, str) and value.strip() not in ("", "-", "~"):
            return " ".join(value.split())
    return ""


@dataclass(frozen=True)
class EasyPart:
    number: str
    mpn: str
    manufacturer: str
    package: str
    description: str
    datasheet: str
    model_uuid: str
    cad: dict = field(repr=False)
    symbol_svg: str = field(default="", repr=False)
    footprint_svg: str = field(default="", repr=False)
    catalog: str = ""

    @property
    def suggested_name(self) -> str:
        return _INVALID_NAME.sub("_", self.mpn).strip(". ") or self.number

    @property
    def has_symbol(self) -> bool:
        return bool((self.cad.get("dataStr") or {}).get("shape") or self.cad.get("subparts"))

    @property
    def has_footprint(self) -> bool:
        package = self.cad.get("packageDetail") or {}
        return bool((package.get("dataStr") or {}).get("shape"))


def _converter():
    try:
        import easyeda2kicad
    except ImportError as exc:
        raise RuntimeError("Install the project's requirements.txt to enable EasyEDA.") from exc
    return easyeda2kicad


def _catalog(api, number: str) -> dict:
    # A failed catalog request must not prevent use of good CAD data.
    try:
        rows = api.search_jlcpcb_components(number)["results"]
        return next((r for r in rows if r.get("lcsc") == number), {})
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return {}


def lookup(text: str, api=None, *, render_previews: bool = True) -> EasyPart:
    number = normalize_number(text)
    api = api or _converter().EasyedaApi()
    with ThreadPoolExecutor(max_workers=1) as pool:
        catalog = pool.submit(_catalog, api, number)
        try:
            cad = api.get_cad_data_of_component(number) or {}
        except (OSError, KeyError, TypeError, ValueError):
            cad = {}
        item = catalog.result()
    if not cad and not item:
        raise ValueError(f"No result for {number}. Check the number and network connection, then retry.")
    return parse_part(number, cad, item, render_previews=render_previews)


def parse_part(number: str, cad: dict, item: dict, *, render_previews: bool = True) -> EasyPart:
    from easyeda2kicad.easyeda.easyeda_svg_renderer import render_footprint_svg, render_symbol_svg

    lcsc = cad.get("lcsc") or {}
    params = ((cad.get("dataStr") or {}).get("head") or {}).get("c_para") or {}
    for reported in (lcsc.get("number"), params.get("Supplier Part"), item.get("lcsc")):
        if reported and str(reported).strip().upper() != number:
            raise ValueError("EasyEDA returned a different part number. Nothing was imported.")
    package = cad.get("packageDetail") or {}
    model_uuid = ""
    if (package.get("dataStr") or {}).get("shape"):
        try:
            model = _converter().Easyeda3dModelImporter(cad, download_raw_3d_model=False).output
            if model and re.fullmatch(r"[a-zA-Z0-9_-]+", model.uuid):
                model_uuid = model.uuid
        except (KeyError, ValueError, TypeError, IndexError):
            pass  # Some packages have incomplete model data.

    def preview(renderer) -> str:
        try:
            return renderer(cad) if cad and render_previews else ""
        except Exception:
            return ""  # Previews are optional and independent of conversion.

    datasheet = _first(item.get("datasheet"), params.get("Datasheet"), lcsc.get("datasheet"))
    if not datasheet and str(lcsc.get("url", "")).lower().endswith(".pdf"):
        datasheet = lcsc["url"]
    if urlsplit(datasheet).scheme not in ("https", "http"):
        datasheet = ""
    return EasyPart(
        number=number,
        mpn=_first(params.get("Manufacturer Part"), params.get("BOM_Manufacturer Part"),
                   item.get("model"), params.get("name"), cad.get("title"), number),
        manufacturer=_first(params.get("Manufacturer"), params.get("BOM_Manufacturer"), item.get("brand")),
        package=_first(params.get("package"), package.get("title"), item.get("package")),
        description=_first(item.get("description"), cad.get("description")),
        datasheet=datasheet, model_uuid=model_uuid, cad=cad,
        symbol_svg=preview(render_symbol_svg), footprint_svg=preview(render_footprint_svg),
        catalog=_first(item.get("category")),
    )


def download_step(part: EasyPart, api=None) -> bytes:
    if not part.model_uuid:
        raise ValueError(f"No STEP model is listed for {part.number}.")
    api = api or _converter().EasyedaApi()
    data = api.get_step_3d_model(part.model_uuid)
    if not data or not data.lstrip().startswith(b"ISO-10303-21;") or b"END-ISO-10303-21;" not in data[-512:]:
        raise ValueError("No valid STEP file received. Retry or deselect 3D model to import other items.")
    return data


def convert_symbol(part: EasyPart, version: int) -> SymbolDefinition:
    converter = _converter()
    symbol = converter.EasyedaSymbolImporter(part.cad).get_symbol()
    # Insert free-form fields later via the project's quoting-aware writer. A fixed
    # internal name also lets the exporter join subunits with different names.
    for unit in [symbol, *symbol.sub_symbols]:
        info = unit.info
        info.name = "ImportedPart"
        info.package = "Footprint"
        info.lcsc_id = info.description = info.mpn = info.manufacturer = info.datasheet = info.keywords = ""
    text = converter.ExporterSymbolKicad(symbol, version=version).export("Library")
    nodes = SExpParser().parse(text)
    if len(nodes) != 1 or not isinstance(nodes[0], list) or nodes[0][0] != "symbol":
        raise ValueError("EasyEDA did not produce a valid symbol.")
    units = SExpQuery.find_all(nodes[0], "symbol")
    if len(units) != max(1, len(symbol.sub_symbols)) or not any(SExpQuery.find_all(u, "pin") for u in units):
        raise ValueError("The converted symbol is missing units or pins.")
    return SymbolDefinition(nodes[0])


def convert_footprint(part: EasyPart, path: Path) -> FootprintFile:
    converter = _converter()
    footprint = converter.EasyedaFootprintImporter(part.cad).get_footprint()
    exporter = converter.ExporterFootprintKicad(footprint)
    output = exporter.get_ki_footprint()
    output.info.name = "ImportedPart"
    output.info.description = output.info.mpn = output.info.manufacturer = ""
    output.info.lcsc_id = part.number
    if output.model_3d:
        output.model_3d.name = "Model"
    exporter.export(str(path), model_3d_path=".", model_3d_extension="step")
    fp = FootprintFile.load(path)
    if not SExpQuery.find_all(fp.node, "pad"):
        raise ValueError("The converted footprint has no pads.")
    return fp
