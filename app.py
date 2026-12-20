"""MathFormula local web app.

Run ``python app.py`` to open the editor in the default browser.  The server
binds only to 127.0.0.1.  It uses the TeX Live installation on this machine
for typesetting and writes the final EMF itself (see mathformula/emf.py).
"""
from __future__ import annotations

import argparse
import ctypes
import errno
import json
import logging
import mimetypes
import os
import posixpath
import re
import sys
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from mathformula import __version__
from mathformula.clipboard import ClipboardError, copy_emf, copy_word_inline
from mathformula.core import (
    CACHE_DIR,
    DATA_DIR,
    RenderError,
    get_status,
    load_cached,
    render_formula,
)

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
TOKEN_RE = re.compile(r"^[0-9a-f]{24}$")
MAX_BODY = 256 * 1024
DEFAULT_PORT = 48620
LOGGER = logging.getLogger("mathformula")

MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".emf": "image/x-emf",
}


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


class Handler(BaseHTTPRequestHandler):
    server_version = f"MathFormula/{__version__}"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        LOGGER.debug("%s - %s", self.address_string(), fmt % args)

    # ---- response helpers -------------------------------------------------
    def _send_bytes(
        self,
        status: int,
        data: bytes,
        content_type: str,
        *,
        cache: bool = False,
        headers: dict | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Cache-Control",
            "public, max-age=31536000, immutable" if cache else "no-store",
        )
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _json(self, obj: dict, status: int = 200) -> None:
        data = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send_bytes(status, data, "application/json; charset=utf-8")

    def _error(self, status: int, message: str, log: str = "") -> None:
        payload = {"error": message}
        if log:
            payload["log"] = log
        self._json(payload, status)

    def _serve_file(self, path: Path, content_type: str, *, download: bool = False, cache: bool = False) -> None:
        try:
            data = path.read_bytes()
        except OSError:
            self._error(404, "文件不存在。")
            return
        headers = {}
        if download:
            headers["Content-Disposition"] = 'attachment; filename="mathformula.emf"'
        self._send_bytes(200, data, content_type, cache=cache, headers=headers)

    # ---- routing ----------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - http.server API
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        if path in ("/", "/index.html"):
            self._serve_static("index.html")
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("/static/"):
            self._serve_static(urllib.parse.unquote(path[len("/static/"):]))
            return
        if path == "/api/status":
            self._json(get_status())
            return
        if path.startswith("/api/svg/"):
            self._serve_result(path[len("/api/svg/"):], "svg")
            return
        if path.startswith("/api/emf/"):
            self._serve_result(path[len("/api/emf/"):], "emf")
            return
        self._error(404, "页面不存在。")

    def _serve_static(self, relative: str) -> None:
        safe = posixpath.normpath(relative.replace("\\", "/"))
        if safe.startswith("..") or safe.startswith("/") or "\x00" in safe:
            self._error(404, "页面不存在。")
            return
        target = STATIC_DIR / safe
        if not target.is_file():
            self._error(404, "页面不存在。")
            return
        content_type = MIME_OVERRIDES.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self._serve_file(target, content_type)

    def _serve_result(self, token: str, kind: str) -> None:
        if not TOKEN_RE.fullmatch(token):
            self._error(404, "渲染结果不存在。", "")
            return
        directory = CACHE_DIR / token
        if kind == "svg":
            target = directory / "formula.svg"
            if not target.is_file():
                self._error(404, "渲染结果不存在。")
                return
            self._serve_file(target, "image/svg+xml; charset=utf-8", cache=True)
        else:
            target = directory / "formula.emf"
            if not target.is_file():
                self._error(404, "渲染结果不存在。")
                return
            self._serve_file(target, "image/x-emf", download=True, cache=True)

    # ---- POST -------------------------------------------------------------
    def _read_json(self) -> dict | None:
        ctype = self.headers.get_content_type()
        if ctype != "application/json":
            self._error(415, "请求必须使用 application/json。")
            return None
        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length or "0")
        except ValueError:
            self._error(400, "Content-Length 无效。")
            return None
        if length <= 0:
            self._error(400, "请求正文为空。")
            return None
        if length > MAX_BODY:
            self.close_connection = True
            self._error(413, "请求正文过大。")
            return None
        try:
            body = self.rfile.read(length)
            value = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._error(400, "请求 JSON 无效。")
            return None
        if not isinstance(value, dict):
            self._error(400, "请求 JSON 必须是对象。")
            return None
        return value

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path not in ("/api/render", "/api/copy"):
            self._error(404, "接口不存在。")
            return
        payload = self._read_json()
        if payload is None:
            return

        try:
            if parsed.path == "/api/render":
                self._handle_render(payload)
            else:
                self._handle_copy(payload)
        except RenderError as exc:
            self._error(400, exc.message, exc.log)
        except ClipboardError as exc:
            self._error(500, str(exc))
        except Exception:  # noqa: BLE001 - keep the local app alive
            LOGGER.exception("Unhandled request error")
            self._error(500, "服务器内部错误，详情见 MathFormula 日志。")

    def _handle_render(self, payload: dict) -> None:
        tex = payload.get("tex", "")
        size = payload.get("size", 24)
        display = payload.get("display", True)
        color = payload.get("color", "#000000")
        font = payload.get("font")
        preamble = payload.get("preamble", "")
        if not isinstance(tex, str):
            self._error(400, "tex 必须是字符串。")
            return
        if not isinstance(display, bool):
            self._error(400, "display 必须是布尔值。")
            return
        if not isinstance(preamble, str):
            self._error(400, "preamble 必须是字符串。")
            return
        try:
            result = render_formula(
                tex,
                size_pt=size,
                display=display,
                color=color,
                preamble=preamble,
                font=font,
            )
        except RenderError as exc:
            self._error(400, exc.message, exc.log)
            return
        self._json(result.public())

    def _handle_copy(self, payload: dict) -> None:
        token = payload.get("token", "")
        mode = payload.get("mode", "emf")
        if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
            self._error(400, "token 无效。")
            return
        if mode not in ("emf", "word"):
            self._error(400, "mode 只能是 emf 或 word。")
            return
        result = load_cached(token)
        if result is None:
            self._error(404, "渲染结果已过期，请重新生成。")
            return
        if mode == "word":
            copy_word_inline(result.emf_path, result.width_pt, result.height_pt, result.depth_pt)
        else:
            copy_emf(result.emf_path)
        self._json({"ok": True, "mode": mode})


def _probe_existing(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=0.8) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return payload.get("app") == "MathFormula"
    except Exception:  # noqa: BLE001 - just a best-effort existing-instance probe
        return False


def _open_url(url: str, no_browser: bool) -> None:
    if no_browser:
        LOGGER.info("MathFormula URL: %s", url)
        if sys.stdout is not None:
            print(f"MathFormula: {url}", flush=True)
        return
    opened = False
    try:
        opened = bool(webbrowser.open(url, new=2))
    except Exception:  # noqa: BLE001
        LOGGER.exception("Could not open the default browser")
    LOGGER.info("MathFormula URL: %s", url)
    if sys.stdout is not None:
        print(f"MathFormula: {url}", flush=True)
    if not opened and os.name == "nt" and (sys.stdout is None or sys.stderr is None):
        # pythonw has no console; make sure the user still learns the URL.
        try:
            ctypes.windll.user32.MessageBoxW(
                None,
                "MathFormula 已经启动，但无法自动打开默认浏览器。\n\n"
                f"请在浏览器中打开：\n{url}",
                "MathFormula",
                0x40,
            )
        except Exception:  # noqa: BLE001
            pass


def run_server(port: int, no_browser: bool) -> int:
    if port == 0:
        candidates = [0]
    else:
        candidates = list(range(port, port + 20))

    for candidate in candidates:
        if candidate and _probe_existing(candidate):
            _open_url(f"http://127.0.0.1:{candidate}/", no_browser)
            return 0
        try:
            server = LocalServer(("127.0.0.1", candidate), Handler)
        except OSError as exc:
            if candidate == 0:
                raise
            LOGGER.info("Port %s is unavailable (%s); trying next.", candidate, exc)
            continue
        actual = server.server_address[1]
        _open_url(f"http://127.0.0.1:{actual}/", no_browser)
        LOGGER.info("Listening on 127.0.0.1:%s with PID %s", actual, os.getpid())
        try:
            server.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:
            LOGGER.info("Interrupted; shutting down")
        finally:
            server.server_close()
        return 0

    raise OSError(
        errno.EADDRINUSE,
        f"Could not bind a local port starting at {port}",
    )


def _configure_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.FileHandler(DATA_DIR / "mathformula.log", encoding="utf-8"),
    ]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def _fatal(message: str) -> None:
    LOGGER.exception("Fatal startup error")
    if sys.stderr is not None:
        print(message, file=sys.stderr, flush=True)
    # pythonw has no console.  Show a native message box rather than failing
    # silently when the launcher is double-clicked.
    if os.name == "nt" and (sys.stdout is None or sys.stderr is None):
        try:
            ctypes.windll.user32.MessageBoxW(None, message, "MathFormula", 0x10)
        except Exception:  # noqa: BLE001
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MathFormula local TeX to EMF editor")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="preferred local port")
    parser.add_argument("--no-browser", action="store_true", help="do not open the default browser")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    args = parser.parse_args(argv)

    if args.version:
        print(__version__)
        return 0

    _configure_logging()
    try:
        return run_server(args.port, args.no_browser)
    except Exception as exc:  # noqa: BLE001
        message = f"MathFormula 启动失败：{exc}"
        _fatal(message)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
