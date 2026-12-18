"""
ComponentMetadata — groups and project associations for library components.

Stored in {library_root}/metadata.json.  Keyed by MPN.  No changes to
.kicad_sym files are needed; this is a parallel metadata store.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

_DEFAULT_GROUPS = ["MCU", "Sensor", "Power", "Connector", "Passive", "Crystal", "RF", "Other"]


class ComponentMetadata:
    """
    Persisted group and project associations for every component in the library.

    Structure on disk:
    {
      "groups": ["MCU", "Sensor", ...],
      "projects": [{"id": "uuid", "name": "...", "description": "..."}, ...],
      "components": {
        "DEMO-MCU": {"groups": ["MCU"], "projects": ["uuid1"]},
        ...
      }
    }
    """

    def __init__(self, path: Path):
        self.path = path
        self.load_error = ""
        self._extra = {}
        self.groups: list[str] = []
        self.projects: list[dict] = []          # [{id, name, description}]
        self.components: dict[str, dict] = {}   # MPN → {groups, projects}
        self._load()

    # ------------------------------------------------------------------ #
    # Persistence
    # ------------------------------------------------------------------ #

    def _load(self) -> None:
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._extra = {k: v for k, v in data.items() if k not in ("groups", "projects", "components")}
                self.groups = data.get("groups", list(_DEFAULT_GROUPS))
                self.projects = data.get("projects", [])
                self.components = data.get("components", {})
                return
            except Exception as exc:
                self.load_error = str(exc)
        # First time — seed default groups
        self.groups = list(_DEFAULT_GROUPS)
        self.projects = []
        self.components = {}

    def save(self, path: Path | None = None) -> None:
        if self.load_error:
            raise ValueError(f"Cannot safely update {self.path.name}. {self.load_error}")
        dest = path or self.path
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = {
            **self._extra,
            "groups": self.groups,
            "projects": self.projects,
            "components": self.components,
        }
        dest.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    # ------------------------------------------------------------------ #
    # Group CRUD
    # ------------------------------------------------------------------ #

    def add_group(self, name: str) -> bool:
        """Add a new group. Returns False if it already exists."""
        if name in self.groups:
            return False
        self.groups.append(name)
        return True

    def remove_group(self, name: str) -> None:
        """Remove a group and strip it from all components."""
        if name in self.groups:
            self.groups.remove(name)
        for comp in self.components.values():
            grps = comp.get("groups", [])
            if name in grps:
                grps.remove(name)

    def rename_group(self, old: str, new: str) -> bool:
        """Rename a group. Returns False if old doesn't exist or new already exists."""
        if old not in self.groups or (new in self.groups and new != old):
            return False
        idx = self.groups.index(old)
        self.groups[idx] = new
        for comp in self.components.values():
            grps = comp.get("groups", [])
            if old in grps:
                grps[grps.index(old)] = new
        return True

    def get_groups_for(self, mpn: str) -> list[str]:
        return list(self.components.get(mpn, {}).get("groups", []))

    def set_groups_for(self, mpn: str, groups: list[str]) -> None:
        entry = self.components.setdefault(mpn, {})
        entry["groups"] = [g for g in groups if g in self.groups]
        self._clean(mpn)

    # ------------------------------------------------------------------ #
    # Project CRUD
    # ------------------------------------------------------------------ #

    def add_project(self, name: str, description: str = "") -> str:
        """Create a new project. Returns its generated ID."""
        pid = str(uuid.uuid4())[:8]
        self.projects.append({"id": pid, "name": name, "description": description})
        return pid

    def remove_project(self, pid: str) -> None:
        """Remove a project and strip it from all components."""
        self.projects = [p for p in self.projects if p["id"] != pid]
        for comp in self.components.values():
            projs = comp.get("projects", [])
            if pid in projs:
                projs.remove(pid)

    def rename_project(self, pid: str, name: str, description: str | None = None) -> bool:
        proj = self.get_project(pid)
        if proj is None:
            return False
        proj["name"] = name
        if description is not None:
            proj["description"] = description
        return True

    def get_project(self, pid: str) -> dict | None:
        for p in self.projects:
            if p["id"] == pid:
                return p
        return None

    def get_project_by_name(self, name: str) -> dict | None:
        for p in self.projects:
            if p["name"] == name:
                return p
        return None

    def get_projects_for(self, mpn: str) -> list[str]:
        """Return list of project IDs for this component."""
        return list(self.components.get(mpn, {}).get("projects", []))

    def get_project_names_for(self, mpn: str) -> list[str]:
        """Return project names (for display) for this component."""
        ids = self.get_projects_for(mpn)
        names = []
        for pid in ids:
            p = self.get_project(pid)
            if p:
                names.append(p["name"])
        return names

    def set_projects_for(self, mpn: str, pids: list[str]) -> None:
        valid_ids = {p["id"] for p in self.projects}
        entry = self.components.setdefault(mpn, {})
        entry["projects"] = [pid for pid in pids if pid in valid_ids]
        self._clean(mpn)

    def get_components_for_project(self, pid: str) -> list[str]:
        """Return list of MPNs in the given project."""
        return [
            mpn for mpn, data in self.components.items()
            if pid in data.get("projects", [])
        ]

    def get_components_for_group(self, group: str) -> list[str]:
        """Return list of MPNs in the given group."""
        return [
            mpn for mpn, data in self.components.items()
            if group in data.get("groups", [])
        ]

    # ------------------------------------------------------------------ #
    # Cleanup
    # ------------------------------------------------------------------ #

    def purge_mpn(self, mpn: str) -> None:
        """Remove all metadata for a deleted component."""
        self.components.pop(mpn, None)

    def _clean(self, mpn: str) -> None:
        """Remove empty entries."""
        entry = self.components.get(mpn, {})
        if not any(entry.values()):
            self.components.pop(mpn, None)
