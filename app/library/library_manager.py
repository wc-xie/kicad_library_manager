"""
LibraryManager — facade for all library path/structure operations.
"""
from __future__ import annotations

from pathlib import Path

from app.config import AppConfig
from app.library.metadata import ComponentMetadata
from app.parsers.sym_file import SymLibraryFile


class LibraryManager:
    """
    Manages the centralized library directory structure.
    Single source of truth for all paths derived from the library root.
    """

    def __init__(self, config: AppConfig):
        self._config = config
        self._sym_lib_cache: SymLibraryFile | None = None
        self._metadata_cache: ComponentMetadata | None = None
        self._supplements: list[SymLibraryFile] | None = None

    # ------------------------------------------------------------------ #
    # Path properties
    # ------------------------------------------------------------------ #

    @property
    def library_root(self) -> Path:
        return self._config.library_root

    @property
    def library_name(self) -> str:
        return self._config.kicad_sym_lib_name

    @property
    def sym_lib_path(self) -> Path:
        name = self._config.kicad_sym_lib_name
        return self.library_root / f"{name}.kicad_sym"

    @property
    def pretty_dir(self) -> Path:
        name = self._config.kicad_sym_lib_name
        return self.library_root / f"{name}.pretty"

    @property
    def models_dir(self) -> Path:
        return self.library_root / "3dmodels"

    @property
    def source_dir(self) -> Path:
        return self.library_root / "source"

    @property
    def metadata_path(self) -> Path:
        return self.library_root / "metadata.json"

    # ------------------------------------------------------------------ #
    # Structure management
    # ------------------------------------------------------------------ #

    def ensure_structure(self) -> None:
        """Create all required subdirectories if they don't exist."""
        self.pretty_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.source_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ #
    # Symbol library access
    # ------------------------------------------------------------------ #

    def get_metadata(self, reload: bool = False) -> ComponentMetadata:
        """Load (or create) component metadata, with caching."""
        if self._metadata_cache is not None and not reload:
            return self._metadata_cache
        self._metadata_cache = ComponentMetadata(self.metadata_path)
        return self._metadata_cache

    @property
    def updates_dir(self) -> Path:
        return self.library_root / "EasyEDA-Updates" / self.library_name

    @property
    def archive_zips(self) -> bool:
        return self._config.archive_zips

    def supplements(self) -> list[SymLibraryFile]:
        if self._supplements is None:
            self._supplements = [
                SymLibraryFile.load(p)
                for pattern in ("EasyEDA-*.kicad_sym", "CAD-*.kicad_sym")
                for p in sorted(self.updates_dir.glob(pattern))
            ]
        return self._supplements

    def symbol_owner(self, name: str) -> SymLibraryFile:
        primary = self.get_sym_library()
        if not primary.has_symbol(name):
            for library in self.supplements():
                if library.has_symbol(name):
                    return library
        return primary

    def get_sym_library(self, reload: bool = False) -> SymLibraryFile:
        """Load (or create) the centralized symbol library, with caching."""
        if self._sym_lib_cache is not None and not reload:
            return self._sym_lib_cache

        if self.sym_lib_path.exists():
            lib = SymLibraryFile.load(self.sym_lib_path)
        else:
            lib = SymLibraryFile.new_empty()
            lib.source_path = self.sym_lib_path

        self._sym_lib_cache = lib
        return lib

    def invalidate_cache(self) -> None:
        self._sym_lib_cache = None
        self._metadata_cache = None
        self._supplements = None

    # ------------------------------------------------------------------ #
    # Component queries
    # ------------------------------------------------------------------ #

    def get_footprint_path(self, mpn: str) -> Path:
        return self.pretty_dir / f"{mpn}.kicad_mod"

    def get_model_path(self, mpn: str) -> Path:
        return self.models_dir / f"{mpn}.step"

    def has_footprint(self, mpn: str) -> bool:
        return self.get_footprint_path(mpn).exists()

    def has_model(self, mpn: str) -> bool:
        return self.existing_model(mpn) is not None

    def existing_model(self, mpn: str) -> Path | None:
        for ext in (".step", ".stp", ".STEP", ".STP"):
            path = self.models_dir / f"{mpn}{ext}"
            if path.is_file():
                return path
        return None

    def has_symbol(self, mpn: str) -> bool:
        return self.symbol_owner(mpn).has_symbol(mpn)

    def remove_component(self, mpn: str) -> dict[str, bool]:
        """
        Remove all files for a component. Returns dict of what was removed.
        Does NOT save the sym library — caller must call get_sym_library().save().
        """
        removed = {"symbol": False, "footprint": False, "model": False}

        lib = self.symbol_owner(mpn)
        removed["symbol"] = lib.remove_symbol(mpn)
        if removed["symbol"] and lib is not self.get_sym_library():
            lib.save()

        fp = self.get_footprint_path(mpn)
        if fp.exists():
            fp.unlink()
            removed["footprint"] = True

        model = self.existing_model(mpn)
        if model:
            model.unlink()
            removed["model"] = True

        return removed

    def build_model_ref(self, mpn: str) -> str:
        """Build the ${VAR}/3dmodels/MPN.step reference string for KiCad."""
        var = self._config.path_variable_name
        return f"${{{var}}}/3dmodels/{mpn}.step"
