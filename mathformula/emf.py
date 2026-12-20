"""Convert the vector SVG produced by dvisvgm into a transparent EMF.

Only the SVG subset emitted by dvisvgm for TeX formulas is supported:
paths, uses, rects, transforms, and fill colours.  All glyphs are already
outlines because dvisvgm is called with ``--no-fonts``; no text or font
records end up in the EMF.

Coordinates are written at 1200 dpi, so one EMF device unit is 1/1200 inch
and the physical page size is exactly the SVG page size.
"""
from __future__ import annotations

import math
import re
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

DPI = 1200
EMF_SIGNATURE = 0x464D4520
EMR_POLYBEZIERTO = 5
EMR_POLYLINETO = 6
EMR_EOF = 14
EMR_SETMAPMODE = 17
EMR_SETBKMODE = 18
EMR_SETPOLYFILLMODE = 19
EMR_SETROP2 = 20
EMR_MOVETOEX = 27
EMR_SELECTOBJECT = 37
EMR_CREATEBRUSHINDIRECT = 39
EMR_BEGINPATH = 59
EMR_ENDPATH = 60
EMR_CLOSEFIGURE = 61
EMR_FILLPATH = 62

STOCK_NULL_PEN = 0x80000008
BS_SOLID = 0
MM_TEXT = 1
TRANSPARENT = 1
WINDING = 2
ALTERNATE = 1
R2_COPYPEN = 13

_NUM_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")
_TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtZz]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")


@dataclass
class Subpath:
    start: tuple[float, float]
    segments: list[tuple] = field(default_factory=list)
    closed: bool = False


def _floats(s: str) -> list[float]:
    return [float(x) for x in _NUM_RE.findall(s)]


def parse_path(d: str) -> list[Subpath]:
    tokens = _TOKEN_RE.findall(d)
    i = 0
    cmd = None
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    last_ctrl = None
    last_cmd = None
    subpaths: list[Subpath] = []
    current: Subpath | None = None

    def new_subpath(pt):
        nonlocal current, start, last_ctrl
        current = Subpath(pt)
        subpaths.append(current)
        start = pt
        last_ctrl = None

    def ensure_subpath():
        nonlocal current
        if current is None:
            current = Subpath(cur)
            subpaths.append(current)

    def read_point():
        nonlocal i
        x, y = float(tokens[i]), float(tokens[i + 1])
        i += 2
        return x, y

    while i < len(tokens):
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd in "Zz":
                if current is not None:
                    current.closed = True
                cur = start
                last_ctrl = None
                last_cmd = "Z"
                continue
        elif cmd is None:
            raise ValueError("path data starts without a command")
        else:
            # implicit repetition of the previous command
            if cmd in "Mm":
                cmd = "L" if cmd == "M" else "l"

        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = cur if rel else (0.0, 0.0)

        if c == "M":
            x, y = read_point()
            p = (ox + x, oy + y) if rel else (x, y)
            new_subpath(p)
            cur = p
            last_ctrl = None
            last_cmd = "M"
        elif c == "L":
            x, y = read_point()
            p = (ox + x, oy + y) if rel else (x, y)
            ensure_subpath()
            current.segments.append(("L", p))
            cur = p
            last_ctrl = None
            last_cmd = "L"
        elif c == "H":
            x = float(tokens[i]); i += 1
            p = (cur[0] + x if rel else x, cur[1])
            ensure_subpath()
            current.segments.append(("L", p))
            cur = p
            last_ctrl = None
            last_cmd = "H"
        elif c == "V":
            y = float(tokens[i]); i += 1
            p = (cur[0], cur[1] + y if rel else y)
            ensure_subpath()
            current.segments.append(("L", p))
            cur = p
            last_ctrl = None
            last_cmd = "V"
        elif c == "C":
            p1 = read_point(); p2 = read_point(); p3 = read_point()
            if rel:
                p1 = (cur[0] + p1[0], cur[1] + p1[1])
                p2 = (cur[0] + p2[0], cur[1] + p2[1])
                p3 = (cur[0] + p3[0], cur[1] + p3[1])
            ensure_subpath()
            current.segments.append(("C", p1, p2, p3))
            last_ctrl = p2
            cur = p3
            last_cmd = "C"
        elif c == "S":
            p2 = read_point(); p3 = read_point()
            if rel:
                p2 = (cur[0] + p2[0], cur[1] + p2[1])
                p3 = (cur[0] + p3[0], cur[1] + p3[1])
            if last_cmd in ("C", "S") and last_ctrl is not None:
                p1 = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1])
            else:
                p1 = cur
            ensure_subpath()
            current.segments.append(("C", p1, p2, p3))
            last_ctrl = p2
            cur = p3
            last_cmd = "S"
        elif c == "Q":
            q = read_point(); p3 = read_point()
            if rel:
                q = (cur[0] + q[0], cur[1] + q[1])
                p3 = (cur[0] + p3[0], cur[1] + p3[1])
            p1 = (cur[0] + 2 / 3 * (q[0] - cur[0]), cur[1] + 2 / 3 * (q[1] - cur[1]))
            p2 = (p3[0] + 2 / 3 * (q[0] - p3[0]), p3[1] + 2 / 3 * (q[1] - p3[1]))
            ensure_subpath()
            current.segments.append(("C", p1, p2, p3))
            last_ctrl = q
            cur = p3
            last_cmd = "Q"
        elif c == "T":
            p3 = read_point()
            if rel:
                p3 = (cur[0] + p3[0], cur[1] + p3[1])
            if last_cmd in ("Q", "T") and last_ctrl is not None:
                q = (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1])
            else:
                q = cur
            p1 = (cur[0] + 2 / 3 * (q[0] - cur[0]), cur[1] + 2 / 3 * (q[1] - cur[1]))
            p2 = (p3[0] + 2 / 3 * (q[0] - p3[0]), p3[1] + 2 / 3 * (q[1] - p3[1]))
            ensure_subpath()
            current.segments.append(("C", p1, p2, p3))
            last_ctrl = q
            cur = p3
            last_cmd = "T"
        else:
            raise ValueError(f"unsupported SVG path command: {cmd}")

    return subpaths


def _matrix_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply(m, p):
    a, b, c, d, e, f = m
    x, y = p
    return (a * x + c * y + e, b * x + d * y + f)


def _parse_transform(s: str | None):
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    if not s:
        return m
    for name, args in re.findall(r"([A-Za-z]+)\s*\(([^)]*)\)", s):
        vals = _floats(args)
        if name == "matrix":
            t = tuple(vals[:6])
        elif name == "translate":
            t = (1.0, 0.0, 0.0, 1.0, vals[0], vals[1] if len(vals) > 1 else 0.0)
        elif name == "scale":
            sx = vals[0]
            sy = vals[1] if len(vals) > 1 else sx
            t = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif name == "rotate":
            angle = math.radians(vals[0])
            ca, sa = math.cos(angle), math.sin(angle)
            t = (ca, sa, -sa, ca, 0.0, 0.0)
            if len(vals) >= 3:
                cx, cy = vals[1], vals[2]
                t = _matrix_mul(
                    _matrix_mul((1, 0, 0, 1, cx, cy), t), (1, 0, 0, 1, -cx, -cy)
                )
        elif name == "skewX":
            t = (1.0, 0.0, math.tan(math.radians(vals[0])), 1.0, 0.0, 0.0)
        elif name == "skewY":
            t = (1.0, math.tan(math.radians(vals[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            raise ValueError(f"unsupported SVG transform: {name}")
        m = _matrix_mul(m, t)
    return m


def _parse_length_pt(s: str | None) -> float | None:
    if not s:
        return None
    m = re.match(r"\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-zA-Z%]*)", s)
    if not m:
        return None
    value = float(m.group(1))
    unit = m.group(2).lower()
    if unit in ("", "px"):
        return value * 0.75
    if unit in ("pt",):
        return value
    if unit in ("pc",):
        return value * 12.0
    if unit in ("in",):
        return value * 72.0
    if unit in ("mm",):
        return value * 72.0 / 25.4
    if unit in ("cm",):
        return value * 72.0 / 2.54
    if unit in ("q",):
        return value * 72.0 / 101.6
    raise ValueError(f"unsupported SVG length unit: {unit}")


@dataclass
class Shape:
    subpaths: list[Subpath]
    fill_rule: str = "nonzero"
    transform: tuple = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    color: tuple | None = None


NAMED_COLORS = {
    "black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0),
    "green": (0, 128, 0), "lime": (0, 255, 0), "blue": (0, 0, 255),
    "cyan": (0, 255, 255), "aqua": (0, 255, 255), "magenta": (255, 0, 255),
    "fuchsia": (255, 0, 255), "yellow": (255, 255, 0), "gray": (128, 128, 128),
    "grey": (128, 128, 128), "silver": (192, 192, 192), "maroon": (128, 0, 0),
    "olive": (128, 128, 0), "navy": (0, 0, 128), "purple": (128, 0, 128),
    "teal": (0, 128, 128), "orange": (255, 165, 0), "brown": (165, 42, 42),
    "pink": (255, 192, 203),
}


def css_color(value: str | None) -> tuple | None:
    if not value:
        return None
    v = value.strip().lower()
    if v == "none":
        return None
    if v.startswith("#"):
        h = v[1:]
        if len(h) == 3 and all(c in "0123456789abcdef" for c in h):
            return tuple(int(c * 2, 16) for c in h)
        if len(h) == 6 and all(c in "0123456789abcdef" for c in h):
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        return None
    m = re.fullmatch(r"rgb\(\s*([\d.]+)%?\s*,\s*([\d.]+)%?\s*,\s*([\d.]+)%?\s*\)", v)
    if m:
        vals = [float(x) for x in m.groups()]
        if "%" in v:
            vals = [x * 2.55 for x in vals]
        return tuple(max(0, min(255, int(round(x)))) for x in vals)
    return NAMED_COLORS.get(v)


class EmfWriter:
    def __init__(self, color=(0, 0, 0)):
        self.records: list[bytes] = []
        self.color = color
        self.brushes: dict[tuple, int] = {}
        self.next_handle = 1
        self.record_count = 1  # header, filled in finish

    def _rec(self, typ: int, payload: bytes = b""):
        self.records.append(struct.pack("<II", typ, 8 + len(payload)) + payload)
        self.record_count += 1

    @staticmethod
    def _point(p):
        return struct.pack("<ii", int(round(p[0])), int(round(p[1])))

    def init(self):
        # map mode = MM_TEXT
        self._rec(EMR_SETMAPMODE, struct.pack("<I", MM_TEXT))
        self._rec(EMR_SETBKMODE, struct.pack("<I", TRANSPARENT))
        self._rec(EMR_SETPOLYFILLMODE, struct.pack("<I", WINDING))
        self._rec(EMR_SETROP2, struct.pack("<I", R2_COPYPEN))
        self._rec(EMR_SELECTOBJECT, struct.pack("<I", STOCK_NULL_PEN))

    def _select_brush(self, color):
        brush = self.brushes.get(color)
        if brush is None:
            brush = self.next_handle
            self.next_handle += 1
            r, g, b = color
            colorref = r | (g << 8) | (b << 16)
            # EMRCREATEBRUSHINDIRECT: ihBrush, LOGBRUSH(style, color, hatch)
            self._rec(EMR_CREATEBRUSHINDIRECT, struct.pack("<IIII", brush, BS_SOLID, colorref, 0))
            self.brushes[color] = brush
        self._rec(EMR_SELECTOBJECT, struct.pack("<I", brush))

    def begin_path(self):
        self._rec(EMR_BEGINPATH)

    def end_and_fill(self, fill_rule: str = "nonzero"):
        self._rec(EMR_SETPOLYFILLMODE, struct.pack("<I", ALTERNATE if fill_rule == "evenodd" else WINDING))
        self._rec(EMR_ENDPATH)
        # rclBounds may be (0,0,-1,-1) for path records; use the same convention.
        self._rec(EMR_FILLPATH, struct.pack("<iiii", 0, 0, -1, -1))

    def moveto(self, p):
        self._rec(EMR_MOVETOEX, self._point(p))

    def lineto(self, points):
        if not points:
            return
        payload = struct.pack("<iiii", 0, 0, -1, -1) + struct.pack("<I", len(points))
        payload += b"".join(self._point(p) for p in points)
        self._rec(EMR_POLYLINETO, payload)

    def beziers(self, points):
        if not points:
            return
        payload = struct.pack("<iiii", 0, 0, -1, -1) + struct.pack("<I", len(points))
        payload += b"".join(self._point(p) for p in points)
        self._rec(EMR_POLYBEZIERTO, payload)

    def closepath(self):
        self._rec(EMR_CLOSEFIGURE)

    def write_shape(self, shape: Shape, transform):
        full = _matrix_mul(transform, shape.transform)
        self._select_brush(shape.color or self.color)
        self.begin_path()
        for sub in shape.subpaths:
            # transform points into device units
            def tp(p, full=full):
                return _apply(full, p)
            self.moveto(tp(sub.start))
            for seg in sub.segments:
                if seg[0] == "L":
                    self.lineto([tp(seg[1])])
                else:
                    self.beziers([tp(p) for p in seg[1:]])
            # Filling implicitly closes an open subpath, so always close it
            # explicitly; this also keeps the EMF path bracket tidy.
            self.closepath()
        self.end_and_fill(shape.fill_rule)

    def finish(self, width_pt: float, height_pt: float) -> bytes:
        # EOF
        eof = struct.pack("<II", EMR_EOF, 20) + struct.pack("<III", 0, 0, 20)
        self.records.append(eof)
        self.record_count += 1
        bounds_w = max(1, int(round(width_pt * DPI / 72.0)))
        bounds_h = max(1, int(round(height_pt * DPI / 72.0)))
        frame_w = max(1, int(round(width_pt * 100.0 / 72.0 * 25.4)))
        frame_h = max(1, int(round(height_pt * 100.0 / 72.0 * 25.4)))
        body = b"".join(self.records)
        nbytes = 108 + len(body)
        nrecords = self.record_count
        header = struct.pack("<II", 1, 108)
        header += struct.pack("<iiii", 0, 0, bounds_w, bounds_h)
        header += struct.pack("<iiii", 0, 0, frame_w, frame_h)
        header += struct.pack("<IIII", EMF_SIGNATURE, 0x10000, nbytes, nrecords)
        header += struct.pack("<HH", max(2, self.next_handle), 0)
        header += struct.pack("<III", 0, 0, 0)
        header += struct.pack("<iiii", 12000, 12000, 254, 254)
        header += struct.pack("<III", 0, 0, 0)
        header += struct.pack("<ii", 0, 0)
        assert len(header) == 108, len(header)
        return header + body


def svg_to_emf(svg_path: str | Path, emf_path: str | Path, color=(0, 0, 0)) -> dict:
    tree = ET.parse(svg_path)
    root = tree.getroot()
    width_pt = _parse_length_pt(root.attrib.get("width"))
    height_pt = _parse_length_pt(root.attrib.get("height"))
    viewbox = _floats(root.attrib.get("viewBox", ""))
    if len(viewbox) != 4:
        raise ValueError("SVG is missing a viewBox")
    vbx, vby, vbw, vbh = viewbox
    if width_pt is None:
        width_pt = vbw
    if height_pt is None:
        height_pt = vbh

    def local(tag):
        return tag.rsplit("}", 1)[-1]

    id_map = {}
    for e in root.iter():
        if "id" in e.attrib:
            id_map[e.attrib["id"]] = e

    shapes: list[Shape] = []
    evenodd = root.attrib.get("fill-rule") == "evenodd"

    def attr_fill(elem):
        fill = elem.attrib.get("fill")
        style = elem.attrib.get("style", "")
        if fill is None and "fill" in style:
            m = re.search(r"(?:^|;)\s*fill\s*:\s*([^;]+)", style)
            if m:
                fill = m.group(1).strip()
        return fill

    def handle_shapes(elem, transform, fill_rule, fill_color):
        tag = local(elem.tag)
        if tag in ("defs", "symbol", "clipPath", "mask", "title", "desc", "metadata"):
            return
        own_fill = attr_fill(elem)
        if own_fill is not None and own_fill.strip().lower() != "none":
            parsed = css_color(own_fill)
            if parsed is not None:
                fill_color = parsed
        if own_fill is not None and own_fill.strip().lower() == "none":
            fill_color = None
        if tag in ("g", "svg", "a", "switch"):
            tr = _matrix_mul(transform, _parse_transform(elem.attrib.get("transform")))
            fr = elem.attrib.get("fill-rule") or fill_rule
            for child in elem:
                handle_shapes(child, tr, fr, fill_color)
            return
        if tag == "use":
            href = elem.attrib.get("href") or elem.attrib.get("{http://www.w3.org/1999/xlink}href")
            if not href or not href.startswith("#"):
                return
            x = float(elem.attrib.get("x", "0") or 0)
            y = float(elem.attrib.get("y", "0") or 0)
            tr = _matrix_mul(transform, _parse_transform(elem.attrib.get("transform")))
            tr = _matrix_mul(tr, (1, 0, 0, 1, x, y))
            ref = id_map.get(href[1:])
            if ref is not None:
                if local(ref.tag) == "symbol":
                    # Cairo's SVG backend puts glyph outlines in <symbol>s.
                    for child in ref:
                        handle_shapes(child, tr, elem.attrib.get("fill-rule") or fill_rule, fill_color)
                else:
                    handle_shapes(ref, tr, elem.attrib.get("fill-rule") or fill_rule, fill_color)
            return
        if fill_color is None:
            return
        tr = _matrix_mul(transform, _parse_transform(elem.attrib.get("transform")))
        fr = elem.attrib.get("fill-rule") or fill_rule
        if tag == "path":
            d = elem.attrib.get("d", "")
            if not d.strip():
                return
            shapes.append(Shape(parse_path(d), fr, tr, fill_color))
        elif tag == "rect":
            x = float(elem.attrib.get("x", "0") or 0)
            y = float(elem.attrib.get("y", "0") or 0)
            w = float(elem.attrib.get("width", "0") or 0)
            h = float(elem.attrib.get("height", "0") or 0)
            sub = Subpath((x, y))
            sub.segments.extend([
                ("L", (x + w, y)),
                ("L", (x + w, y + h)),
                ("L", (x, y + h)),
            ])
            sub.closed = True
            shapes.append(Shape([sub], fr, tr, fill_color))
        elif tag in ("polygon", "polyline"):
            nums = _floats(elem.attrib.get("points", ""))
            pts = list(zip(nums[0::2], nums[1::2]))
            if pts:
                sub = Subpath(pts[0])
                sub.segments.extend(("L", p) for p in pts[1:])
                sub.closed = tag == "polygon"
                shapes.append(Shape([sub], fr, tr, fill_color))
        elif tag == "image":
            raise ValueError("SVG contains a raster image; expected vector output")
        # ignore unknown elements

    handle_shapes(root, (1, 0, 0, 1, 0, 0), "evenodd" if evenodd else "nonzero", color)
    if not shapes:
        raise ValueError("SVG 中没有可绘制的矢量路径。")

    # Convert page coordinates to device units, subtract viewBox origin.
    sx = width_pt / vbw
    sy = height_pt / vbh
    base = (DPI / 72.0 * sx, 0.0, 0.0, DPI / 72.0 * sy,
            -vbx * DPI / 72.0 * sx, -vby * DPI / 72.0 * sy)

    writer = EmfWriter(color)
    writer.init()
    for shape in shapes:
        writer.write_shape(shape, base)
    data = writer.finish(width_pt, height_pt)
    Path(emf_path).write_bytes(data)
    return {
        "width_pt": width_pt,
        "height_pt": height_pt,
        "shapes": len(shapes),
        "subpaths": sum(len(s.subpaths) for s in shapes),
        "bytes": len(data),
    }


if __name__ == "__main__":
    import sys
    info = svg_to_emf(sys.argv[1], sys.argv[2])
    print(info)
