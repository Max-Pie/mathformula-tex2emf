"""Windows clipboard integration for EMF and Word-compatible inline RTF."""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from pathlib import Path

CF_ENHMETAFILE = 14
GMEM_MOVEABLE = 0x0002
GMEM_ZEROINIT = 0x0040


class ClipboardError(RuntimeError):
    pass


if os.name == "nt":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.OpenClipboard.restype = wintypes.BOOL
    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wintypes.BOOL
    _user32.EmptyClipboard.argtypes = []
    _user32.EmptyClipboard.restype = wintypes.BOOL
    _user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _user32.SetClipboardData.restype = wintypes.HANDLE
    _user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    _user32.RegisterClipboardFormatW.restype = wintypes.UINT

    _gdi32.GetEnhMetaFileW.argtypes = [wintypes.LPCWSTR]
    _gdi32.GetEnhMetaFileW.restype = wintypes.HANDLE
    _gdi32.DeleteEnhMetaFile.argtypes = [wintypes.HANDLE]
    _gdi32.DeleteEnhMetaFile.restype = wintypes.BOOL

    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    _kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalLock.restype = wintypes.LPVOID
    _kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalUnlock.restype = wintypes.BOOL
    _kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalFree.restype = wintypes.HGLOBAL


def _winerror() -> OSError:
    err = ctypes.get_last_error()
    return ctypes.WinError(err)


def _open_clipboard() -> None:
    for _ in range(20):
        if _user32.OpenClipboard(None):
            return
        time.sleep(0.025)
    raise ClipboardError(f"无法打开 Windows 剪贴板：{_winerror()}")


def _close_clipboard() -> None:
    _user32.CloseClipboard()


def _set_emf(path: Path) -> None:
    handle = _gdi32.GetEnhMetaFileW(str(path))
    if not handle:
        raise ClipboardError(f"无法读取 EMF 文件：{_winerror()}")
    if not _user32.SetClipboardData(CF_ENHMETAFILE, handle):
        err = _winerror()
        _gdi32.DeleteEnhMetaFile(handle)
        raise ClipboardError(f"无法把 EMF 写入剪贴板：{err}")


def _set_bytes(clipboard_format: int, data: bytes) -> None:
    handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, len(data))
    if not handle:
        raise ClipboardError(f"无法为剪贴板分配内存：{_winerror()}")
    pointer = _kernel32.GlobalLock(handle)
    if not pointer:
        err = _winerror()
        _kernel32.GlobalFree(handle)
        raise ClipboardError(f"无法锁定剪贴板内存：{err}")
    try:
        ctypes.memmove(pointer, data, len(data))
    finally:
        _kernel32.GlobalUnlock(handle)
    if not _user32.SetClipboardData(clipboard_format, handle):
        err = _winerror()
        _kernel32.GlobalFree(handle)
        raise ClipboardError(f"无法写入剪贴板格式：{err}")


def build_inline_rtf(
    emf_path: str | Path,
    width_pt: float,
    height_pt: float,
    depth_pt: float,
) -> bytes:
    """Build an RTF fragment containing the EMF as an inline picture.

    Word aligns the bottom of an inline picture with the text baseline.  The
    formula's TeX depth is therefore applied as an RTF ``\\dn`` (lowered)
    offset.  This makes fractions, limits, and descenders line up with the
    surrounding text when the fragment is pasted into Word.
    """
    width_twips = int(round(width_pt * 20.0))
    height_twips = int(round(height_pt * 20.0))
    if width_twips > 30000 or height_twips > 30000:
        raise ClipboardError("公式图像尺寸过大，不适合作为 Word 行内图片插入。")
    emf = Path(emf_path).read_bytes().hex()
    picture = (
        r"{\pict\emfblip"
        rf"\picwgoal{width_twips}\pichgoal{height_twips}"
        r"\picscalex100\picscaley100 "
        + emf
        + "}"
    )
    lower = int(round(depth_pt * 2.0))
    if lower > 0:
        picture = rf"{{\dn{lower}{picture}}}"
    # A minimal RTF fragment.  No paragraph break is appended, so Word pastes
    # it at the cursor as an inline run rather than starting a new paragraph.
    return (
        r"{\rtf1\ansi\deff0{\fonttbl{\f0 Segoe UI;}}"
        + picture
        + "}"
    ).encode("ascii")


def copy_emf(path: str | Path) -> None:
    if os.name != "nt":
        raise ClipboardError("剪贴板功能目前只支持 Windows。")
    path = Path(path)
    if not path.is_file():
        raise ClipboardError("EMF 文件不存在。")
    _open_clipboard()
    try:
        if not _user32.EmptyClipboard():
            raise ClipboardError(f"无法清空剪贴板：{_winerror()}")
        _set_emf(path)
    finally:
        _close_clipboard()


def copy_word_inline(
    emf_path: str | Path,
    width_pt: float,
    height_pt: float,
    depth_pt: float,
) -> None:
    if os.name != "nt":
        raise ClipboardError("剪贴板功能目前只支持 Windows。")
    rtf = build_inline_rtf(emf_path, width_pt, height_pt, depth_pt)
    clipboard_format = _user32.RegisterClipboardFormatW("Rich Text Format")
    if not clipboard_format:
        raise ClipboardError(f"无法注册 RTF 剪贴板格式：{_winerror()}")
    _open_clipboard()
    try:
        if not _user32.EmptyClipboard():
            raise ClipboardError(f"无法清空剪贴板：{_winerror()}")
        # Include the trailing NUL expected by string-like clipboard formats.
        _set_bytes(clipboard_format, rtf + b"\x00")
    finally:
        _close_clipboard()


def copy_emf_with_baseline(
    emf_path: str | Path,
    width_pt: float,
    height_pt: float,
    depth_pt: float,
) -> None:
    """Copy the EMF and a baseline-corrected Word RTF fragment together.

    Both formats live on the clipboard at the same time, so each target
    program picks whichever it understands:

    - Word / WPS 文字 prefer the rich RTF run, which embeds the same EMF
      with a ``\\dn`` offset so the formula aligns with the text baseline;
    - PowerPoint and drawing programs ignore the RTF and take the plain
      CF_ENHMETAFILE, which is what a slide wants.
    """
    if os.name != "nt":
        raise ClipboardError("剪贴板功能目前只支持 Windows。")
    path = Path(emf_path)
    if not path.is_file():
        raise ClipboardError("EMF 文件不存在。")
    rtf = build_inline_rtf(path, width_pt, height_pt, depth_pt)
    clipboard_format = _user32.RegisterClipboardFormatW("Rich Text Format")
    if not clipboard_format:
        raise ClipboardError(f"无法注册 RTF 剪贴板格式：{_winerror()}")
    _open_clipboard()
    try:
        if not _user32.EmptyClipboard():
            raise ClipboardError(f"无法清空剪贴板：{_winerror()}")
        _set_emf(path)
        # Include the trailing NUL expected by string-like clipboard formats.
        _set_bytes(clipboard_format, rtf + b"\x00")
    finally:
        _close_clipboard()
