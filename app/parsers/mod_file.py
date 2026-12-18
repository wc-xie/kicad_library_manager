"""
Footprint file (.kicad_mod) reader and writer.

Each .kicad_mod file contains exactly one footprint definition.
"""
from __future__ import annotations

from pathlib import Path

from app.parsers.sexp import Q, SExp, SExpParser, SExpQuery

_parser = SExpParser()


class FootprintFile:
    """
    Represents a single .kicad_mod footprint file.
    """

    def __init__(self, tree: list[SExp], source_path: Path | None = None):
        self._tree = tree
        self._fp_node: list = tree[0]  # The (footprint "NAME" ...) node
        self.source_path = source_path

    # ------------------------------------------------------------------ #
    # Factory methods
    # ------------------------------------------------------------------ #

    @classmethod
    def load(cls, path: Path) -> "FootprintFile":
        text = path.read_text(encoding="utf-8", errors="replace")
        tree = _parser.parse(text)
        if (len(tree) != 1 or not isinstance(tree[0], list) or len(tree[0]) < 2
                or tree[0][0] not in ("footprint", "module")):
            raise ValueError(f"Not a valid .kicad_mod file: {path}")
        return cls(tree, source_path=path)

    # ------------------------------------------------------------------ #
    # Properties
    # ------------------------------------------------------------------ #

    @property
    def name(self) -> str:
        return self._fp_node[1]

    @property
    def node(self) -> list:
        return self._fp_node

    # ------------------------------------------------------------------ #
    # Mutation
    # ------------------------------------------------------------------ #

    def rename(self, new_name: str) -> None:
        """Rename the footprint (updates node[1] and fp_text value references)."""
        self._fp_node[1] = Q(new_name)
        # Update fp_text value labels that match the old name pattern
        for child in self._fp_node:
            if (isinstance(child, list)
                    and child
                    and child[0] == "fp_text"
                    and len(child) >= 3
                    and child[1] == "value"):
                child[2] = Q(new_name)

    def set_model_path(self, path_str: str) -> None:
        """
        Set or replace the (model ...) stanza.
        The existing model node (if any) is replaced; if absent, one is added.
        """
        # Remove existing model nodes
        SExpQuery.remove_all(self._fp_node, "model")
        # Add new model node
        model_node = SExpQuery.build_model_node(path_str)
        self._fp_node.append(model_node)

    def relink_model(self, path_str: str) -> None:
        """Change only the path, retaining the model's placement and scale."""
        models = SExpQuery.find_all(self._fp_node, "model")
        if len(models) > 1:
            raise ValueError("Multiple models on this footprint. Link the STEP manually in KiCad.")
        if models:
            models[0][1] = Q(path_str)
        else:
            self.set_model_path(path_str)

    def get_model_path(self) -> str | None:
        model = SExpQuery.get_model_node(self._fp_node)
        if model is None or len(model) < 2:
            return None
        return model[1]

    # ------------------------------------------------------------------ #
    # Persistence
    # ------------------------------------------------------------------ #

    def save(self, path: Path | None = None) -> None:
        dest = path or self.source_path
        if dest is None:
            raise ValueError("No path specified for save()")
        dest.parent.mkdir(parents=True, exist_ok=True)
        text = _parser.serialize(self._tree)
        dest.write_text(text, encoding="utf-8")
        self.source_path = dest
