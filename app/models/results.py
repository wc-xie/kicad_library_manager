from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.models.component import ComponentSource


@dataclass
class ImportResult:
    success: bool
    mpn: str
    written_sym: bool = False
    written_mod: bool = False
    written_model: bool = False
    archived_zip: bool = False
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class MigrationCandidate:
    folder_path: Path
    folder_mpn: str                 # The folder's own name — canonical MPN for display
    sym_file: Path | None           # Absolute path on disk
    sym_internal_name: str          # Name inside sym file (may differ from folder_mpn)
    mod_files: list[Path]           # All .kicad_mod found (including in footprints.pretty/)
    selected_mod_file: Path | None  # Auto-selected best candidate
    mod_internal_name: str          # Name inside selected mod file
    model_file: Path | None         # .step or .stp (absolute path)
    source: ComponentSource
    issues: list[str]               # Human-readable warnings shown to user
    skip: bool = False              # User can mark to skip
    override_mpn: str = ""          # User can override the MPN during migration
