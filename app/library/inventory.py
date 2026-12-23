"""
LibraryInventory — scans the centralized library and returns ComponentRecord list.
"""
from __future__ import annotations

from app.library.library_manager import LibraryManager
from app.library.classification import classify
from app.library.supplements import apply_details, load_details, load_sources
from app.models.component import ComponentRecord, ComponentSource
from app.parsers.mod_file import FootprintFile
from app.parsers.sexp import SExpParseError
from app.parsers.sym_file import SymbolDefinition


class LibraryInventory:
    """
    Derives component state from filesystem + symbol library scan.
    Always reflects current on-disk state; call scan() to refresh.
    """

    def __init__(self, manager: LibraryManager):
        self._mgr = manager

    def scan(self, read_cloud: bool = False) -> list[ComponentRecord]:
        """
        Scan the centralized library and return all component records.
        Components are identified by entries in the symbol lib file,
        plus any .kicad_mod files in the pretty dir not yet in the sym lib.
        """
        self._mgr.invalidate_cache()
        records: dict[str, ComponentRecord] = {}
        metadata = self._mgr.get_metadata()

        # --- Pass 1: symbols from .kicad_sym ---
        for sym_lib in [self._mgr.get_sym_library(), *self._mgr.supplements()]:
            for sym_def in sym_lib.symbols():
                mpn = sym_def.name
                if mpn in records:
                    continue
                ref = sym_def.get_property("Footprint") or ""
                lib_name, _, target = ref.partition(":")
                linked = (lib_name == self._mgr.library_name and target
                          and "/" not in target and self._mgr.has_footprint(target))
                rec = ComponentRecord(
                    mpn=mpn,
                    manufacturer=sym_def.manufacturer(),
                    package=sym_def.package(),
                    description=sym_def.description(),
                    jlc_no=sym_def.jlc_no(),
                    datasheet=sym_def.get_property("Datasheet") or "",
                    has_symbol=True,
                    has_footprint=bool(linked or self._mgr.has_footprint(mpn)),
                    footprint_ref=ref,
                    reference=sym_def.get_property("Reference") or "",
                    symbol_library=sym_lib.source_path.stem,
                    has_3d_model=self._mgr.has_model(mpn),
                )
                records[mpn] = rec

        # --- Pass 2: footprints not yet in sym lib ---
        if self._mgr.pretty_dir.exists():
            for fp_file in sorted(self._mgr.pretty_dir.glob("*.kicad_mod")):
                mpn = fp_file.stem
                if mpn not in records:
                    records[mpn] = ComponentRecord(
                        mpn=mpn,
                        has_symbol=False,
                        has_footprint=True,
                        has_3d_model=self._mgr.has_model(mpn),
                    )
                else:
                    records[mpn].has_footprint = True

        # --- Pass 3: 3D models not yet accounted for ---
        if self._mgr.models_dir.exists():
            for model_file in sorted(self._mgr.models_dir.iterdir()):
                if model_file.suffix.lower() not in (".step", ".stp") or not model_file.is_file():
                    continue
                mpn = model_file.stem
                if mpn not in records:
                    records[mpn] = ComponentRecord(
                        mpn=mpn,
                        has_symbol=False,
                        has_footprint=False,
                        has_3d_model=True,
                    )
                else:
                    records[mpn].has_3d_model = True

        # Records with only a known LCSC number can also be completed.
        for mpn, entry in metadata.components.items():
            if entry.get("easyeda", {}).get("number") or entry.get("jlc_no") or entry.get("LCSC"):
                records.setdefault(mpn, ComponentRecord(mpn=mpn))
        sources = load_sources(self._mgr.updates_dir)
        details = load_details(self._mgr.updates_dir, strict=read_cloud)
        for mpn, rec in records.items():
            rec.groups = metadata.get_groups_for(mpn)
            rec.projects = metadata.get_project_names_for(mpn)
            entry = metadata.components.get(mpn, {})
            info = entry.get("easyeda", {})
            number = rec.jlc_no or info.get("number") or entry.get("jlc_no") or entry.get("LCSC")
            rec.jlc_no = str(number or "").strip()
            if info or rec.symbol_library.startswith("EasyEDA-"):
                rec.source = ComponentSource.EASYEDA
                # A standalone footprint or STEP file has no symbol properties.
                if not rec.has_symbol:
                    rec.manufacturer = info.get("manufacturer", "")
                    rec.package = info.get("package", "")
                    rec.description = info.get("description", "")
                    rec.datasheet = info.get("datasheet", "")

            if not rec.jlc_no and rec.has_footprint and not rec.has_symbol:
                # Some EasyEDA standalone footprints already carry the supplier number.
                # Avoid hydrating cloud placeholders on the main window's UI thread.
                path = self._mgr.get_footprint_path(mpn)
                try:
                    if read_cloud or not (getattr(path.stat(), "st_flags", 0) & 0x40000000):
                        fp = FootprintFile.load(path)
                        rec.jlc_no = SymbolDefinition(fp.node).jlc_no()
                except (OSError, ValueError, IndexError, SExpParseError):
                    pass
            rec.asset_sources = sources.get(mpn, {})
            if rec.asset_sources:
                labels = set(rec.asset_sources.values())
                if rec.source == ComponentSource.EASYEDA:
                    labels.add(rec.source.value)
                try:
                    rec.source = ComponentSource(next(iter(labels))) if len(labels) == 1 else ComponentSource.MIXED
                except ValueError:
                    rec.source = ComponentSource.UNKNOWN
            apply_details(rec, details)
            rec.category = classify(rec, rec.catalog)

        return sorted(records.values(), key=lambda r: r.mpn.upper())
