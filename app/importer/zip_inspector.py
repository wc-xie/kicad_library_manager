"""
ZipInspector — non-destructive analysis of a KiCad component ZIP file.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from app.importer.mpn_resolver import MpnResolver
from app.importer.source_detector import SourceDetector
from app.models.component import ZipContents


class ZipInspector:
    """
    Inspect a ZIP file without extracting anything.
    Identifies KiCad files inside and reads their internal names.
    """

    _RESOLVER = MpnResolver()
    _DETECTOR = SourceDetector()

    def inspect(self, zip_path: Path) -> ZipContents:
        """
        Analyse a ZIP file and return ZipContents.
        Raises zipfile.BadZipFile if not a valid ZIP.
        """
        with zipfile.ZipFile(zip_path, "r") as zf:
            namelist = zf.namelist()
            classified = self._classify(namelist)
            source = self._DETECTOR.detect_from_namelist(namelist)

            sym_entries = classified["sym"]
            mod_entries = classified["mod"]
            model_entries = classified["model"]
            warnings: list[str] = []

            sym_names = self._read_sym_names(zf, sym_entries)
            mod_names = self._read_mod_names(zf, mod_entries)

            if not sym_entries:
                warnings.append("No .kicad_sym file found in ZIP")
            if not mod_entries:
                warnings.append("No .kicad_mod file found in ZIP")
            if not model_entries:
                warnings.append("No 3D model (.step/.stp) found in ZIP")

            candidate_mpn = self._RESOLVER.resolve(
                sym_names=sym_names,
                mod_names=mod_names,
                zip_stem=zip_path.stem,
            )

        return ZipContents(
            zip_path=zip_path,
            detected_source=source,
            sym_entries=sym_entries,
            mod_entries=mod_entries,
            model_entries=model_entries,
            sym_internal_names=sym_names,
            mod_internal_names=mod_names,
            candidate_mpn=candidate_mpn,
            warnings=warnings,
        )

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    def _classify(self, namelist: list[str]) -> dict[str, list[str]]:
        """
        Classify ZIP entries by file type.
        Ignores directories. Unwraps UL subdirectories (kicad/, kicad6/).
        """
        result: dict[str, list[str]] = {"sym": [], "mod": [], "model": [], "other": []}

        for entry in namelist:
            if entry.endswith("/"):
                continue  # skip directory entries
            lower = entry.lower()
            if lower.endswith(".kicad_sym"):
                result["sym"].append(entry)
            elif lower.endswith(".kicad_mod"):
                result["mod"].append(entry)
            elif lower.endswith(".step") or lower.endswith(".stp"):
                result["model"].append(entry)
            else:
                result["other"].append(entry)

        return result

    def _read_sym_names(self, zf: zipfile.ZipFile, entries: list[str]) -> list[str]:
        """Read top-level symbol names from .kicad_sym entries."""
        names: list[str] = []
        for entry in entries:
            try:
                data = zf.read(entry).decode("utf-8", errors="replace")
                # Fast scan: find (symbol "NAME" patterns at lib top level
                for name in self._extract_sym_names_fast(data):
                    if name not in names:
                        names.append(name)
            except Exception:
                pass
        return names

    def _read_mod_names(self, zf: zipfile.ZipFile, entries: list[str]) -> list[str]:
        """Read footprint names from .kicad_mod entries."""
        names: list[str] = []
        for entry in entries:
            try:
                data = zf.read(entry).decode("utf-8", errors="replace")
                name = self._extract_mod_name_fast(data)
                if name and name not in names:
                    names.append(name)
            except Exception:
                pass
        return names

    def _extract_sym_names_fast(self, text: str) -> list[str]:
        """
        Fast regex-free scan for (symbol "NAME" at the top of a .kicad_sym.
        Avoids full parse for speed.
        """
        import re
        # Match top-level (symbol "NAME" — not sub-symbols like NAME_0_0
        pattern = re.compile(r'\(symbol\s+"([^"]+)"')
        names = []
        for m in pattern.finditer(text[:8192]):  # scan first 8 KB
            name = m.group(1)
            # Skip sub-symbol names (they end with _N_N pattern)
            if not re.search(r'_\d+_\d+$', name):
                names.append(name)
        return names

    def _extract_mod_name_fast(self, text: str) -> str:
        """Fast scan for footprint name."""
        import re
        # Handles both: (footprint NAME ...) and (footprint "NAME" ...)
        m = re.search(r'\(footprint\s+"?([^"\s)]+)"?', text[:2048])
        return m.group(1) if m else ""
