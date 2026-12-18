"""
MpnResolver — heuristics for determining the canonical MPN from available data.
"""
from __future__ import annotations

import re


# Known category prefixes that appear on footprint file names but not MPNs
_FP_PREFIXES = [
    "HRS_", "JST_", "IC_", "ANT_", "XTAL_", "XDCR_", "BAT_",
    "CAPCP", "QFN", "BGA", "DFN", "SOT", "VSON", "RSV",
]


class MpnResolver:
    """Determine the best MPN candidate from multiple inputs."""

    def resolve(
        self,
        *,
        sym_names: list[str],
        mod_names: list[str],
        zip_stem: str = "",
        folder_name: str = "",
    ) -> str:
        """
        Rank candidates and return the best MPN guess.

        Priority:
        1. folder_name (for migration — folder is always canonical)
        2. sym_names (first entry in symbol file)
        3. mod_names after stripping known prefixes
        4. zip_stem
        5. ""
        """
        if folder_name:
            return folder_name

        candidates: list[str] = []

        for name in sym_names:
            cleaned = self._clean(name)
            if cleaned:
                candidates.append(cleaned)

        for name in mod_names:
            cleaned = self._strip_fp_prefix(self._clean(name))
            if cleaned:
                candidates.append(cleaned)

        if zip_stem:
            candidates.append(self._clean(zip_stem))

        # Pick the longest candidate (usually the most specific)
        candidates = [c for c in candidates if c]
        if not candidates:
            return ""
        return max(candidates, key=len)

    def _clean(self, name: str) -> str:
        """Remove timestamp patterns and trailing junk from a name."""
        # Remove ISO-like timestamp prefix: '2025-02-15_15-00-01_'
        name = re.sub(r"^\d{4}-\d{2}-\d{2}_[\d-]+_?", "", name)
        # Remove trailing digits that look like revision suffixes (e.g., trailing "2")
        # Only if single trailing digit and rest looks like a real MPN
        # (be conservative — don't strip for short names)
        return name.strip()

    def _strip_fp_prefix(self, name: str) -> str:
        """Strip known footprint category prefixes."""
        for prefix in _FP_PREFIXES:
            if name.startswith(prefix):
                return name[len(prefix):]
        return name
