"""
MigrationScanner — scans the existing messy component folders and produces
MigrationCandidate objects for the migration wizard to present to the user.
"""
from __future__ import annotations

from pathlib import Path

from app.importer.mpn_resolver import MpnResolver
from app.importer.source_detector import SourceDetector
from app.library.library_manager import LibraryManager
from app.models.component import ComponentSource
from app.models.results import MigrationCandidate
from app.parsers.sym_file import SymLibraryFile

# Directories that are NOT component folders
_SKIP_DIRS = frozenset([
    "3dmodels", "source", "EasyEDA-Updates", 
])


class MigrationScanner:
    """
    Scans existing library folders and produces MigrationCandidates.
    Handles all real-world edge cases found in the actual library.
    """

    def __init__(self, manager: LibraryManager):
        self._mgr = manager
        self._resolver = MpnResolver()
        self._detector = SourceDetector()

    def scan(self) -> list[MigrationCandidate]:
        """
        Walk library root. For each component directory not already a
        centralized sub-directory, produce a MigrationCandidate.
        """
        root = self._mgr.library_root
        candidates: list[MigrationCandidate] = []

        # Also skip the pretty dir and the centralized sym lib name
        lib_name = self._mgr.sym_lib_path.stem
        skip = _SKIP_DIRS | {lib_name + ".pretty", lib_name}

        for folder in sorted(root.iterdir()):
            if not folder.is_dir():
                continue
            if folder.name in skip or folder.name.startswith("."):
                continue
            if folder.suffix == ".pretty":
                continue

            candidate = self._scan_folder(folder)
            if candidate is not None:
                candidates.append(candidate)

        return candidates

    # ------------------------------------------------------------------ #
    # Per-folder analysis
    # ------------------------------------------------------------------ #

    def _scan_folder(self, folder: Path) -> MigrationCandidate | None:
        """
        Analyse one component folder. Returns None if it looks empty/invalid.
        """
        folder_mpn = folder.name
        issues: list[str] = []

        # --- Collect files ---
        sym_files = list(folder.glob("*.kicad_sym"))
        mod_files = self._collect_mod_files(folder)
        model_files = self._collect_model_files(folder)
        source = self._detector.detect_from_folder(folder)

        # --- Handle no sym file ---
        sym_file: Path | None = None
        sym_internal_name = ""
        if not sym_files:
            issues.append("No .kicad_sym file found — symbol will not be added")
        else:
            # Pick most recent if multiple (e.g. timestamp-named files)
            sym_file = self._pick_sym_file(sym_files, folder_mpn)
            sym_internal_name = self._read_sym_name(sym_file)
            if sym_internal_name != folder_mpn:
                issues.append(
                    f"Symbol internal name '{sym_internal_name}' differs from "
                    f"folder name '{folder_mpn}' — will be renamed to folder name"
                )

        # --- Footprints ---
        selected_mod: Path | None = None
        mod_internal_name = ""
        if not mod_files:
            issues.append("No .kicad_mod file found — component cannot be migrated")
            return None  # Cannot migrate without a footprint
        elif len(mod_files) == 1:
            selected_mod = mod_files[0]
        else:
            # Multiple footprints — auto-pick best, flag for user review
            selected_mod = self._pick_best_mod(mod_files, folder_mpn)
            names = [m.name for m in mod_files]
            issues.append(
                f"Multiple footprints found: {names}. "
                f"Auto-selected '{selected_mod.name}' — review in wizard"
            )

        if selected_mod:
            mod_internal_name = self._read_mod_name(selected_mod)

        # --- 3D model ---
        model_file: Path | None = None
        if not model_files:
            issues.append("No 3D model (.step/.stp) found — will be skipped")
        else:
            model_file = model_files[0]
            if model_file.suffix.lower() == ".stp":
                issues.append(
                    f"Model is '{model_file.name}' (.stp) — will be copied as .step"
                )

        # Skip obviously empty folders
        if sym_file is None and not mod_files:
            return None

        return MigrationCandidate(
            folder_path=folder,
            folder_mpn=folder_mpn,
            sym_file=sym_file,
            sym_internal_name=sym_internal_name,
            mod_files=mod_files,
            selected_mod_file=selected_mod,
            mod_internal_name=mod_internal_name,
            model_file=model_file,
            source=source,
            issues=issues,
        )

    # ------------------------------------------------------------------ #
    # File collection helpers
    # ------------------------------------------------------------------ #

    def _collect_mod_files(self, folder: Path) -> list[Path]:
        """Collect all .kicad_mod files, including from .pretty subdirs."""
        mods: list[Path] = []
        # Direct .kicad_mod files
        mods.extend(folder.glob("*.kicad_mod"))
        # In *.pretty subdirectories
        for pretty_dir in folder.glob("*.pretty"):
            if pretty_dir.is_dir():
                mods.extend(pretty_dir.glob("*.kicad_mod"))
        return sorted(mods)

    def _collect_model_files(self, folder: Path) -> list[Path]:
        """Collect .step and .stp files."""
        models: list[Path] = []
        models.extend(folder.glob("*.step"))
        models.extend(folder.glob("*.stp"))
        return sorted(models)

    def _pick_sym_file(self, sym_files: list[Path], folder_mpn: str) -> Path:
        """
        From multiple .kicad_sym files, pick the best one.
        Prefer files whose stem matches the folder MPN.
        Fall back to the most recently modified.
        """
        for sf in sym_files:
            if sf.stem.upper() == folder_mpn.upper():
                return sf
        # Fall back to most recently modified
        return max(sym_files, key=lambda f: f.stat().st_mtime)

    def _pick_best_mod(self, mod_files: list[Path], folder_mpn: str) -> Path:
        """
        From multiple .kicad_mod files, pick the best one.
        Prefer files whose stem (after stripping prefixes) matches the folder MPN.
        """
        resolver = self._resolver
        for mf in mod_files:
            stripped = resolver._strip_fp_prefix(mf.stem)
            if stripped.upper() == folder_mpn.upper():
                return mf
        # Fall back to shortest name (usually the base variant)
        return min(mod_files, key=lambda f: len(f.stem))

    def _read_sym_name(self, sym_file: Path) -> str:
        """Read the first top-level symbol name from a .kicad_sym file."""
        try:
            sf = SymLibraryFile.load(sym_file)
            syms = sf.symbols()
            if syms:
                return syms[0].name
        except Exception:
            pass
        return sym_file.stem

    def _read_mod_name(self, mod_file: Path) -> str:
        """Read the footprint name from a .kicad_mod file."""
        try:
            from app.parsers.mod_file import FootprintFile
            mf = FootprintFile.load(mod_file)
            return mf.name
        except Exception:
            return mod_file.stem
