"""Command-line renderer for MathFormula.

Examples:
    python cli.py "e^{i\\pi}+1=0" -o euler.emf
    python cli.py "\\frac{a}{b}" --size 36 --inline -o frac.emf
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from mathformula import __version__
from mathformula.clipboard import ClipboardError, copy_emf, copy_word_inline
from mathformula.core import DEFAULT_FONT, FONT_OPTIONS, RenderError, render_formula


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mathformula",
        description="Render a TeX formula to a transparent vector EMF.",
    )
    parser.add_argument("tex", help="TeX math, without surrounding $ signs")
    parser.add_argument("-o", "--output", default="formula.emf", help="output .emf path")
    parser.add_argument("--size", type=float, default=24.0, help="font size in pt (default: 24)")
    parser.add_argument("--inline", action="store_true", help="use TeX textstyle (compact inline math)")
    parser.add_argument("--color", default="#000000", help="formula color (#RRGGBB)")
    parser.add_argument(
        "--font",
        choices=list(FONT_OPTIONS),
        default=DEFAULT_FONT,
        help=f"math font (default: {DEFAULT_FONT}; choices: {', '.join(FONT_OPTIONS)})",
    )
    parser.add_argument("--preamble-file", help="file with extra LaTeX preamble (packages/macros)")
    parser.add_argument("--no-cache", action="store_true", help="always compile")
    parser.add_argument(
        "--copy",
        choices=("none", "emf", "word"),
        default="none",
        help="also put the result on the Windows clipboard: emf = plain EMF; "
        "word = RTF embedding the EMF with baseline correction for Word inline paste",
    )
    parser.add_argument("--json", action="store_true", help="print machine-readable metadata")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    preamble = ""
    if args.preamble_file:
        try:
            preamble = Path(args.preamble_file).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"cannot read preamble file: {exc}", file=sys.stderr)
            return 2

    try:
        result = render_formula(
            args.tex,
            size_pt=args.size,
            display=not args.inline,
            color=args.color,
            preamble=preamble,
            font=args.font,
            use_cache=not args.no_cache,
        )
    except RenderError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        if exc.log:
            print(exc.log, file=sys.stderr)
        return 1

    for warning in result.warnings:
        print(f"warning: 已忽略与当前字体冲突的宏包 {warning}", file=sys.stderr)

    destination = Path(args.output).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(result.emf_path, destination)

    if args.copy != "none":
        try:
            if args.copy == "emf":
                copy_emf(result.emf_path)
            else:
                copy_word_inline(
                    result.emf_path,
                    result.width_pt,
                    result.height_pt,
                    result.depth_pt,
                )
        except ClipboardError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

    if args.json:
        payload = result.public()
        payload["output"] = str(destination.resolve())
        payload["clipboard"] = args.copy
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"EMF: {destination.resolve()}")
        print(
            f"{result.width_pt:.2f} x {result.height_pt:.2f} pt, "
            f"{result.size_pt:g} pt, {result.emf_bytes} bytes"
        )
        if args.copy != "none":
            what = "plain EMF" if args.copy == "emf" else "Word inline RTF (baseline aligned)"
            print(f"clipboard: {what}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
