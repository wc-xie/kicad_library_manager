"""
SourceDetector — determine whether a ZIP came from Ultra Librarian or SnapEDA.
"""
from __future__ import annotations

from pathlib import Path

from app.models.component import ComponentSource


class SourceDetector:
    """Detect the origin of a KiCad component ZIP or folder."""

    def detect_from_namelist(self, namelist: list[str]) -> ComponentSource:
        """
        Inspect ZIP entry names to determine source.

        Precedence (first match wins):
        1. 'ImportGuide' (case-insensitive) in any name → SnapEDA
        2. 'how-to-import' (case-insensitive) in any name → Ultra Librarian
        3. Directory segment is 'kicad' or 'kicad6' → Ultra Librarian
        4. Directory segment is 'footprints.pretty' → SnapEDA
        5. UNKNOWN
        """
        for name in namelist:
            lower = name.lower()
            if "importguide" in lower:
                return ComponentSource.SNAPEDA
            if "how-to-import" in lower or "howtoimport" in lower:
                return ComponentSource.ULTRA_LIBRARIAN

        for name in namelist:
            parts = Path(name).parts
            for part in parts:
                pl = part.lower()
                if pl in ("kicad", "kicad6"):
                    return ComponentSource.ULTRA_LIBRARIAN
                if pl == "footprints.pretty":
                    return ComponentSource.SNAPEDA

        return ComponentSource.UNKNOWN

    def detect_from_folder(self, folder_path: Path) -> ComponentSource:
        """
        For migration: check files on disk.
        """
        namelist = [str(f.relative_to(folder_path)) for f in folder_path.rglob("*")]
        return self.detect_from_namelist(namelist)
