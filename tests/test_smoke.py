"""Smoke tests for the MathFormula rendering core.

Run from the project root:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import struct
import tempfile
import unittest
from pathlib import Path

_TMP = tempfile.TemporaryDirectory(prefix="mathformula-test-")
os.environ["MATHFORMULA_DATA_DIR"] = _TMP.name

from mathformula.core import (  # noqa: E402
    RenderError,
    get_status,
    patch_stix2_bold_nabla,
    render_formula,
    sanitize_preamble,
)


def _read_records(data: bytes):
    offset = 0
    records = []
    while offset + 8 <= len(data):
        record_type, size = struct.unpack_from("<II", data, offset)
        records.append((record_type, offset, size))
        if size < 8:
            raise AssertionError(f"invalid EMF record size {size} at {offset}")
        offset += size
        if record_type == 14:  # EOF
            break
    if offset != len(data):
        raise AssertionError(f"EMF records end at {offset}, file is {len(data)} bytes")
    return records


@unittest.skipUnless(get_status().get("ready"), "TeX Live (latex + dvisvgm) not available")
class RenderSmokeTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        _TMP.cleanup()

    def test_vector_emf_structure(self):
        result = render_formula(r"e^{i\pi}+1=0", size_pt=24, display=True)
        data = result.emf_path.read_bytes()
        self.assertEqual(struct.unpack_from("<I", data, 0)[0], 1)
        header_size = struct.unpack_from("<I", data, 4)[0]
        self.assertEqual(header_size, 108)
        self.assertEqual(struct.unpack_from("<I", data, 40)[0], 0x464D4520)
        self.assertEqual(struct.unpack_from("<I", data, 48)[0], len(data))
        records = _read_records(data)
        types = {record_type for record_type, _offset, _size in records}
        self.assertIn(1, types)
        self.assertIn(14, types)
        self.assertIn(5, types)  # Bezier paths
        # No raster fallbacks: BITBLT, STRETCHBLT, SETDIBITSTODEVICE, STRETCHDIBITS.
        self.assertFalse(types & {76, 77, 80, 81, 114})
        self.assertFalse(types & {2, 3, 4})  # no polygon/rectangle fallback either

        # Header page size matches the SVG page, which is derived from the TeX box.
        frame_w, frame_h = struct.unpack_from("<ii", data, 32)
        self.assertAlmostEqual(frame_w / 100.0, result.width_pt * 25.4 / 72.0, delta=0.05)
        self.assertAlmostEqual(frame_h / 100.0, result.height_pt * 25.4 / 72.0, delta=0.05)

    def test_font_size_scales_geometry_and_is_cached(self):
        small = render_formula(r"x^2+y^2", size_pt=24, display=True)
        large = render_formula(r"x^2+y^2", size_pt=48, display=True)
        self.assertAlmostEqual(large.width_pt / small.width_pt, 2.0, delta=0.01)
        self.assertAlmostEqual(large.height_pt / small.height_pt, 2.0, delta=0.01)
        again = render_formula(r"x^2+y^2", size_pt=24, display=True)
        self.assertTrue(again.cached)
        self.assertEqual(again.token, small.token)

    def test_inline_style_is_smaller(self):
        display = render_formula(r"\frac{a}{b}", size_pt=24, display=True)
        inline = render_formula(r"\frac{a}{b}", size_pt=24, display=False)
        self.assertLess(inline.height_pt, display.height_pt)
        self.assertGreater(inline.height_pt, 0)

    def test_error_has_log(self):
        with self.assertRaises(RenderError) as caught:
            render_formula(r"\frac{", size_pt=24)
        self.assertTrue(caught.exception.message)
        self.assertIn("File ended", caught.exception.log)

    def test_cjk_text(self):
        result = render_formula(r"\text{速度}=\frac{\Delta x}{\Delta t}", size_pt=28)
        self.assertGreater(result.width_pt, 20)
        self.assertTrue(result.emf_path.is_file())

    def test_font_selection(self):
        default = render_formula(r"x^2+\alpha", size_pt=24)
        stix = render_formula(r"x^2+\alpha", size_pt=24, font="stix2")
        cm = render_formula(r"x^2+\alpha", size_pt=24, font="cm")
        self.assertEqual(default.font, "cm")
        self.assertEqual(stix.font, "stix2")
        self.assertEqual(cm.font, "cm")
        self.assertNotEqual(stix.token, cm.token)
        self.assertGreater(cm.width_pt, 0)
        with self.assertRaises(RenderError):
            render_formula(r"x", size_pt=24, font="not-a-font")

    def test_modern_font_preamble_conflicts(self):
        preamble = (
            r"\usepackage{mathrsfs, amssymb, esint}" "\n"
            r"\newcommand{\Grad}{\boldsymbol{\nabla}}"
        )
        cleaned_stix, removed_stix = sanitize_preamble(preamble, "stix2")
        self.assertIn(r"\usepackage{esint}", cleaned_stix)
        self.assertNotIn("amssymb", cleaned_stix)
        self.assertNotIn("mathrsfs", cleaned_stix)
        self.assertEqual(set(removed_stix), {"mathrsfs", "amssymb"})
        cleaned_newtx, removed_newtx = sanitize_preamble(preamble, "newtx")
        self.assertIn("mathrsfs", cleaned_newtx)
        self.assertIn("esint", cleaned_newtx)
        self.assertEqual(set(removed_newtx), {"amssymb"})
        self.assertEqual(
            patch_stix2_bold_nabla(r"\newcommand{\Grad}{\boldsymbol{\nabla}}"),
            r"\newcommand{\Grad}{\pmb{\nabla}}",
        )
        result = render_formula(
            r"\Grad \oiint_S \mathbf{E}\cdot\mathrm{d}\mathbf{S},\quad \Bbbk,\quad \mathscr{F}",
            size_pt=24,
            preamble=preamble,
            font="stix2",
        )
        self.assertEqual(result.warnings, ("mathrsfs", "amssymb"))
        self.assertGreater(result.width_pt, 20)


if __name__ == "__main__":
    unittest.main()
