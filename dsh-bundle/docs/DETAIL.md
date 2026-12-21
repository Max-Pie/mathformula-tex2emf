# MathFormula MCP connection

This bundle connects the local **MathFormula** MCP server (stdio) so the
agent can render LaTeX formulas directly.

![Agent calling the MathFormula MCP server, which renders through local TeX Live](preview.svg)

## Tools

- `mcp__mathformula__render` — render a TeX formula to a transparent
  vector EMF + SVG. Returns file paths, width/height/depth in points, and
  macro-conflict warnings.
- `mcp__mathformula__status` — check that TeX Live (`latex` + `dvisvgm`)
  is available.
- `mcp__mathformula__fonts` — list available math fonts
  (Computer Modern / STIX Two / New TX).

## How it runs

The MCP client spawns `python mcp_server.py` from
`D:/Program Files/MathFormula` on demand and talks to it over stdio.
Rendering happens entirely on this machine through the local TeX Live
installation; nothing is uploaded. Results are cached, so repeated
renders of the same formula are instant.
