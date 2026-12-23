"""Lightweight package previews. STEP shows topological edges, not a solid render."""
from __future__ import annotations

import math
import re

from PySide6.QtCore import QLineF, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from app.parsers.mod_file import FootprintFile
from app.parsers.sexp import SExpQuery as Q
from app.parsers.sym_file import SymLibraryFile


def _xy(n):
    return float(n[1]), float(n[2])


def _lines(shape, offset=(0., 0.), angle=0.):
    a = math.radians(angle)
    def transform(pt):
        x, y = pt
        return (offset[0] + math.cos(a)*x - math.sin(a)*y,
                offset[1] + math.sin(a)*x + math.cos(a)*y, 0.)
    return [(transform(s), transform(t)) for s, t in zip(shape, shape[1:])]


def _box(x, y, w, h):
    return [(x,y), (x+w,y), (x+w,y+h), (x,y+h), (x,y)]


def planar(asset):
    segments = []
    if asset.kind == "symbol":
        sym = SymLibraryFile.load(asset.path).extract_single_symbol()
        units = [sym.node, *Q.find_all(sym.node, "symbol")]
    else:
        units = [FootprintFile.load(asset.path).node]
    for unit in units:
        for node in unit:
            if not isinstance(node, list) or not node:
                continue
            tag = node[0]
            if tag == "pin":
                pos = Q.find_first(node, "at")
                if pos and (length := Q.find_first(node, "length")):
                    segments += _lines([(0,0), (float(length[1]),0)], _xy(pos),
                                       float(pos[3]) if len(pos) > 3 else 0)
            elif tag == "pad":
                pos = Q.find_first(node, "at")
                w, h = _xy(Q.find_first(node, "size"))
                segments += _lines(_box(-w/2, -h/2, w, h), _xy(pos),
                                   -float(pos[3]) if len(pos) > 3 else 0)
            elif tag in ("rectangle", "fp_rect", "fp_line"):
                x, y = _xy(Q.find_first(node, "start"))
                u, v = _xy(Q.find_first(node, "end"))
                segments += _lines([(x,y),(u,v)] if tag == "fp_line" else _box(x,y,u-x,v-y))
            elif tag in ("polyline", "fp_poly"):
                segments += _lines([_xy(pt) for pt in Q.find_all(Q.find_first(node, "pts"), "xy")])
            elif tag in ("circle", "fp_circle"):
                x, y = _xy(Q.find_first(node, "center"))
                if tag == "circle":
                    r = float(Q.find_first(node, "radius")[1])
                else:
                    r = math.dist((x, y), _xy(Q.find_first(node, "end")))
                segments += _lines([(x+r*math.cos(i*math.pi/12), y+r*math.sin(i*math.pi/12))
                                    for i in range(25)])
    return segments


def wireframe(path):
    points, vertices, edges = {}, {}, []
    # Stream records so a large STEP file never becomes a text document on the GUI thread.
    chunk = b""
    with path.open("rb") as src:
        while block := src.read(65536):
            records = (chunk + block).split(b";")
            chunk = records.pop()[-65536:]
            for record in records:
                if b"CARTESIAN_POINT" in record:
                    match = re.search(rb"#(\d+)\s*=\s*CARTESIAN_POINT\s*\([^,]*,\s*\(([^()]+)\)", record)
                    if match:
                        coords = match[2].split(b",")
                        if len(coords) == 3:
                            points[match[1]] = tuple(map(float, coords))
                elif b"VERTEX_POINT" in record:
                    ids = re.findall(rb"#(\d+)", record)
                    if len(ids) == 2:
                        vertices[ids[0]] = ids[1]
                elif b"EDGE_CURVE" in record:
                    ids = re.findall(rb"#(\d+)", record)
                    if len(ids) >= 3:
                        edges.append((ids[1], ids[2]))
    return [(points[vertices[a]], points[vertices[b]]) for a,b in edges
            if vertices.get(a) in points and vertices.get(b) in points and a != b][:40000]


class Drawing(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(226, 148)
        self.lines = []
        self.model = False
        self.symbol = False
        self.angle = .65
        self.setToolTip("Schematic outline, pad layout or approximate STEP edges. Drag a model to rotate.")

    def show_asset(self, asset, lines=None):
        self.model = bool(asset and asset.kind == "model")
        self.symbol = bool(asset and asset.kind == "symbol")
        self.lines = lines or []
        self.update()

    def mouseMoveEvent(self, event):
        if self.model:
            self.angle = event.position().x() / self.width() * math.tau
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#162438"))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor("#80dbc9" if self.model else "#ffc477"), 1.3))
            if not self.lines:
                painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No geometry to preview")
                return
            c, s = math.cos(self.angle), math.sin(self.angle)
            def project(pt):
                x,y,z = pt
                if self.model:
                    return (x*c-y*s, .53*(x*s+y*c)-.85*z)
                return x, -y if self.symbol else y
            edges = [(project(a), project(b)) for a,b in self.lines]
            xs, ys = zip(*(pt for pair in edges for pt in pair))
            dx, dy = max(xs)-min(xs), max(ys)-min(ys)
            scale = min((self.width()-32)/max(.01,dx), (self.height()-32)/max(.01,dy))
            cx, cy = self.width()/2, self.height()/2
            mx, my = min(xs)+dx/2, min(ys)+dy/2
            def screen(p):
                return QPointF(cx+(p[0]-mx)*scale, cy+(p[1]-my)*scale)
            painter.drawLines([QLineF(screen(a), screen(b)) for a,b in edges])
        finally:
            painter.end()
