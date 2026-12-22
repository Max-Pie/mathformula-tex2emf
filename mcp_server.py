"""MCP server exposing MathFormula to AI agents over stdio.

Any MCP-capable agent can discover and call the tools below without
knowing this project.  The rendering core needs no display: only Python
and a local TeX Live (latex + dvisvgm).

Run:            python mcp_server.py            (stdio transport)
Requires:       pip install "mcp[cli]"

Client registration example (Claude Desktop / generic MCP config):

{
  "mcpServers": {
    "mathformula": {
      "command": "python",
      "args": ["D:/path/to/MathFormula/mcp_server.py"]
    }
  }
}
"""
from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from mathformula import __version__
from mathformula.clipboard import ClipboardError, copy_emf, copy_word_inline
from mathformula.core import (
    DEFAULT_FONT,
    FONT_OPTIONS,
    RenderError,
    get_status,
    render_formula,
)

mcp = FastMCP(
    "mathformula",
    instructions=(
        "MathFormula renders LaTeX math formulas into transparent vector "
        "EMF/SVG using a local TeX Live installation. Fonts: cm (Computer "
        "Modern, default), stix2, newtx. Call status() first if unsure."
    ),
)


@mcp.tool()
def status() -> str:
    """Check whether the rendering backend is ready (TeX Live found).

    Returns JSON: ready flag, paths of latex/dvisvgm, and the cache dir.
    Call this first if a render fails, to see whether TeX Live is missing.
    """
    return json.dumps(get_status(), ensure_ascii=False, indent=2)


@mcp.tool()
def render(
    tex: str,
    size_pt: float = 24.0,
    display: bool = True,
    color: str = "#000000",
    font: str = DEFAULT_FONT,
    preamble: str = "",
) -> str:
    """Render a TeX math formula to a transparent vector image.

    Args:
        tex: LaTeX math WITHOUT surrounding $ delimiters, e.g.
            "e^{i\\pi}+1=0". Multi-line environments (aligned, gathered,
            pmatrix, ...) are accepted.
        size_pt: font size in points (6-200).
        display: true = display style (large limits, default),
            false = inline text style.
        color: hex color, e.g. "#000000".
        font: "cm" (Computer Modern), "stix2" (STIX Two Math),
            or "newtx" (New TX Math).
        preamble: extra LaTeX preamble, e.g. "\\usepackage{physics}"
            plus \\newcommand macros. Packages conflicting with the
            chosen font are dropped automatically (reported in warnings).

    Returns JSON with: paths to the generated EMF and SVG files, the full
    SVG source (svg), physical size in points (width_pt / height_pt) and
    the baseline depth (depth_pt) for Word-style baseline alignment, cache
    info, and warnings. Identical renders are served from cache.
    """
    result = render_formula(
        tex,
        size_pt=size_pt,
        display=display,
        color=color,
        preamble=preamble,
        font=font,
    )
    payload = {
        "font": result.font,
        "size_pt": result.size_pt,
        "display": result.display,
        "width_pt": round(result.width_pt, 4),
        "height_pt": round(result.height_pt, 4),
        "depth_pt": round(result.depth_pt, 4),
        "emf_path": str(result.emf_path),
        "svg_path": str(result.svg_path),
        "svg": result.svg_path.read_text(encoding="utf-8"),
        "emf_bytes": result.emf_bytes,
        "cached": result.cached,
        "elapsed_ms": result.elapsed_ms,
        "warnings": list(result.warnings),
        "version": __version__,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool()
def fonts() -> str:
    """List the available math fonts and what each one loads."""
    return json.dumps(
        {key: value["label"] for key, value in FONT_OPTIONS.items()},
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
def copy_to_clipboard(
    emf_path: str,
    target: str = "word",
    width_pt: float = 0.0,
    height_pt: float = 0.0,
    depth_pt: float = 0.0,
) -> str:
    """Put a previously rendered EMF on the Windows clipboard.

    Args:
        emf_path: EMF path as returned by render().
        target: "word" = paste-ready for Microsoft Word: an RTF run that
            embeds the EMF and lowers it by the TeX depth (depth_pt) so an
            inline picture aligns with the surrounding text baseline.
            "emf" = plain CF_ENHMETAFILE, for PowerPoint and drawing apps.
        width_pt / height_pt / depth_pt: the values returned by render();
            required for target "word", ignored for "emf".

    Returns JSON with the formats placed on the clipboard. Note that a
    combined EMF+RTF clipboard makes PowerPoint paste a text box, so the
    two targets are mutually exclusive.
    """
    if target not in ("word", "emf"):
        return json.dumps({"error": "target must be 'word' or 'emf'"})
    try:
        if target == "word":
            if not (width_pt > 0 and height_pt > 0 and depth_pt >= 0):
                return json.dumps(
                    {"error": "target 'word' requires width_pt, height_pt and depth_pt from render()"}
                )
            copy_word_inline(emf_path, width_pt, height_pt, depth_pt)
            placed = ["Rich Text Format (EMF embedded, baseline lowered)"]
        else:
            copy_emf(emf_path)
            placed = ["CF_ENHMETAFILE"]
    except ClipboardError as exc:
        return json.dumps({"error": str(exc)})
    return json.dumps({"copied": placed, "target": target}, ensure_ascii=False)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
