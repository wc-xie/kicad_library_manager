"""
S-expression parser for KiCad file formats.

Handles all three KiCad format generations:
  - 20211014  (KiCad 6, compact flat style)
  - 20231120  (KiCad 8, indented style)
  - 20241229  (KiCad 9, indented with uuid, quoted layer names)

The parsed tree is a nested structure:
  SExp = Q | str | list[SExp]

  Q is a str subclass that marks atoms which were originally quoted in the
  source file. The serializer always outputs Q instances with surrounding
  double-quotes, preserving round-trip fidelity for pin numbers, layer names,
  property values, etc. All comparison / string operations on Q work exactly
  like regular str.

Lists always have at least one element (the keyword/tag as a string).
"""
from __future__ import annotations

from typing import Union


# ------------------------------------------------------------------ #
# Quoted atom marker
# ------------------------------------------------------------------ #

class Q(str):
    """
    A str subclass indicating the atom was originally double-quoted in the
    KiCad source file.  The serializer always outputs Q atoms with quotes.

    All str operations (==, startswith, split, etc.) work transparently.
    """
    __slots__ = ()

    def __repr__(self) -> str:
        return f'Q({str.__repr__(self)})'


SExp = Union[Q, str, "list[SExp]"]


class SExpParseError(Exception):
    pass


def _q(s: str) -> Q:
    """Convenience constructor."""
    return Q(s)


# ------------------------------------------------------------------ #
# Parser
# ------------------------------------------------------------------ #

class SExpParser:
    """Parse and serialize KiCad S-expression files."""

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def parse(self, text: str) -> list[SExp]:
        """
        Parse file text. Returns a list of top-level S-expressions.
        For a .kicad_sym file this list has one item: (kicad_symbol_lib ...).
        For a .kicad_mod file this list has one item: (footprint ...).
        """
        tokens = self._tokenize(text)
        results: list[SExp] = []
        pos = 0
        while pos < len(tokens):
            node, pos = self._build_tree(tokens, pos)
            results.append(node)
        return results

    def serialize(self, tree: list[SExp], indent: int = 0) -> str:
        """
        Serialize back to modern KiCad-style indented text.
        `tree` is a list of top-level S-expressions (as returned by parse).
        """
        parts = []
        for node in tree:
            parts.append(self._serialize_node(node, indent))
        return "\n".join(parts) + "\n"

    # ------------------------------------------------------------------ #
    # Tokenizer
    # ------------------------------------------------------------------ #

    def _tokenize(self, text: str) -> list:
        """
        Returns a flat list of tokens.  Quoted atoms are returned as Q
        instances; unquoted atoms and punctuation as plain str.
        """
        tokens: list = []
        buf: list[str] = []
        i = 0
        n = len(text)

        while i < n:
            ch = text[i]

            if ch == '(':
                if buf:
                    tokens.append("".join(buf))
                    buf = []
                tokens.append("(")
                i += 1

            elif ch == ')':
                if buf:
                    tokens.append("".join(buf))
                    buf = []
                tokens.append(")")
                i += 1

            elif ch == '"':
                # Quoted string — collect until closing unescaped quote
                if buf:
                    tokens.append("".join(buf))
                    buf = []
                s: list[str] = []
                i += 1  # skip opening quote
                while i < n:
                    c = text[i]
                    if c == '\\' and i + 1 < n:
                        nxt = text[i + 1]
                        if nxt == 'n':
                            s.append('\n')
                        elif nxt == 't':
                            s.append('\t')
                        elif nxt == '"':
                            s.append('"')
                        elif nxt == '\\':
                            s.append('\\')
                        else:
                            s.append('\\')
                            s.append(nxt)
                        i += 2
                    elif c == '"':
                        i += 1  # skip closing quote
                        break
                    else:
                        s.append(c)
                        i += 1
                # Store as Q to mark that it was originally quoted
                tokens.append(Q("".join(s)))

            elif ch == ';':
                # Line comment — skip to end of line
                if buf:
                    tokens.append("".join(buf))
                    buf = []
                while i < n and text[i] != '\n':
                    i += 1

            elif ch in (' ', '\t', '\r', '\n'):
                if buf:
                    tokens.append("".join(buf))
                    buf = []
                i += 1

            else:
                buf.append(ch)
                i += 1

        if buf:
            tokens.append("".join(buf))

        return tokens

    # ------------------------------------------------------------------ #
    # Tree builder
    # ------------------------------------------------------------------ #

    def _build_tree(self, tokens: list, pos: int) -> tuple[SExp, int]:
        tok = tokens[pos]

        if isinstance(tok, Q):
            return tok, pos + 1
        if tok == "(":
            pos += 1  # consume '('
            items: list[SExp] = []
            while pos < len(tokens) and (isinstance(tokens[pos], Q) or tokens[pos] != ")"):
                node, pos = self._build_tree(tokens, pos)
                items.append(node)
            if pos >= len(tokens):
                raise SExpParseError("Unexpected end of input — missing ')'")
            pos += 1  # consume ')'
            return items, pos

        elif tok == ")":
            raise SExpParseError(f"Unexpected ')' at token position {pos}")

        else:
            # Atom — Q or plain str, stored as-is
            return tok, pos + 1

    # ------------------------------------------------------------------ #
    # Serializer
    # ------------------------------------------------------------------ #

    _ALWAYS_VERTICAL = frozenset([
        "kicad_symbol_lib",
        "symbol",
        "footprint",
        "kicad_pcb",
        "schematic",
    ])

    def _serialize_node(self, node: SExp, depth: int) -> str:
        if isinstance(node, str):   # covers both Q and plain str
            return self._quote_atom(node)

        # It's a list
        if not node:
            return "()"

        tag = node[0] if isinstance(node[0], str) else ""

        # Decide inline vs vertical
        inline = self._try_inline(node, tag)
        if inline is not None:
            return inline

        # Vertical layout
        tab = "\t" * (depth + 1)
        close_tab = "\t" * depth
        parts = [self._serialize_node(node[0], depth + 1)]  # tag
        for child in node[1:]:
            parts.append(f"\n{tab}" + self._serialize_node(child, depth + 1))
        return "(" + "".join(parts) + f"\n{close_tab})"

    def _try_inline(self, items: list[SExp], tag: str) -> str | None:
        """
        Return inline serialization if appropriate, else None.
        Forces vertical for known block-level tags or if result is too long.
        """
        if tag in self._ALWAYS_VERTICAL:
            return None

        # Check all children are atoms (strings)
        for item in items:
            if isinstance(item, list):
                return None  # has sub-lists → vertical

        # All atoms — check length
        parts = [self._quote_atom(a) for a in items]  # type: ignore[arg-type]
        inline = "(" + " ".join(parts) + ")"
        if len(inline) <= 100:
            return inline
        return None

    def _quote_atom(self, s: str) -> str:
        """
        Serialize one atom.

        - Q instances (originally quoted): always output with surrounding quotes.
        - Plain str (originally unquoted keywords/tags): quote only if the
          string contains characters that require quoting.
        """
        if isinstance(s, Q):
            escaped = (
                str(s)
                .replace("\\", "\\\\")
                .replace('"', '\\"')
                .replace("\n", "\\n")
            )
            return f'"{escaped}"'

        # Plain (unquoted) atom
        if not s:
            return '""'
        needs = any(c in s for c in ' \t\n\r()"\\')
        if needs:
            escaped = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            return f'"{escaped}"'
        return s


# ------------------------------------------------------------------ #
# SExpQuery — stateless helpers for reading/mutating trees
# ------------------------------------------------------------------ #

class SExpQuery:
    """Stateless query and mutation helpers for S-expression trees."""

    @staticmethod
    def find_first(node: list, tag: str) -> list | None:
        """Search direct children of node for a list whose first element == tag."""
        for child in node:
            if isinstance(child, list) and child and child[0] == tag:
                return child
        return None

    @staticmethod
    def find_all(node: list, tag: str) -> list[list]:
        """All direct children whose first element == tag."""
        return [
            child for child in node
            if isinstance(child, list) and child and child[0] == tag
        ]

    @staticmethod
    def get_property_value(node: list, key: str) -> str | None:
        """
        Find (property "key" "value" ...) and return value (always at index 2).
        Works for both old format (id N) and new format (effects ...) variants.
        Returns a plain str (strips Q wrapper for the caller's convenience).
        """
        for child in node:
            if (isinstance(child, list)
                    and len(child) >= 3
                    and child[0] == "property"
                    and child[1] == key):
                return str(child[2])   # plain str, not Q
        return None

    @staticmethod
    def set_property_value(node: list, key: str, new_value: str) -> bool:
        """
        Find property and update its value in-place as a Q (quoted) string.
        Returns True if found and updated, False if not found.
        """
        for child in node:
            if (isinstance(child, list)
                    and len(child) >= 3
                    and child[0] == "property"
                    and child[1] == key):
                child[2] = Q(new_value)
                return True
        return False

    @staticmethod
    def get_or_create_property(node: list, key: str, default_value: str = "") -> list:
        """
        Return existing property list, or create a minimal one and append it.
        """
        for child in node:
            if (isinstance(child, list)
                    and len(child) >= 3
                    and child[0] == "property"
                    and child[1] == key):
                return child
        # Create minimal property node with Q-wrapped strings
        prop: list = [
            "property", Q(key), Q(default_value),
            ["at", "0", "0", "0"],
            ["effects", ["font", ["size", "1.27", "1.27"]], ["hide", "yes"]],
        ]
        node.append(prop)
        return prop

    @staticmethod
    def remove_all(parent: list, tag: str) -> int:
        """Remove all direct children matching tag. Returns count removed."""
        to_remove = [
            child for child in parent
            if isinstance(child, list) and child and child[0] == tag
        ]
        for item in to_remove:
            parent.remove(item)
        return len(to_remove)

    @staticmethod
    def get_model_node(footprint_node: list) -> list | None:
        """Find (model ...) in a footprint node."""
        return SExpQuery.find_first(footprint_node, "model")

    @staticmethod
    def build_model_node(path_str: str) -> list:
        """
        Build a (model ...) S-expression node with default transform.
        The path is Q-wrapped so it serializes with surrounding quotes.
        """
        return [
            "model", Q(path_str),
            ["offset", ["xyz", "0", "0", "0"]],
            ["scale", ["xyz", "1", "1", "1"]],
            ["rotate", ["xyz", "0", "0", "0"]],
        ]
