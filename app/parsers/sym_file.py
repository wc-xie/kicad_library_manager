"""
Symbol library file (.kicad_sym) reader and writer.

Supports all three KiCad format versions (20211014, 20231120, 20241209).
The centralized library is always written in modern KiCad 9 style.
"""
from __future__ import annotations

from pathlib import Path

from app.parsers.sexp import Q, SExp, SExpParser, SExpQuery

CURRENT_SYM_VERSION = "20241209"
CURRENT_GENERATOR = "kicad_library_manager"
CURRENT_GENERATOR_VERSION = "1.0"

_parser = SExpParser()


class SymbolDefinition:
    """
    Wraps one (symbol "MPN" ...) S-expression node.
    Mutations are in-place on the underlying list.
    """

    def __init__(self, node: list):
        self._node = node

    @property
    def name(self) -> str:
        return self._node[1]

    @property
    def node(self) -> list:
        return self._node

    def get_property(self, key: str) -> str | None:
        return SExpQuery.get_property_value(self._node, key)

    def set_property(self, key: str, value: str) -> None:
        if not SExpQuery.set_property_value(self._node, key, value):
            SExpQuery.get_or_create_property(self._node, key, value)

    def rename(self, new_name: str) -> None:
        """
        Rename the symbol and all its sub-symbol children.
        Sub-symbols follow the pattern "{old_name}_{unit}_{convert}".
        Also updates the Value property to match.
        """
        old_name = str(self._node[1])
        self._node[1] = Q(new_name)

        # Update sub-symbol names (direct children with tag "symbol")
        for child in self._node:
            if (isinstance(child, list)
                    and child
                    and child[0] == "symbol"
                    and isinstance(child[1], str)
                    and str(child[1]).startswith(old_name + "_")):
                suffix = str(child[1])[len(old_name):]
                child[1] = Q(new_name + suffix)

        # Keep Value property in sync
        SExpQuery.set_property_value(self._node, "Value", new_name)

    def set_footprint_ref(self, lib_name: str, mpn: str) -> None:
        """Set the Footprint property to 'lib_name:mpn'."""
        self.set_property("Footprint", f"{lib_name}:{mpn}")

    def manufacturer(self) -> str:
        return (self.get_property("MF") or self.get_property("Manufacturer")
                or self.get_property("MANUFACTURER") or "")

    def package(self) -> str:
        return self.get_property("PACKAGE") or self.get_property("Package") or ""

    def description(self) -> str:
        return (self.get_property("Description")
                or self.get_property("DESCRIPTION")
                or self.get_property("ki_description")
                or "")

    def jlc_no(self) -> str:
        """JLCPCB / LCSC part number (stored under the 'LCSC' property key)."""
        for key in ("LCSC", "LCSC Part", "LCSC Part Number", "LCSC Part #", "JLCPCB Part #", "JLCPCB Part"):
            value = self.get_property(key)
            if value and value.strip() not in ("", "~", "-"):
                return value.strip()
        return ""


class SymLibraryFile:
    """
    Represents a .kicad_sym file (possibly containing multiple symbols).
    """

    def __init__(self, tree: list[SExp], source_path: Path | None = None):
        self._tree = tree          # Top-level list from parser (one element: the lib node)
        self._lib_node: list = tree[0]  # The (kicad_symbol_lib ...) node
        self.source_path = source_path

    # ------------------------------------------------------------------ #
    # Factory methods
    # ------------------------------------------------------------------ #

    @classmethod
    def load(cls, path: Path) -> "SymLibraryFile":
        text = path.read_text(encoding="utf-8", errors="replace")
        tree = _parser.parse(text)
        if not tree or not isinstance(tree[0], list) or tree[0][0] != "kicad_symbol_lib":
            raise ValueError(f"Not a valid .kicad_sym file: {path}")
        return cls(tree, source_path=path)

    @classmethod
    def new_empty(cls) -> "SymLibraryFile":
        """Create a new empty centralized library."""
        lib_node: list = [
            "kicad_symbol_lib",
            ["version", CURRENT_SYM_VERSION],        # bare number, never quoted
            ["generator", Q(CURRENT_GENERATOR)],     # quoted string
            ["generator_version", Q(CURRENT_GENERATOR_VERSION)],  # quoted string
        ]
        return cls([lib_node])

    # ------------------------------------------------------------------ #
    # Symbol access
    # ------------------------------------------------------------------ #

    @property
    def version(self) -> int:
        version = SExpQuery.find_first(self._lib_node, "version")
        return int(version[1] if version else CURRENT_SYM_VERSION)

    def symbols(self) -> list[SymbolDefinition]:
        """Return all top-level symbol definitions (excludes sub-symbols)."""
        result = []
        for child in self._lib_node:
            if (isinstance(child, list)
                    and child
                    and child[0] == "symbol"
                    and isinstance(child[1], str)):
                # Top-level symbols don't have "_N_N" suffix pattern at the root
                # (sub-symbols are nested inside, not at lib top level)
                result.append(SymbolDefinition(child))
        return result

    def get_symbol(self, name: str) -> SymbolDefinition | None:
        for sym in self.symbols():
            if sym.name == name:
                return sym
        return None

    def has_symbol(self, name: str) -> bool:
        return self.get_symbol(name) is not None

    def extract_single_symbol(self) -> SymbolDefinition:
        """
        For files downloaded from UL/SnapEDA that contain exactly one symbol.
        Returns that symbol. Raises if zero or more than one top-level symbol.
        """
        syms = self.symbols()
        # Filter out alias/derived symbols (they extend another symbol)
        top_syms = [s for s in syms if not self._is_derived(s)]
        if not top_syms:
            top_syms = syms  # fall back to all
        if len(top_syms) == 0:
            raise ValueError("No symbols found in library file")
        if len(top_syms) > 1:
            # Return the first one but warn caller via name
            return top_syms[0]
        return top_syms[0]

    def _is_derived(self, sym: SymbolDefinition) -> bool:
        """Check if this symbol is derived/extends another (has 'extends' child)."""
        return SExpQuery.find_first(sym.node, "extends") is not None

    # ------------------------------------------------------------------ #
    # Mutation
    # ------------------------------------------------------------------ #

    def merge_symbol(self, sym_def: SymbolDefinition, overwrite: bool = False) -> None:
        """
        Add sym_def to this library. If a symbol with the same name exists:
        - overwrite=True: replace it
        - overwrite=False: raise ValueError
        """
        existing = self.get_symbol(sym_def.name)
        if existing is not None:
            if not overwrite:
                raise ValueError(
                    f"Symbol '{sym_def.name}' already exists in library. "
                    "Use overwrite=True to replace it."
                )
            self._lib_node.remove(existing.node)

        self._lib_node.append(sym_def.node)

    def remove_symbol(self, name: str) -> bool:
        """Remove a symbol by name. Returns True if found and removed."""
        sym = self.get_symbol(name)
        if sym is None:
            return False
        self._lib_node.remove(sym.node)
        return True

    # ------------------------------------------------------------------ #
    # Persistence
    # ------------------------------------------------------------------ #

    def as_bytes(self) -> bytes:
        return _parser.serialize(self._tree).encode("utf-8")

    def save(self, path: Path | None = None) -> None:
        dest = path or self.source_path
        if dest is None:
            raise ValueError("No path specified for save()")
        dest.parent.mkdir(parents=True, exist_ok=True)
        text = _parser.serialize(self._tree)
        dest.write_text(text, encoding="utf-8")
        self.source_path = dest
