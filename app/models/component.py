from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class ComponentSource(Enum):
    ULTRA_LIBRARIAN = "Ultra Librarian"
    SNAPEDA = "SnapEDA"
    UNKNOWN = "Unknown"
    MIGRATED = "Migrated"
    EASYEDA = "EasyEDA"
    LOCAL = "Local"
    MIXED = "Mixed"


@dataclass
class ComponentRecord:
    """
    One row in the component table. Derived from filesystem scan only.
    Never persisted to disk — always re-derived at startup and after mutations.
    """
    mpn: str
    manufacturer: str = ""
    package: str = ""
    description: str = ""
    jlc_no: str = ""           # LCSC / JLCPCB part number
    groups: list[str] = field(default_factory=list)    # group names
    projects: list[str] = field(default_factory=list)  # project names (for display)
    source: ComponentSource = ComponentSource.UNKNOWN
    has_symbol: bool = False
    has_footprint: bool = False
    has_3d_model: bool = False
    datasheet: str = ""
    catalog: str = ""
    category: str = ""
    footprint_ref: str = ""
    symbol_library: str = ""
    asset_sources: dict[str, str] = field(default_factory=dict)
    reference: str = ""


@dataclass
class ZipContents:
    """
    Non-destructive analysis of a ZIP file. Produced by ZipInspector.
    All paths are ZIP-internal (relative strings, not filesystem paths).
    """
    zip_path: Path
    detected_source: ComponentSource
    # ZIP-internal paths to relevant files
    sym_entries: list[str]          # e.g. ['kicad/DEMO-MCU.kicad_sym']
    mod_entries: list[str]          # may be multiple (footprint variants)
    model_entries: list[str]        # .step and/or .stp
    # Names as written inside the file content
    sym_internal_names: list[str]   # symbol "NAME" in the .kicad_sym
    mod_internal_names: list[str]   # footprint "NAME" in each .kicad_mod
    # Best MPN guess
    candidate_mpn: str
    warnings: list[str] = field(default_factory=list)
