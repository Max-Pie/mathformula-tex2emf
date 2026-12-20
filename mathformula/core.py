"""Rendering pipeline: TeX -> DVI -> SVG (vector paths) -> EMF.

Only the Python standard library and the user's TeX Live installation are
required.  The final EMF is written by :mod:`mathformula.emf`, not by a
third-party SVG converter, so the physical page size is exact and the
background stays transparent.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .emf import svg_to_emf

APP_NAME = "MathFormula"
RENDER_VERSION = "1.2.1"
MIN_SIZE_PT = 6.0
MAX_SIZE_PT = 200.0
MAX_FORMULA_CHARS = 12000
MAX_PREAMBLE_CHARS = 6000
MAX_OUTPUT_PT = 12000.0

# ``stix2`` and ``newtxmath`` replace AMS's symbol fonts, so they must not be
# combined with amssymb.  Their packages already provide the usual AMS symbol
# commands (mathbb, mathcal, etc.).
FONT_OPTIONS = {
    "cm": {
        "label": "Computer Modern",
        "base": r"\usepackage{amsmath,amssymb,mathtools,bm,graphicx,xcolor}",
        "packages": "",
    },
    "stix2": {
        "label": "STIX Two Math",
        "base": r"\usepackage{amsmath,mathtools,bm,graphicx,xcolor}",
        "packages": r"\usepackage{stix2}",
    },
    "newtx": {
        "label": "New TX Math",
        "base": r"\usepackage{amsmath,mathtools,bm,graphicx,xcolor}",
        "packages": r"\usepackage{newtxtext,newtxmath}",
    },
}
DEFAULT_FONT = "cm"


class RenderError(RuntimeError):
    """A user-facing rendering error, optionally with a TeX log excerpt."""

    def __init__(self, message: str, log: str = ""):
        super().__init__(message)
        self.message = message
        self.log = log


def _app_data_dir() -> Path:
    override = os.environ.get("MATHFORMULA_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / APP_NAME
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg) / "mathformula"
    return Path.home() / ".mathformula"


DATA_DIR = _app_data_dir()
CACHE_DIR = DATA_DIR / "cache"


@dataclass(frozen=True)
class TexInstall:
    bin_dir: Path
    latex: Path
    dvisvgm: Path


@dataclass
class RenderResult:
    token: str
    formula: str
    size_pt: float
    display: bool
    color: str
    font: str
    width_pt: float
    height_pt: float
    depth_pt: float
    emf_path: Path
    svg_path: Path
    cached: bool
    elapsed_ms: int
    compile_ms: int
    emf_bytes: int
    warnings: tuple[str, ...] = ()

    def public(self) -> dict:
        return {
            "token": self.token,
            "formula": self.formula,
            "size_pt": self.size_pt,
            "display": self.display,
            "color": self.color,
            "font": self.font,
            "width_pt": round(self.width_pt, 4),
            "height_pt": round(self.height_pt, 4),
            "depth_pt": round(self.depth_pt, 4),
            "emf_bytes": self.emf_bytes,
            "cached": self.cached,
            "elapsed_ms": self.elapsed_ms,
            "compile_ms": self.compile_ms,
            "warnings": list(self.warnings),
            "svg_url": f"/api/svg/{self.token}",
            "emf_url": f"/api/emf/{self.token}",
        }


def _exe_in(directory: Path, name: str) -> Path | None:
    for suffix in (".exe", ".com", ""):
        candidate = directory / f"{name}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def _candidate_tex_dirs():
    seen: set[Path] = set()

    def emit(path: Path | None):
        if path is None:
            return None
        try:
            resolved = path.expanduser().resolve()
        except OSError:
            return None
        if resolved not in seen and resolved.is_dir():
            seen.add(resolved)
            return resolved
        return None

    env = os.environ.get("MATHFORMULA_TEX_BIN")
    if env:
        found = emit(Path(env))
        if found:
            yield found

    for name in ("latex", "dvisvgm"):
        found = shutil.which(name)
        if found:
            directory = emit(Path(found).parent)
            if directory:
                yield directory

    roots = []
    if os.name == "nt":
        roots = [Path(r"D:\PgrmLanguage\texlive"), Path(r"C:\texlive"), Path(r"D:\texlive")]
    else:
        roots = [Path("/usr/local/texlive"), Path("/usr/share/texlive")]

    for root in roots:
        if not root.is_dir():
            continue
        years = sorted(
            (p for p in root.iterdir() if p.is_dir() and p.name.isdigit()),
            key=lambda p: p.name,
            reverse=True,
        )
        for year in years[:4]:
            for sub in ("bin/windows", "bin/win64", "bin/x86_64-linux", "bin/universal-darwin"):
                found = emit(year / sub)
                if found:
                    yield found


@lru_cache(maxsize=1)
def find_tex_install() -> TexInstall:
    for directory in _candidate_tex_dirs():
        latex = _exe_in(directory, "latex")
        dvisvgm = _exe_in(directory, "dvisvgm")
        if latex and dvisvgm:
            return TexInstall(directory, latex, dvisvgm)
    raise RenderError(
        "未找到 LaTeX 渲染环境。需要 TeX Live 中的 latex 和 dvisvgm。\n"
        "请确认 TeX Live 已加入 PATH，或设置环境变量 MATHFORMULA_TEX_BIN "
        "指向 TeX Live 的 bin 目录后重新启动。"
    )


def get_status() -> dict:
    try:
        tex = find_tex_install()
    except RenderError as exc:
        return {
            "app": APP_NAME,
            "version": RENDER_VERSION,
            "ready": False,
            "error": str(exc),
            "cache_dir": str(CACHE_DIR),
        }
    return {
        "app": APP_NAME,
        "version": RENDER_VERSION,
        "ready": True,
        "latex": str(tex.latex),
        "dvisvgm": str(tex.dvisvgm),
        "tex_bin": str(tex.bin_dir),
        "cache_dir": str(CACHE_DIR),
    }


def normalize_formula(raw: str) -> str:
    """Trim delimiters and turn common display environments into variants
    that are legal inside inline math mode.
    """
    if not isinstance(raw, str):
        raise RenderError("公式必须是文本。")
    s = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not s:
        raise RenderError("请输入一个 TeX 公式。")
    if len(s) > MAX_FORMULA_CHARS:
        raise RenderError(f"公式太长了（最多 {MAX_FORMULA_CHARS} 个字符）。")

    # \boxed{...} etc. may intentionally contain dollars, so only remove a
    # delimiter when it wraps the whole expression and occurs exactly once.
    if s.startswith("$$") and s.endswith("$$") and len(s) > 4 and s.count("$") == 4:
        s = s[2:-2].strip()
    elif s.startswith("$") and s.endswith("$") and len(s) > 2 and s.count("$") == 2:
        s = s[1:-1].strip()
    elif s.startswith(r"\[") and s.endswith(r"\]") and len(s) > 4:
        s = s[2:-2].strip()
    elif s.startswith(r"\(") and s.endswith(r"\)") and len(s) > 4:
        s = s[2:-2].strip()

    replacements = (
        ("align*", "aligned"),
        ("align", "aligned"),
        ("gather*", "gathered"),
        ("gather", "gathered"),
        ("multline*", "multlined"),
        ("multline", "multlined"),
        ("equation*", None),
        ("equation", None),
        ("displaymath", None),
    )
    for env, replacement in replacements:
        begin = rf"\begin{{{env}}}"
        end = rf"\end{{{env}}}"
        if s.startswith(begin) and s.endswith(end):
            inner = s[len(begin):-len(end)].strip()
            if replacement is None:
                s = inner
            else:
                s = rf"\begin{{{replacement}}}{inner}\end{{{replacement}}}"
            break

    if not s.strip():
        raise RenderError("公式内容为空。")
    return s


def normalize_size(value) -> float:
    try:
        size = float(value)
    except (TypeError, ValueError):
        raise RenderError("字号必须是数字。") from None
    if not math.isfinite(size):
        raise RenderError("字号必须是有限数字。")
    if size < MIN_SIZE_PT or size > MAX_SIZE_PT:
        raise RenderError(f"字号范围是 {MIN_SIZE_PT:g}–{MAX_SIZE_PT:g} pt。")
    # Keep the LaTeX scale factor and the cache key stable.
    return round(size, 2)


def normalize_color(value) -> str:
    if value is None or value == "":
        return "#000000"
    s = str(value).strip()
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", s):
        raise RenderError("颜色必须是 #RRGGBB 格式。")
    return "#" + s.lstrip("#").upper()


def normalize_font(value) -> str:
    if value is None or value == "":
        return DEFAULT_FONT
    key = str(value).strip().lower()
    if key not in FONT_OPTIONS:
        raise RenderError("不支持的数学字体。")
    return key


_PREAMBLE_PACKAGE_RE = re.compile(
    r"\\(?P<command>usepackage|RequirePackage)\s*"
    r"(?:\[(?P<options>[^\]]*)\])?\s*\{(?P<packages>[^}]*)\}"
)
_STIX2_BOLD_NABLA_RE = re.compile(r"\\(?:boldsymbol|bm)\s*\{\s*\\nabla\s*\}")
_STIX2_BOLD_NABLA_BARE_RE = re.compile(r"\\(?:boldsymbol|bm)\s+\\nabla(?![A-Za-z])")


def patch_stix2_bold_nabla(text: str) -> str:
    r"""Work around the STIX Two Type1 package's broken bold nabla mapping.

    With ``\usepackage{stix2}``, ``\boldsymbol{\nabla}`` and ``\bm{\nabla}``
    currently produce a parenthesis glyph instead of a bold nabla.  The
    ``pmb`` version renders the expected bold triangle.
    """
    text = _STIX2_BOLD_NABLA_RE.sub(r"\\pmb{\\nabla}", text)
    return _STIX2_BOLD_NABLA_BARE_RE.sub(r"\\pmb{\\nabla}", text)


def sanitize_preamble(preamble: str, font: str) -> tuple[str, tuple[str, ...]]:
    """Drop legacy packages that conflict with the selected modern font.

    STIX Two and New TX provide the AMS symbol alphabets themselves.  Loading
    amssymb on top of them redefines commands such as ``\\Bbbk``; on top of
    ``mathrsfs`` + ``esint`` STIX Two also exceeds LaTeX's limit of 16 symbol
    fonts.  The user's macros and unrelated packages are left untouched.
    """
    if font == "cm" or not preamble.strip():
        return preamble, ()

    package_names: set[str] = set()
    for match in _PREAMBLE_PACKAGE_RE.finditer(preamble):
        for name in match.group("packages").split(","):
            name = name.strip()
            if name:
                package_names.add(name)

    blocked = {"amssymb", "amsfonts"}
    if font == "stix2" and {"mathrsfs", "esint"} <= package_names:
        blocked.add("mathrsfs")

    removed: list[str] = []

    def repl(match: re.Match) -> str:
        packages = [item.strip() for item in match.group("packages").split(",") if item.strip()]
        kept = []
        for name in packages:
            if name in blocked:
                if name not in removed:
                    removed.append(name)
            else:
                kept.append(name)
        if not kept:
            return ""
        options = match.group("options")
        prefix = f"[{options}]" if options is not None else ""
        return f"\\{match.group('command')}{prefix}{{{', '.join(kept)}}}"

    cleaned = _PREAMBLE_PACKAGE_RE.sub(repl, preamble)
    return cleaned, tuple(removed)


def _build_tex(
    formula: str,
    size_pt: float,
    display: bool,
    color: str,
    preamble: str,
    font: str,
) -> str:
    wants_cjk = any(ord(ch) > 127 for ch in formula)
    factor = f"{size_pt / 10.0:.6f}".rstrip("0").rstrip(".")
    style = r"\displaystyle" if display else r"\textstyle"
    rgb = color.lstrip("#")
    font_option = FONT_OPTIONS[font]

    lines = [
        r"\documentclass{standalone}",
        font_option["base"],
    ]
    if font_option["packages"]:
        lines.append(font_option["packages"])
    if wants_cjk:
        lines.append(r"\usepackage{CJKutf8}")
    if preamble.strip():
        lines.append(preamble.strip())
    lines.append(r"\newsavebox{\MFBox}")
    lines.append(r"\begin{document}")
    if wants_cjk:
        lines.append(r"\begin{CJK*}{UTF8}{gbsn}")
    lines.append(r"\fontsize{10pt}{12pt}\selectfont")
    # The newline before the closing brace lets a trailing TeX comment in the
    # formula end safely.  Whitespace inside math mode is harmless.
    lines.append(
        rf"\sbox{{\MFBox}}{{\scalebox{{{factor}}}{{${style} "
        rf"{{\color[HTML]{{{rgb}}} {formula}"
    )
    lines.append(r"}$}}")
    lines.append(r"\typeout{MF-WIDTH: \the\wd\MFBox}")
    lines.append(r"\typeout{MF-HEIGHT: \the\ht\MFBox}")
    lines.append(r"\typeout{MF-DEPTH: \the\dp\MFBox}")
    lines.append(r"\noindent\usebox{\MFBox}")
    if wants_cjk:
        lines.append(r"\end{CJK*}")
    lines.append(r"\end{document}")
    return "\n".join(lines) + "\n"


def _extract_tex_error(log_text: str) -> str:
    """Return a compact, human-useful excerpt from a LaTeX log."""
    lines = log_text.splitlines()
    hits: list[int] = []
    for index, line in enumerate(lines):
        if line.startswith("!") or re.match(r"^[^:\n]+:\d+: ", line):
            hits.append(index)
    chunks: list[str] = []
    if hits:
        for index in hits[:5]:
            chunk = lines[index:index + 5]
            while chunk and not chunk[-1].strip():
                chunk.pop()
            chunks.append("\n".join(chunk))
    else:
        for index, line in enumerate(lines):
            if "Error" in line or "Fatal error" in line:
                chunks.append("\n".join(lines[index:index + 4]))
                if len(chunks) >= 4:
                    break
    if not chunks:
        chunks.append("\n".join(lines[-12:]))
    text = "\n\n".join(chunks).strip()
    if len(text) > 3000:
        text = text[:3000] + "\n…"
    return text


def _run_process(args, cwd: Path, env: dict, timeout: float):
    kwargs = {
        "cwd": str(cwd),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(args, **kwargs)
    except FileNotFoundError:
        raise RenderError(f"无法启动 {args[0]}：文件不存在。") from None
    except subprocess.TimeoutExpired:
        raise RenderError(f"{Path(args[0]).name} 运行超时（超过 {timeout:g} 秒）。") from None
    except OSError as exc:
        raise RenderError(f"无法启动 {args[0]}：{exc}") from None


def _tex_env(tex: TexInstall) -> dict:
    env = os.environ.copy()
    env["PATH"] = str(tex.bin_dir) + os.pathsep + env.get("PATH", "")
    # Do not inherit a user's shell-escape preference.  The switch on the
    # latex command line is authoritative, but keeping this out of the
    # environment avoids surprises with wrappers.
    env.pop("TEXINPUTS", None)
    env.pop("TEXMFOUTPUT", None)
    return env


def _parse_dimension(log_text: str, name: str) -> float | None:
    match = re.search(rf"^{re.escape(name)}:\s*([0-9]+(?:\.[0-9]+)?)pt\s*$", log_text, re.MULTILINE)
    if not match:
        return None
    value = float(match.group(1))
    if not math.isfinite(value) or value < 0:
        return None
    return value


def _load_meta(directory: Path) -> dict | None:
    meta_path = directory / "meta.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if meta.get("version") != RENDER_VERSION:
        return None
    required = ("formula.tex", "formula.svg", "formula.emf")
    if any(not (directory / name).is_file() for name in required):
        return None
    return meta


def _public_cached(meta: dict, directory: Path, formula: str, elapsed_ms: int) -> RenderResult:
    emf_path = directory / "formula.emf"
    return RenderResult(
        token=directory.name,
        formula=formula,
        size_pt=float(meta["size_pt"]),
        display=bool(meta["display"]),
        color=str(meta["color"]),
        font=str(meta.get("font", DEFAULT_FONT)),
        width_pt=float(meta["width_pt"]),
        height_pt=float(meta["height_pt"]),
        depth_pt=float(meta["depth_pt"]),
        emf_path=emf_path,
        svg_path=directory / "formula.svg",
        cached=True,
        elapsed_ms=elapsed_ms,
        compile_ms=int(meta.get("compile_ms", 0)),
        emf_bytes=emf_path.stat().st_size,
        warnings=tuple(meta.get("warnings", [])),
    )


def load_cached(token: str) -> RenderResult | None:
    """Return a previously rendered result for a content key, if present."""
    if not re.fullmatch(r"[0-9a-f]{24}", token or ""):
        return None
    directory = CACHE_DIR / token
    meta = _load_meta(directory)
    if meta is None:
        return None
    return _public_cached(meta, directory, str(meta.get("formula", "")), 0)


def render_formula(
    raw_tex: str,
    size_pt: float = 24.0,
    display: bool = True,
    color: str = "#000000",
    preamble: str = "",
    *,
    font: str | None = None,
    use_cache: bool = True,
) -> RenderResult:
    started = time.perf_counter()
    formula = normalize_formula(raw_tex)
    size = normalize_size(size_pt)
    color = normalize_color(color)
    font_key = normalize_font(font)
    if not isinstance(preamble, str):
        raise RenderError("额外导言区必须是文本。")
    preamble = preamble.strip()
    if len(preamble) > MAX_PREAMBLE_CHARS:
        raise RenderError(f"额外导言区太长了（最多 {MAX_PREAMBLE_CHARS} 个字符）。")
    if re.search(r"\\(?:begin|end)\{document\}", preamble):
        raise RenderError("额外导言区不能包含 \\begin{document} 或 \\end{document}。")
    cleaned_preamble, removed_packages = sanitize_preamble(preamble, font_key)
    formula_source = formula
    if font_key == "stix2":
        formula_source = patch_stix2_bold_nabla(formula_source)
        cleaned_preamble = patch_stix2_bold_nabla(cleaned_preamble)

    tex = find_tex_install()
    env = _tex_env(tex)
    key_payload = {
        "version": RENDER_VERSION,
        "formula": formula,
        "preamble": preamble,
        "font": font_key,
        "packages": FONT_OPTIONS[font_key]["base"] + FONT_OPTIONS[font_key]["packages"],
        "size": size,
        "display": bool(display),
        "color": color,
    }
    key = hashlib.sha256(
        json.dumps(key_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:24]

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_dir = CACHE_DIR / key
    if use_cache:
        meta = _load_meta(cache_dir)
        if meta is not None:
            elapsed = int(round((time.perf_counter() - started) * 1000))
            return _public_cached(meta, cache_dir, formula, elapsed)

    temp_dir = Path(tempfile.mkdtemp(prefix=f".{key[:8]}-", dir=str(CACHE_DIR)))
    compile_started = time.perf_counter()
    try:
        source = _build_tex(formula_source, size, bool(display), color, cleaned_preamble, font_key)
        (temp_dir / "formula.tex").write_text(source, encoding="utf-8")

        latex_result = _run_process(
            [
                str(tex.latex),
                "-no-shell-escape",
                "-interaction=nonstopmode",
                "-halt-on-error",
                "-file-line-error",
                "formula.tex",
            ],
            temp_dir,
            env,
            timeout=60.0,
        )
        log_text = ""
        log_path = temp_dir / "formula.log"
        if log_path.is_file():
            log_text = log_path.read_text(encoding="utf-8", errors="replace")
        if latex_result.returncode != 0 or not (temp_dir / "formula.dvi").is_file():
            detail = _extract_tex_error(log_text or (latex_result.stdout + "\n" + latex_result.stderr))
            raise RenderError("LaTeX 编译失败，请检查公式语法。", detail)

        svg_result = _run_process(
            [
                str(tex.dvisvgm),
                "--no-fonts",
                "--precision=6",
                "-o",
                "formula.svg",
                "formula.dvi",
            ],
            temp_dir,
            env,
            timeout=60.0,
        )
        if svg_result.returncode != 0 or not (temp_dir / "formula.svg").is_file():
            detail = (svg_result.stdout + "\n" + svg_result.stderr).strip()
            raise RenderError("dvisvgm 无法将排版结果转换为 SVG。", detail[-3000:])

        try:
            default_color = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
            emf_info = svg_to_emf(
                temp_dir / "formula.svg",
                temp_dir / "formula.emf",
                color=default_color,
            )
        except Exception as exc:  # noqa: BLE001 - convert parser errors to user-facing text
            raise RenderError(f"将 SVG 矢量路径写入 EMF 时失败：{exc}") from None

        width = float(emf_info["width_pt"])
        height = float(emf_info["height_pt"])
        if width > MAX_OUTPUT_PT or height > MAX_OUTPUT_PT:
            raise RenderError("公式图像尺寸过大，请减小字号或拆分公式。")
        depth_tex_pt = _parse_dimension(log_text, "MF-DEPTH")
        # TeX points are 1/72.27 inch; Word uses 1/72 inch (bp).
        depth_pt = (depth_tex_pt or 0.0) * 72.0 / 72.27

        compile_ms = int(round((time.perf_counter() - compile_started) * 1000))
        meta = {
            "version": RENDER_VERSION,
            "key": key,
            "formula": formula,
            "size_pt": size,
            "display": bool(display),
            "color": color,
            "font": font_key,
            "preamble": preamble,
            "width_pt": width,
            "height_pt": height,
            "depth_pt": depth_pt,
            "compile_ms": compile_ms,
            "emf_bytes": emf_info["bytes"],
            "warnings": list(removed_packages),
        }
        (temp_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

        # Publish the folder.  A concurrent request for the same formula may
        # have finished first; in that case reuse its cache entry.
        if cache_dir.exists():
            existing = _load_meta(cache_dir)
            if existing is not None:
                shutil.rmtree(temp_dir, ignore_errors=True)
                elapsed = int(round((time.perf_counter() - started) * 1000))
                return _public_cached(existing, cache_dir, formula, elapsed)
            shutil.rmtree(cache_dir, ignore_errors=True)
        os.replace(temp_dir, cache_dir)
        elapsed = int(round((time.perf_counter() - started) * 1000))
        return RenderResult(
            token=key,
            formula=formula,
            size_pt=size,
            display=bool(display),
            color=color,
            font=font_key,
            width_pt=width,
            height_pt=height,
            depth_pt=depth_pt,
            emf_path=cache_dir / "formula.emf",
            svg_path=cache_dir / "formula.svg",
            cached=False,
            elapsed_ms=elapsed,
            compile_ms=compile_ms,
            emf_bytes=int(emf_info["bytes"]),
            warnings=removed_packages,
        )
    except Exception:
        raise
    finally:
        # If os.replace() succeeded, temp_dir no longer exists and this is a
        # no-op.  On failure it removes the temporary compilation directory.
        # The user-facing error already carries a compact excerpt of the log.
        shutil.rmtree(temp_dir, ignore_errors=True)
