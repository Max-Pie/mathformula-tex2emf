# AGENTS.md — headless usage for AI agents

This repo contains MathFormula: a tool that renders LaTeX math into
transparent vector EMF/SVG using a local TeX Live installation.
Use it instead of hand-rolling latex/dvisvgm pipelines.

## Requirements

- Python 3.10+ on PATH. The rendering core needs **no GUI libraries**
  (PySide6 is only used by the desktop app) — headless/server use is fine.
- TeX Live with `latex` and `dvisvgm` available (auto-detected from PATH
  and common install locations; override with env var `MATHFORMULA_TEX_BIN`).

## CLI (preferred for one-shot calls)

```bat
python cli.py "e^{i\pi}+1=0" -o out.emf --json
python cli.py "\frac{a}{b}" --size 36 --inline --color "#1A1A1A" -o frac.emf --json
python cli.py "\grad \mathbf{E}" --font stix2 --preamble-file mymacros.tex --json
```

- TeX goes as ONE argument, without surrounding `$`.
- `--size` is font size in pt (6–200). `--inline` switches to textstyle.
- `--font` is `cm` (Computer Modern, default), `stix2`, or `newtx`.
- `--preamble-file` accepts extra packages/macros (`\usepackage{...}`,
  `\newcommand{...}`). Packages that conflict with the chosen font
  (e.g. `amssymb` with stix2/newtx) are dropped automatically; a
  `warning:` line on stderr lists what was removed.
- `--json` prints machine-readable metadata: `output` (EMF path),
  `width_pt`, `height_pt`, `depth_pt` (baseline depth for Word inline
  alignment), `emf_bytes`, `cached`, `elapsed_ms`, `warnings`,
  `clipboard`.
- `--copy word` additionally puts a baseline-corrected RTF (EMF embedded,
  lowered by `depth_pt`) on the Windows clipboard, ready for
  Ctrl+V into Word text. `--copy emf` puts the plain EMF there instead
  (PowerPoint target). Default is `--copy none` (file only).
- On failure the exit code is 1 and stderr contains a human-readable
  error plus a LaTeX log excerpt.
- Identical renders are served from an on-disk cache; add `--no-cache`
  to force recompilation.

## Python API

```python
from mathformula.core import render_formula
r = render_formula(r"\nabla\cdot\mathbf{E} = \rho/\varepsilon_0",
                   size_pt=28, preamble=preamble_text, font="cm")
r.emf_path   # transparent vector EMF
r.svg_path   # same artwork as SVG (also readable directly)
r.width_pt; r.height_pt; r.depth_pt; r.warnings
```

## MCP server

`mcp_server.py` (stdio) exposes `render`, `status`, `fonts`, and
`copy_to_clipboard` tools to any MCP-capable agent. Run with
`pip install "mcp<2"`, then `python mcp_server.py`. For Word inline
pasting call `render` first, then `copy_to_clipboard` with `target:
"word"` and the `width_pt`/`height_pt`/`depth_pt` values from the render
result.

## Notes

- Formulas support multi-line environments (`aligned`, `pmatrix`, ...),
  `\text{Chinese}` (auto CJK), and arbitrary colors.
- Do NOT put `\begin{document}` in the preamble; do not shell out to
  `latex` yourself — the pipeline runs it with `-no-shell-escape`.
