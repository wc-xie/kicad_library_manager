"""
AppConfig — JSON-persisted application settings.
"""
from __future__ import annotations

import json
from pathlib import Path

_DEFAULT_CONFIG_PATH = Path.home() / ".config" / "kicad_library_manager" / "config.json"

_DEFAULTS = {
    "library_root": str(Path.home() / "Documents" / "KiCad Library"),
    "kicad_sym_lib_name": "MyLibrary",
    "path_variable_name": "KLM_ROOT",
    "archive_zips": True,
}


class AppConfig:
    """Persistent application configuration backed by JSON."""

    def __init__(self, config_path: Path = _DEFAULT_CONFIG_PATH):
        self._path = config_path
        self._data: dict = dict(_DEFAULTS)
        self._load()

    # ------------------------------------------------------------------ #
    # Properties
    # ------------------------------------------------------------------ #

    @property
    def library_root(self) -> Path:
        return Path(self._data["library_root"])

    @library_root.setter
    def library_root(self, value: Path | str) -> None:
        self._data["library_root"] = str(value)

    @property
    def kicad_sym_lib_name(self) -> str:
        return self._data["kicad_sym_lib_name"]

    @kicad_sym_lib_name.setter
    def kicad_sym_lib_name(self, value: str) -> None:
        self._data["kicad_sym_lib_name"] = value

    @property
    def path_variable_name(self) -> str:
        return self._data["path_variable_name"]

    @path_variable_name.setter
    def path_variable_name(self, value: str) -> None:
        self._data["path_variable_name"] = value

    @property
    def archive_zips(self) -> bool:
        return bool(self._data.get("archive_zips", True))

    @archive_zips.setter
    def archive_zips(self, value: bool) -> None:
        self._data["archive_zips"] = value

    # ------------------------------------------------------------------ #
    # Persistence
    # ------------------------------------------------------------------ #

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._data, indent=2), encoding="utf-8")

    def _load(self) -> None:
        if self._path.exists():
            try:
                stored = json.loads(self._path.read_text(encoding="utf-8"))
                self._data.update(stored)
            except Exception:
                pass  # Use defaults on any parse error
