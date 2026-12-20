"""Native desktop application for MathFormula.

The same TeX -> DVI -> SVG -> EMF pipeline as the web build is used, but the
editor, preview, history, and clipboard actions live in a real Qt window.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSettings, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QCloseEvent,
    QColor,
    QFont,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mathformula import __version__
from mathformula.clipboard import ClipboardError, copy_emf, copy_word_inline
from mathformula.core import (
    DATA_DIR,
    DEFAULT_FONT,
    FONT_OPTIONS,
    RenderError,
    RenderResult,
    get_status,
    render_formula,
)

ROOT = Path(__file__).resolve().parent
ICON_PATH = ROOT / "assets" / "mathformula-tex.ico"
LOGO_PATH = ROOT / "static" / "favicon.svg"
PREAMBLE_PATH = DATA_DIR / "preamble.tex"
UI_FONT_FAMILIES = [
    "Cascadia Code",
    "Cascadia Mono",
    "Consolas",
    "Microsoft YaHei UI",
    "Microsoft YaHei",
]


def ui_font(point_size: float = 9.0) -> QFont:
    font = QFont("Cascadia Code")
    font.setFamilies(UI_FONT_FAMILIES)
    font.setPointSizeF(point_size)
    return font
DEFAULT_FORMULA = r"\int_{-\infty}^{\infty} e^{-x^2}\,\mathrm{d}x = \sqrt{\pi}"
EXAMPLES = {
    "高斯积分": DEFAULT_FORMULA,
    "欧拉恒等式": r"e^{i\pi} + 1 = 0",
    "薛定谔方程": r"i\hbar\frac{\partial}{\partial t}\Psi(\mathbf{r},t) = \hat{H}\Psi(\mathbf{r},t)",
    "矩阵": r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}",
}
MAX_HISTORY = 8
LOGGER = logging.getLogger("mathformula.desktop")


def _configure_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(DATA_DIR / "mathformula.log", encoding="utf-8"),
        ],
        force=True,
    )


def _swatch(color: str) -> QIcon:
    pixmap = QPixmap(18, 18)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#BDB5A6"), 1))
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(QRectF(1.5, 1.5, 15, 15), 4, 4)
    painter.end()
    return QIcon(pixmap)


def _card() -> QFrame:
    card = QFrame()
    card.setObjectName("card")
    shadow = QGraphicsDropShadowEffect(card)
    shadow.setBlurRadius(34)
    shadow.setOffset(0, 9)
    shadow.setColor(QColor(27, 40, 36, 28))
    card.setGraphicsEffect(shadow)
    return card


class RenderThread(QThread):
    """Run one LaTeX compilation off the UI thread."""

    rendered = Signal(object)
    failed = Signal(str, str)

    def __init__(self, request: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.request = request

    def run(self) -> None:  # noqa: D401 - QThread API
        try:
            result = render_formula(**self.request)
        except RenderError as exc:
            self.failed.emit(exc.message, exc.log)
        except Exception as exc:  # noqa: BLE001 - surface unexpected errors in the UI
            LOGGER.exception("Unexpected render failure")
            self.failed.emit(f"渲染失败：{exc}", "")
        else:
            self.rendered.emit(result)


class FormulaPreview(QWidget):
    """Checkerboard transparency stage that paints the vector SVG directly."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._renderer: QSvgRenderer | None = None
        self._message = "点击“生成公式”"
        self._error = False
        self._logo: QSvgRenderer | None = None
        if LOGO_PATH.is_file():
            renderer = QSvgRenderer(str(LOGO_PATH))
            if renderer.isValid():
                self._logo = renderer

    def set_svg(self, path: Path) -> bool:
        renderer = QSvgRenderer(str(path))
        if not renderer.isValid():
            self.set_message("生成的 SVG 无法读取，请重新生成。", error=True)
            return False
        self._renderer = renderer
        self._error = False
        self.update()
        return True

    def set_message(self, message: str, *, error: bool = False) -> None:
        self._renderer = None
        self._message = message
        self._error = error
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(500, 340)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bounds = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(bounds, 15, 15)
        painter.setClipPath(clip)
        painter.fillRect(bounds, QColor("#F8F5EE"))

        # Transparency checkerboard, matching the web preview's light stage.
        tile = 18
        for y in range(int(bounds.top()), int(bounds.bottom()) + 1, tile):
            for x in range(int(bounds.left()), int(bounds.right()) + 1, tile):
                if ((x // tile) + (y // tile)) % 2:
                    painter.fillRect(QRectF(x, y, tile, tile), QColor(27, 40, 36, 12))

        if self._renderer is not None:
            page = self._renderer.defaultSize()
            if page.width() > 0 and page.height() > 0:
                inner = bounds.adjusted(30, 28, -30, -28)
                scale = min(inner.width() / page.width(), inner.height() / page.height())
                width = page.width() * scale
                height = page.height() * scale
                target = QRectF(
                    inner.center().x() - width / 2,
                    inner.center().y() - height / 2,
                    width,
                    height,
                )
                self._renderer.render(painter, target)
        elif self._error:
            painter.setPen(QColor("#A83224"))
            painter.setFont(ui_font(11.0))
            painter.drawText(
                bounds.adjusted(36, 24, -36, -24),
                int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap),
                self._message,
            )
        else:
            if self._logo is not None:
                painter.setOpacity(0.32)
                logo_h = 76.0
                logo_w = logo_h * 1.25
                logo_rect = QRectF(
                    bounds.center().x() - logo_w / 2,
                    bounds.center().y() - 74,
                    logo_w,
                    logo_h,
                )
                self._logo.render(painter, logo_rect)
                painter.setOpacity(1.0)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#E5F1ED"))
                painter.drawRoundedRect(QRectF(bounds.center().x() - 34, bounds.center().y() - 82, 68, 68), 18, 18)
            painter.setPen(QColor("#71807A"))
            painter.setFont(ui_font(10.0))
            painter.drawText(
                bounds.adjusted(24, 0, -24, -10).translated(0, 90),
                Qt.AlignmentFlag.AlignCenter,
                self._message,
            )

        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#CEC6B7"), 1))
        painter.drawRoundedRect(bounds, 15, 15)
        painter.end()


class Backdrop(QWidget):
    """Paint the same warm paper + green glow background as the web UI."""

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#F2EFE8"))
        width = max(self.width(), 1)
        height = max(self.height(), 1)

        def glow(cx: float, cy: float, rx: float, ry: float, color: QColor) -> None:
            painter.save()
            painter.translate(cx, cy)
            painter.scale(max(rx, 1.0), max(ry, 1.0))
            gradient = QRadialGradient(QPointF(0, 0), 1.0)
            gradient.setColorAt(0.0, color)
            transparent = QColor(color)
            transparent.setAlpha(0)
            gradient.setColorAt(0.65, transparent)
            gradient.setColorAt(1.0, transparent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(gradient))
            painter.drawEllipse(QPointF(0, 0), 1.0, 1.0)
            painter.restore()

        glow(0.05 * width, -0.15 * height, 0.75 * width, 0.65 * height, QColor(252, 248, 237, 255))
        glow(1.00 * width, 0.00 * height, 0.625 * width, 0.5625 * height, QColor(18, 107, 90, 20))
        painter.end()


class FormulaEdit(QPlainTextEdit):
    focused = Signal(bool)

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().focusInEvent(event)
        self.focused.emit(True)

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().focusOutEvent(event)
        self.focused.emit(False)


class ChevronComboBox(QComboBox):
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#71807A"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        cx = self.width() - 17.0
        cy = self.height() / 2.0 + 0.5
        painter.drawLine(QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2))
        painter.drawLine(QPointF(cx, cy + 2), QPointF(cx + 4, cy - 2))
        painter.end()


STYLE = r"""
QMainWindow, QDialog {
    background: #F2EFE8;
}
QWidget#root {
    background: transparent;
}
QWidget {
    color: #1B2824;
}
QLabel#brandTitle {
    font-size: 20px;
    font-weight: 700;
}
QLabel#brandSub {
    color: #71807A;
    font-size: 11px;
}
QLabel#eyebrow {
    color: #126B5A;
    font-size: 10px;
    font-weight: 700;
}
QLabel#cardTitle {
    font-size: 24px;
    font-weight: 700;
}
QLabel#cardTitlePreview {
    font-size: 22px;
    font-weight: 700;
}
QLabel#keycap {
    border: 1px solid rgba(27, 40, 36, 0.14);
    border-bottom-width: 2px;
    border-radius: 6px;
    background: rgba(255, 255, 255, 190);
    color: #34423D;
    font-size: 9px;
    font-weight: 600;
    padding: 1px 6px;
}
QLabel#warning {
    color: #B65232;
    font-size: 10px;
}
QLabel#hint, QLabel#muted, QLabel#footer {
    color: #71807A;
    font-size: 11px;
}
QLabel#previewMeta {
    color: #71807A;
    font-size: 11px;
}
QLabel#fieldLabel {
    color: #34423D;
    font-size: 11px;
    font-weight: 600;
}
QLabel#pill {
    border: 1px solid #CEC6B7;
    border-radius: 13px;
    background: rgba(255, 253, 248, 190);
    color: #34423D;
    font-size: 10px;
    font-weight: 600;
    padding: 5px 10px;
}
QLabel#unit {
    color: #71807A;
    font-size: 10px;
}
QLabel#support {
    color: #71807A;
    font-size: 10.5px;
}
QFrame#card {
    background: #FFFDF8;
    border: 1px solid #D8D1C3;
    border-radius: 20px;
}
QFrame#topRule {
    background: #D8D1C3;
    border: 0;
}
QFrame#texBox {
    background: #FFFEFB;
    border: 1px solid #CEC6B7;
    border-radius: 12px;
}
QFrame#texBox[focused="true"] {
    border-color: #126B5A;
}
QPlainTextEdit#texInput {
    border: 0;
    background: transparent;
    color: #1B2824;
    font-size: 10.5pt;
    padding: 10px 12px 8px 12px;
    selection-background-color: #CFE7DF;
}
QWidget#texMeta {
    background: #FBF8F1;
    border-top: 1px dashed #E2DCD0;
    border-bottom-left-radius: 11px;
    border-bottom-right-radius: 11px;
}
QFrame#numberControl {
    background: #FFFEFB;
    border: 1px solid #CEC6B7;
    border-radius: 11px;
}
QToolButton#step {
    border: 0;
    background: transparent;
    color: #71807A;
    font-size: 16px;
}
QToolButton#step:hover {
    background: #F0F8F5;
    color: #0B5144;
}
QDoubleSpinBox#sizeSpin {
    border: 0;
    background: transparent;
    color: #1B2824;
    font-size: 11pt;
    font-weight: 600;
    padding: 0;
}
QFrame#segmented {
    background: #F1EDE4;
    border: 0;
    border-radius: 11px;
}
QPushButton#seg {
    border: 0;
    background: transparent;
    color: #71807A;
    border-radius: 8px;
    padding: 0 10px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#seg:checked {
    background: #FFFEFB;
    color: #0B5144;
    border: 0;
}
QComboBox#fontCombo {
    background: #FFFEFB;
    border: 1px solid #CEC6B7;
    border-radius: 11px;
    color: #1B2824;
    padding: 0 26px 0 11px;
    font-size: 11px;
}
QComboBox#fontCombo::drop-down {
    border: 0;
    width: 22px;
}
QComboBox#fontCombo:hover {
    border-color: #8CB7A8;
}
QComboBox#fontCombo:focus {
    border-color: #126B5A;
}
QComboBox#fontCombo::down-arrow {
    image: none;
    width: 0px;
    height: 0px;
}
QComboBox QAbstractItemView::item {
    min-height: 26px;
    padding: 4px 8px;
}
QComboBox QAbstractItemView {
    background: #FFFDF8;
    border: 1px solid #CEC6B7;
    border-radius: 8px;
    color: #1B2824;
    padding: 4px;
    outline: 0;
    selection-background-color: #E5F1ED;
    selection-color: #0B5144;
}
QPushButton#colorButton {
    background: #FFFEFB;
    border: 1px solid #CEC6B7;
    border-radius: 11px;
    color: #1B2824;
    text-align: left;
    padding: 0 10px;
    font-size: 11px;
}
QPushButton#colorButton:hover {
    border-color: #8CB7A8;
}
QPushButton#colorButton:pressed {
    background: #F0F8F5;
}
QPushButton#primary {
    background: #126B5A;
    color: #FFFDF8;
    border: 1px solid #0B5144;
    border-radius: 12px;
    min-height: 42px;
    padding: 0 18px;
    font-size: 12px;
    font-weight: 700;
}
QPushButton#primary:hover {
    background: #0B5144;
}
QPushButton#primary:pressed {
    background: #083F35;
}
QPushButton#primary:disabled {
    background: #9AB8AE;
    color: #F8FBFA;
    border-color: #8EACA2;
}
QPushButton#secondary {
    background: #FFFEFB;
    color: #34423D;
    border: 1px solid #CEC6B7;
    border-radius: 12px;
    min-height: 40px;
    padding: 0 14px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#secondary:hover {
    border-color: #8CB7A8;
    color: #0B5144;
}
QPushButton#secondary:disabled {
    color: #B8B1A5;
    background: #FAF7F1;
}
QPushButton#chip {
    background: #FAF7F0;
    color: #34423D;
    border: 1px solid #E2DCD0;
    border-radius: 9px;
    min-height: 28px;
    padding: 0 11px;
    font-size: 10.5px;
}
QPushButton#chip:hover {
    background: #F0F8F5;
    border-color: #B7D4C8;
    color: #0B5144;
}
QPushButton#advancedToggle {
    border: 0;
    background: transparent;
    color: #34423D;
    font-size: 11px;
    font-weight: 600;
    text-align: left;
    padding: 4px 0;
}
QPushButton#advancedToggle:hover {
    color: #0B5144;
}
QPushButton#linkButton {
    border: 0;
    background: transparent;
    color: #71807A;
    font-size: 11px;
    padding: 2px 0;
}
QPushButton#linkButton:hover {
    color: #0B5144;
}
QListWidget#history {
    background: #FBF8F1;
    border: 1px solid #E5DED2;
    border-radius: 10px;
    padding: 4px;
    outline: 0;
}
QListWidget#history::item {
    border: 1px solid transparent;
    border-radius: 7px;
    color: #34423D;
    padding: 5px 8px;
    font-size: 10.5px;
}
QListWidget#history::item:hover {
    background: #F0F8F5;
}
QListWidget#history::item:selected {
    background: #E5F1ED;
    border-color: #C9E2D9;
    color: #0B5144;
}
QCheckBox {
    color: #34423D;
    font-size: 11px;
    spacing: 8px;
}
QCheckBox#autoCopy::indicator {
    width: 18px;
    height: 18px;
}
QCheckBox#autoCopy::indicator:unchecked {
    image: url(static/check-off.svg);
}
QCheckBox#autoCopy::indicator:checked {
    image: url(static/check-on.svg);
}
QLabel#note {
    color: #71807A;
    font-size: 10.5px;
}
QLabel#dialogTitle {
    color: #0B5144;
    font-size: 14px;
    font-weight: 700;
}
QLabel#dialogHint {
    color: #71807A;
    font-size: 11px;
}
QPlainTextEdit#preambleEdit {
    background: #FFFEFB;
    border: 1px solid #CEC6B7;
    border-radius: 10px;
    color: #1B2824;
    font-size: 10.5pt;
    padding: 8px 10px;
}
QScrollBar:vertical {
    background: transparent;
    width: 9px;
    margin: 2px 1px;
}
QScrollBar::handle:vertical {
    background: #D8D1C3;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #BFC6BE;
}
QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical {
    height: 0px;
    border: 0px;
    background: transparent;
}
QScrollBar::add-page:vertical,
QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollBar:horizontal {
    background: transparent;
    height: 9px;
    margin: 1px 2px;
}
QScrollBar::handle:horizontal {
    background: #D8D1C3;
    border-radius: 4px;
    min-width: 24px;
}
QScrollBar::handle:horizontal:hover {
    background: #BFC6BE;
}
QScrollBar::add-line:horizontal,
QScrollBar::sub-line:horizontal {
    width: 0px;
    border: 0px;
    background: transparent;
}
QScrollBar::add-page:horizontal,
QScrollBar::sub-page:horizontal {
    background: transparent;
}
"""


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self.setWindowTitle(f"MathFormula · TeX 转 EMF")
        self.setWindowIcon(QIcon(str(ICON_PATH)) if ICON_PATH.is_file() else QIcon())
        self.resize(1280, 900)
        self.setMinimumSize(1000, 510)

        settings_path = os.environ.get("MATHFORMULA_DESKTOP_SETTINGS")
        if settings is not None:
            self.settings = settings
        elif settings_path:
            self.settings = QSettings(settings_path, QSettings.Format.IniFormat)
        else:
            self.settings = QSettings("MathFormula", "MathFormula")

        self._thread: RenderThread | None = None
        self._compact = False
        self._compact_widgets: list[QWidget] = []
        self._busy = False
        self._pending_copy = False
        self.result: RenderResult | None = None
        self._color = "#000000"
        self._history: list[dict] = []
        self.preamble = ""
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(self._restore_status)

        self._build_ui()
        self._load_settings()
        self._refresh_history()
        self._update_char_count()
        self._check_engine_status()
        self._update_advanced_label()

        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut.activated.connect(self._generate_clicked)
        self._shortcut = shortcut

    # ---- main window construction ----------------------------------------
    def _build_ui(self) -> None:
        central = Backdrop()
        central.setObjectName("root")
        self.setCentralWidget(central)
        main = QVBoxLayout(central)
        main.setContentsMargins(26, 22, 26, 16)
        main.setSpacing(16)

        header_bar = QWidget()
        header_bar.setObjectName("headerBar")
        header_bar.setLayout(self._build_header())
        self._compact_widgets.append(header_bar)
        main.addWidget(header_bar)
        rule = QFrame()
        rule.setObjectName("topRule")
        rule.setFixedHeight(1)
        self._compact_widgets.append(rule)
        main.addWidget(rule)

        cards = QHBoxLayout()
        cards.setSpacing(20)
        self._left_card = self._build_left_card()
        self._right_card = self._build_right_card()
        cards.addWidget(self._left_card, 11, Qt.AlignmentFlag.AlignTop)
        cards.addWidget(self._right_card, 9, Qt.AlignmentFlag.AlignTop)
        self._cards_layout = cards
        main.addLayout(cards, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)
        footer.addWidget(self._label("纯本地运行 · 公式与图片不会上传", "footer"))
        footer.addStretch(1)
        footer.addWidget(self._label("LaTeX 排版 · 矢量轮廓 · 透明背景", "footer"))
        footer_bar = QWidget()
        footer_bar.setObjectName("footerBar")
        footer_bar.setLayout(footer)
        self._compact_widgets.append(footer_bar)
        main.addWidget(footer_bar)

    @staticmethod
    def _label(text: str, object_name: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName(object_name)
        return label

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(12)
        if LOGO_PATH.is_file():
            logo = QSvgWidget(str(LOGO_PATH))
            logo.setFixedSize(60, 48)
            logo.setStyleSheet("background: transparent;")
            header.addWidget(logo)
        else:
            mark = QLabel("TeX")
            mark.setStyleSheet("background:#126B5A;color:#FFFDF8;border-radius:12px;padding:10px;")
            mark.setFixedSize(60, 48)
            mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            header.addWidget(mark)

        brand = QVBoxLayout()
        brand.setSpacing(0)
        title = QLabel("MathFormula")
        title.setObjectName("brandTitle")
        title_font = title.font()
        title_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -0.4)
        title.setFont(title_font)
        brand.addWidget(title)
        sub = QLabel("TeX → 透明矢量 EMF")
        sub.setObjectName("brandSub")
        sub_font = sub.font()
        sub_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        sub.setFont(sub_font)
        brand.addWidget(sub)
        header.addLayout(brand)
        header.addStretch(1)

        header.addWidget(self._label("本机渲染", "pill"))
        header.addSpacing(6)
        self.status_dot = QLabel()
        self.status_dot.setFixedSize(8, 8)
        self.status_dot.setStyleSheet("background:#B9B2A4;border-radius:4px;")
        header.addWidget(self.status_dot)
        self.status_text = QLabel("检测中…")
        self.status_text.setStyleSheet("color:#34423D;font-size:11px;")
        header.addWidget(self.status_text)
        return header

    def _field(self, label_text: str, control: QWidget) -> QWidget:
        field = QWidget()
        layout = QVBoxLayout(field)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self._label(label_text, "fieldLabel"))
        layout.addWidget(control)
        return field

    def _build_left_card(self) -> QFrame:
        card = _card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(14)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        eyebrow = self._label("01 / 输入", "eyebrow")
        eyebrow_font = eyebrow.font()
        eyebrow_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
        eyebrow.setFont(eyebrow_font)
        titles.addWidget(eyebrow)
        title = self._label("写下一个公式", "cardTitle")
        titles.addWidget(title)
        head.addLayout(titles)
        head.addStretch(1)
        hint = self._label("不需要 $ 符号", "hint")
        head.addWidget(hint, 0, Qt.AlignmentFlag.AlignTop)
        self._compact_widgets.extend([eyebrow, title, hint])
        layout.addLayout(head)

        layout.addWidget(self._build_editor(), 1)
        self.examples_wrap = QWidget()
        self.examples_wrap.setLayout(self._build_examples())
        self._compact_widgets.append(self.examples_wrap)
        layout.addWidget(self.examples_wrap)
        layout.addLayout(self._build_fields())
        layout.addLayout(self._build_generate_row())

        self.advanced_btn = QPushButton()
        self.advanced_btn.setObjectName("advancedToggle")
        self.advanced_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.advanced_btn.clicked.connect(self._open_advanced)
        layout.addWidget(self.advanced_btn)

        self.history_wrap = self._build_history()
        layout.addWidget(self.history_wrap)
        return card

    def _build_editor(self) -> QFrame:
        box = QFrame()
        box.setObjectName("texBox")
        self.tex_box = box
        box.setProperty("focused", False)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.editor = FormulaEdit()
        self.editor.setObjectName("texInput")
        self.editor.focused.connect(self._set_tex_focus)
        self.editor.setPlaceholderText(
            r"例如：\int_{-\infty}^{\infty} e^{-x^2}\,\mathrm{d}x = \sqrt{\pi}"
        )
        self.editor.setMinimumHeight(96)
        self.editor.setFrameShape(QFrame.Shape.NoFrame)
        self.editor.setFont(ui_font(10.0))
        self.editor.setTabStopDistance(self.editor.fontMetrics().horizontalAdvance(" ") * 4)
        palette = self.editor.palette()
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#A8A297"))
        self.editor.setPalette(palette)
        self.editor.textChanged.connect(self._update_char_count)
        layout.addWidget(self.editor)

        meta = QWidget()
        meta.setObjectName("texMeta")
        meta_layout = QHBoxLayout(meta)
        meta_layout.setContentsMargins(12, 6, 12, 6)
        meta_layout.setSpacing(8)
        meta_layout.addWidget(self._label("支持 amsmath · mathtools · bm · xcolor", "support"))
        meta_layout.addStretch(1)
        self.count_label = self._label("0 字符", "support")
        meta_layout.addWidget(self.count_label)
        layout.addWidget(meta)
        return box

    def _build_examples(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(7)
        row.addWidget(self._label("试试", "hint"))
        for name, formula in EXAMPLES.items():
            button = QPushButton(name)
            button.setObjectName("chip")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, value=formula: self._insert_example(value))
            row.addWidget(button)
        row.addStretch(1)
        return row

    def _build_fields(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)

        size_frame = QFrame()
        size_frame.setObjectName("numberControl")
        size_frame.setFixedHeight(48)
        size_layout = QHBoxLayout(size_frame)
        size_layout.setContentsMargins(2, 0, 4, 0)
        size_layout.setSpacing(0)
        minus = QToolButton()
        minus.setObjectName("step")
        minus.setText("−")
        minus.setFixedSize(28, 46)
        minus.setCursor(Qt.CursorShape.PointingHandCursor)
        minus.clicked.connect(lambda: self._nudge_size(-1))
        self.size_spin = QDoubleSpinBox()
        self.size_spin.setObjectName("sizeSpin")
        self.size_spin.setRange(6, 200)
        self.size_spin.setDecimals(1)
        self.size_spin.setSingleStep(1)
        self.size_spin.setValue(36)
        self.size_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.size_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.size_spin.setKeyboardTracking(False)
        self.size_spin.setMinimumWidth(40)
        plus = QToolButton()
        plus.setObjectName("step")
        plus.setText("+")
        plus.setFixedSize(28, 46)
        plus.setCursor(Qt.CursorShape.PointingHandCursor)
        plus.clicked.connect(lambda: self._nudge_size(1))
        unit = self._label("pt", "unit")
        size_layout.addWidget(minus)
        size_layout.addWidget(self.size_spin)
        size_layout.addWidget(plus)
        size_layout.addWidget(unit)

        style_frame = QFrame()
        style_frame.setObjectName("segmented")
        style_frame.setFixedHeight(48)
        style_layout = QHBoxLayout(style_frame)
        style_layout.setContentsMargins(2, 2, 2, 2)
        style_layout.setSpacing(0)
        self.display_btn = QPushButton("整行")
        self.display_btn.setObjectName("seg")
        self.display_btn.setCheckable(True)
        self.display_btn.setChecked(True)
        self.inline_btn = QPushButton("行内")
        self.inline_btn.setObjectName("seg")
        self.inline_btn.setCheckable(True)
        self.style_group = QButtonGroup(self)
        self.style_group.setExclusive(True)
        self.style_group.addButton(self.display_btn)
        self.style_group.addButton(self.inline_btn)
        style_layout.addWidget(self.display_btn)
        style_layout.addWidget(self.inline_btn)
        for button in (self.display_btn, self.inline_btn):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedHeight(44)
            effect = QGraphicsDropShadowEffect(button)
            effect.setBlurRadius(8)
            effect.setOffset(0, 2)
            effect.setColor(QColor(27, 40, 36, 28))
            effect.setEnabled(button.isChecked())
            button.setGraphicsEffect(effect)
            button.toggled.connect(lambda checked, current=effect: current.setEnabled(checked))

        self.font_combo = ChevronComboBox()
        self.font_combo.setObjectName("fontCombo")
        self.font_combo.setFixedHeight(48)
        self.font_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        descriptions = {
            "stix2": "STIX Two Math — 现代 Times 风格数学字体",
            "newtx": "New TX Math — Times 风格的现代数学字体",
            "cm": "Computer Modern — 传统 LaTeX 默认数学字体",
        }
        for key, option in FONT_OPTIONS.items():
            label = option["label"].replace(" Math", "")
            self.font_combo.addItem(label, key)
            self.font_combo.setItemData(
                self.font_combo.count() - 1,
                descriptions.get(key, option["label"]),
                Qt.ItemDataRole.ToolTipRole,
            )
        self.font_combo.setToolTip("生成公式使用的数学字体；默认 STIX Two。")

        self.color_btn = QPushButton("#000000")
        self.color_btn.setObjectName("colorButton")
        self.color_btn.setFixedHeight(48)
        self.color_btn.setIcon(_swatch(self._color))
        self.color_btn.setIconSize(QSize(18, 18))
        self.color_btn.setFont(ui_font(9.0))
        self.color_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.color_btn.clicked.connect(self._choose_color)

        row.addWidget(self._field("字号", size_frame), 10)
        row.addWidget(self._field("公式样式", style_frame), 10)
        row.addWidget(self._field("数学字体", self.font_combo), 12)
        row.addWidget(self._field("颜色", self.color_btn), 8)
        return row

    def _build_generate_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        self.generate_btn = QPushButton("生成公式")
        self.generate_btn.setObjectName("primary")
        self.generate_btn.setMinimumWidth(158)
        self.generate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.generate_btn.setToolTip("生成公式（Ctrl+Enter）")
        self.generate_btn.clicked.connect(self._generate_clicked)
        self.auto_copy = QCheckBox("生成后自动复制 EMF")
        self.auto_copy.setObjectName("autoCopy")
        self.auto_copy.setChecked(True)
        row.addWidget(self.generate_btn)
        row.addWidget(self._label("Ctrl+Enter", "keycap"))
        row.addSpacing(8)
        row.addWidget(self.auto_copy)
        row.addStretch(1)
        return row

    def _build_history(self) -> QWidget:
        wrapper = QWidget()
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        head = QHBoxLayout()
        head.addWidget(self._label("最近", "fieldLabel"))
        head.addStretch(1)
        clear = QPushButton("清空")
        clear.setObjectName("linkButton")
        clear.setCursor(Qt.CursorShape.PointingHandCursor)
        clear.clicked.connect(self._clear_history)
        head.addWidget(clear)
        layout.addLayout(head)
        self.history_list = QListWidget()
        self.history_list.setObjectName("history")
        self.history_list.setFont(ui_font(9.0))
        self.history_list.setFixedHeight(132)
        self.history_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.history_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.history_list.setCursor(Qt.CursorShape.PointingHandCursor)
        self.history_list.itemClicked.connect(self._on_history_clicked)
        layout.addWidget(self.history_list)
        return wrapper

    def _build_right_card(self) -> QFrame:
        card = _card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(15)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        eyebrow = self._label("02 / 预览", "eyebrow")
        eyebrow_font = eyebrow.font()
        eyebrow_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5)
        eyebrow.setFont(eyebrow_font)
        titles.addWidget(eyebrow)
        title = self._label("矢量画面", "cardTitlePreview")
        titles.addWidget(title)
        head.addLayout(titles)
        head.addStretch(1)
        self.preview_meta = self._label("—", "previewMeta")
        self.preview_meta.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        head.addWidget(self.preview_meta, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(head)
        self._compact_widgets.extend([eyebrow, title, self.preview_meta])

        self.preview = FormulaPreview()
        layout.addWidget(self.preview, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.copy_emf_btn = QPushButton("复制 EMF")
        self.copy_emf_btn.setObjectName("primary")
        self.copy_emf_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_emf_btn.clicked.connect(self._copy_emf)
        self.save_btn = QPushButton("下载 .emf")
        self.save_btn.setObjectName("secondary")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self._save_emf)
        self.copy_word_btn = QPushButton("复制到 Word（基线对齐）")
        self.copy_word_btn.setObjectName("secondary")
        self.copy_word_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_word_btn.clicked.connect(self._copy_word)
        for button in (self.copy_emf_btn, self.save_btn, self.copy_word_btn):
            button.setEnabled(False)
        actions.addWidget(self.copy_emf_btn)
        actions.addWidget(self.save_btn)
        actions.addWidget(self.copy_word_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.preview_status = self._label("等待生成", "muted")
        layout.addWidget(self.preview_status)
        self.warning_label = self._label("", "warning")
        self.warning_label.setWordWrap(True)
        self.warning_label.setVisible(False)
        layout.addWidget(self.warning_label)

        notes = QLabel(
            "<b>PowerPoint：</b>用“复制 EMF”，Ctrl V 后是独立图片，可任意缩放。"
            "PPT 的文字框不支持行内图片；想让公式跟文字同行，"
            "可以把整句（含文字）用 \\text{...} 渲染成一张图，或摆好后分组。<br><br>"
            "<b>Word 行内：</b>用“复制到 Word（基线对齐）”，分式、积分上下限和下标会按 TeX 深度自动对齐到正文基线。"
        )
        notes.setObjectName("note")
        notes.setTextFormat(Qt.TextFormat.RichText)
        notes.setWordWrap(True)
        self._compact_widgets.append(notes)
        layout.addWidget(notes)
        return card

    # ---- settings and small controls ------------------------------------
    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._update_compact_mode()

    def _update_compact_mode(self) -> None:
        compact = self.width() < 1080 or self.height() < 640
        if compact == self._compact:
            return
        self._compact = compact
        for widget in self._compact_widgets:
            widget.setVisible(not compact)
        # Compact layout: smaller preview floor and no top alignment, so
        # both cards share the same height instead of leaving a gap.
        self.preview.setMinimumHeight(160 if compact else 220)
        alignment = Qt.Alignment() if compact else Qt.AlignmentFlag.AlignTop
        self._cards_layout.setAlignment(self._left_card, alignment)
        self._cards_layout.setAlignment(self._right_card, alignment)
        self._refresh_history()

    def _center_window(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        self.move(available.center() - self.rect().center())

    def _load_settings(self) -> None:
        formula = self.settings.value("formula", DEFAULT_FORMULA)
        if not isinstance(formula, str) or not formula.strip():
            formula = DEFAULT_FORMULA
        try:
            size = float(self.settings.value("size", 36.0))
        except (TypeError, ValueError):
            size = 36.0
        size = max(6.0, min(200.0, size))
        display = self.settings.value("display", True, type=bool)
        try:
            font_version = int(self.settings.value("font_default_version", 1) or 1)
        except (TypeError, ValueError):
            font_version = 1
        if font_version < 2:
            # The 1.1 default was STIX Two; 1.2 switches the default back to CM.
            self.settings.setValue("font", DEFAULT_FONT)
            self.settings.setValue("font_default_version", 2)
        font = str(self.settings.value("font", DEFAULT_FONT) or DEFAULT_FONT)
        if font not in FONT_OPTIONS:
            font = DEFAULT_FONT
        color = str(self.settings.value("color", "#000000") or "#000000")
        if not QColor(color).isValid():
            color = "#000000"
        preamble = ""
        loaded_file = False
        if PREAMBLE_PATH.is_file():
            try:
                preamble = PREAMBLE_PATH.read_text(encoding="utf-8-sig")
                loaded_file = True
            except OSError:
                LOGGER.exception("无法读取额外导言区文件：%s", PREAMBLE_PATH)
        if not loaded_file:
            saved = self.settings.value("preamble", "")
            if isinstance(saved, str):
                preamble = saved
                self.preamble = preamble
                if preamble.strip():
                    self._write_preamble_file()
        self.preamble = preamble

        self.editor.setPlainText(formula)
        self.size_spin.setValue(size)
        self.display_btn.setChecked(display)
        self.inline_btn.setChecked(not display)
        index = self.font_combo.findData(font)
        self.font_combo.setCurrentIndex(index if index >= 0 else 0)
        self._set_color(color)
        self.auto_copy.setChecked(self.settings.value("auto_copy", True, type=bool))
        self._update_advanced_label()

        raw_history = self.settings.value("history", "")
        if isinstance(raw_history, str) and raw_history:
            try:
                parsed = json.loads(raw_history)
            except (ValueError, TypeError):
                parsed = []
            if isinstance(parsed, list):
                entries = []
                for entry in parsed:
                    if isinstance(entry, dict):
                        entry.pop("preamble", None)
                        entries.append(entry)
                self._history = entries[:MAX_HISTORY]

        geometry = self.settings.value("geometry")
        if geometry is None or not self.restoreGeometry(geometry):
            self._center_window()

    def _save_settings(self) -> None:
        self.settings.setValue("formula", self.editor.toPlainText())
        self.settings.setValue("size", float(self.size_spin.value()))
        self.settings.setValue("display", self.display_btn.isChecked())
        self.settings.setValue("font", self.font_combo.currentData() or DEFAULT_FONT)
        self.settings.setValue("color", self._color)
        self.settings.setValue("auto_copy", self.auto_copy.isChecked())
        self.settings.setValue("preamble", self.preamble)
        self.settings.setValue("history", json.dumps(self._history, ensure_ascii=False))
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.sync()
        self._write_preamble_file()

    def _write_preamble_file(self) -> bool:
        try:
            PREAMBLE_PATH.parent.mkdir(parents=True, exist_ok=True)
            temp_path = PREAMBLE_PATH.with_name(PREAMBLE_PATH.name + ".tmp")
            temp_path.write_text(self.preamble, encoding="utf-8")
            os.replace(temp_path, PREAMBLE_PATH)
            return True
        except OSError:
            LOGGER.exception("无法写入额外导言区文件：%s", PREAMBLE_PATH)
            return False

    def _persist_preamble(self) -> None:
        self.settings.setValue("preamble", self.preamble)
        self.settings.sync()
        if not self._write_preamble_file():
            self._warn(
                f"无法写入额外导言区文件：\n{PREAMBLE_PATH}\n"
                "导言仍保存在应用设置中，请检查磁盘权限。"
            )

    def _update_char_count(self) -> None:
        self.count_label.setText(f"{len(self.editor.toPlainText())} 字符")

    def _set_tex_focus(self, focused: bool) -> None:
        self.tex_box.setProperty("focused", focused)
        self.tex_box.style().unpolish(self.tex_box)
        self.tex_box.style().polish(self.tex_box)
        self.tex_box.update()

    def _insert_example(self, formula: str) -> None:
        self.editor.setPlainText(formula)
        self.editor.setFocus()

    def _nudge_size(self, delta: float) -> None:
        self.size_spin.setValue(max(self.size_spin.minimum(), min(self.size_spin.maximum(), self.size_spin.value() + delta)))

    def _set_color(self, color: str) -> None:
        parsed = QColor(color)
        if not parsed.isValid():
            parsed = QColor("#000000")
        self._color = parsed.name().upper()
        self.color_btn.setText(self._color)
        self.color_btn.setIcon(_swatch(self._color))

    def _choose_color(self) -> None:
        color = QColorDialog.getColor(QColor(self._color), self, "选择公式颜色")
        if color.isValid():
            self._set_color(color.name().upper())

    def _update_advanced_label(self) -> None:
        state = "    ● 已保存" if self.preamble.strip() else "    ＋"
        self.advanced_btn.setText(f"高级设置    额外宏包 / 自定义命令{state}")

    def _open_advanced(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("高级设置")
        dialog.resize(660, 420)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        title = self._label("额外宏包 / 自定义命令", "dialogTitle")
        hint = self._label(
            r"这些内容会插入导言区；不要包含 \begin{document}。"
            r"选择 STIX Two / New TX 时，冲突的 amssymb 会自动忽略；"
            r"STIX Two 同时遇到 mathrsfs 和 esint 时还会忽略 mathrsfs。",
            "dialogHint",
        )
        hint.setWordWrap(True)
        storage = self._label(
            f"保存后立即写入本机，并同步到 {PREAMBLE_PATH}。历史记录不会覆盖这段导言。",
            "dialogHint",
        )
        storage.setWordWrap(True)
        edit = QPlainTextEdit()
        edit.setObjectName("preambleEdit")
        edit.setPlaceholderText(r"\usepackage{...}")
        edit.setPlainText(self.preamble)
        layout.addWidget(title)
        layout.addWidget(hint)
        layout.addWidget(storage)
        layout.addWidget(edit, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("secondary")
        save = QPushButton("保存")
        save.setObjectName("primary")
        cancel.clicked.connect(dialog.reject)
        save.clicked.connect(dialog.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.preamble = edit.toPlainText()
            self._update_advanced_label()
            self._persist_preamble()

    def _refresh_history(self) -> None:
        self.history_list.clear()
        for entry in self._history:
            formula = str(entry.get("formula", "")).replace("\n", " ").strip()
            if not formula:
                continue
            try:
                size = float(entry.get("size", entry.get("size_pt", 36)))
            except (TypeError, ValueError):
                size = 36.0
            short = formula if len(formula) <= 58 else formula[:55] + "…"
            item = QListWidgetItem(f"{short} · {size:g} pt")
            item.setFont(ui_font(9.0))
            item.setData(Qt.ItemDataRole.UserRole, entry)
            item.setToolTip(formula)
            self.history_list.addItem(item)
        count = self.history_list.count()
        self.history_wrap.setVisible(count > 0 and not self._compact)
        if count:
            self.history_list.setFixedHeight(min(132, 14 + count * 30))

    def _add_history(self, values: dict) -> None:
        entry = {
            "formula": values["formula"],
            "size": round(float(values["size"]), 2),
            "display": bool(values["display"]),
            "font": values["font"],
            "color": values["color"],
        }
        signature = (
            entry["formula"],
            entry["size"],
            entry["display"],
            entry["font"],
            entry["color"],
        )
        self._history = [
            old
            for old in self._history
            if (
                old.get("formula"),
                round(float(old.get("size", old.get("size_pt", 0))), 2),
                bool(old.get("display", True)),
                old.get("font", DEFAULT_FONT),
                old.get("color", "#000000"),
            )
            != signature
        ]
        self._history.insert(0, entry)
        self._history = self._history[:MAX_HISTORY]
        self._refresh_history()
        self._save_settings()

    def _apply_entry(self, entry: dict) -> None:
        formula = entry.get("formula")
        if not isinstance(formula, str):
            return
        self.editor.setPlainText(formula)
        try:
            size = float(entry.get("size", entry.get("size_pt", 36)))
        except (TypeError, ValueError):
            size = 36.0
        self.size_spin.setValue(max(6.0, min(200.0, size)))
        display = bool(entry.get("display", True))
        self.display_btn.setChecked(display)
        self.inline_btn.setChecked(not display)
        font = str(entry.get("font", DEFAULT_FONT))
        index = self.font_combo.findData(font if font in FONT_OPTIONS else DEFAULT_FONT)
        self.font_combo.setCurrentIndex(index if index >= 0 else 0)
        color = str(entry.get("color", "#000000"))
        self._set_color(color)
        self._update_advanced_label()

    def _on_history_clicked(self, item: QListWidgetItem) -> None:
        if self._thread is not None:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, dict):
            return
        self._apply_entry(entry)
        self._start_render(copy_after=self.auto_copy.isChecked())

    def _clear_history(self) -> None:
        self._history = []
        self._refresh_history()
        self._save_settings()

    def _check_engine_status(self) -> None:
        status = get_status()
        if status.get("ready"):
            self.status_dot.setStyleSheet("background:#2E9B75;border-radius:4px;")
            self.status_text.setText("LaTeX 已就绪")
            self.status_text.setToolTip(
                f"latex: {status.get('latex', '')}\ndvisvgm: {status.get('dvisvgm', '')}"
            )
        else:
            self.status_dot.setStyleSheet("background:#B65232;border-radius:4px;")
            self.status_text.setText("LaTeX 未就绪")
            self.status_text.setToolTip(str(status.get("error", "未找到 LaTeX 环境")))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        if self._thread is not None and self._thread.isRunning():
            self._thread.wait(30000)
        self._save_settings()
        super().closeEvent(event)

    # ---- rendering, preview, and clipboard --------------------------------
    def _current_values(self) -> dict:
        return {
            "formula": self.editor.toPlainText(),
            "size": float(self.size_spin.value()),
            "display": self.display_btn.isChecked(),
            "color": self._color,
            "preamble": self.preamble,
            "font": self.font_combo.currentData() or DEFAULT_FONT,
        }

    def _generate_clicked(self) -> None:
        if self._thread is not None:
            return
        self._start_render(copy_after=self.auto_copy.isChecked())

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.generate_btn.setEnabled(not busy)
        self.generate_btn.setText("排版中…" if busy else "生成公式")
        self.generate_btn.setCursor(
            Qt.CursorShape.WaitCursor if busy else Qt.CursorShape.PointingHandCursor
        )

    def _set_copy_enabled(self, enabled: bool) -> None:
        self.copy_emf_btn.setEnabled(enabled)
        self.save_btn.setEnabled(enabled)
        self.copy_word_btn.setEnabled(enabled)

    def _start_render(self, *, copy_after: bool) -> None:
        if self._thread is not None:
            return
        values = self._current_values()
        self._render_values = values
        self._pending_copy = copy_after
        self.result = None
        self._set_copy_enabled(False)
        self._set_busy(True)
        self._status_timer.stop()
        self.preview.set_message("排版中…")
        self.preview_meta.setText("—")
        self.preview_status.setText("排版中…")
        self.warning_label.setVisible(False)

        request = {
            "raw_tex": values["formula"],
            "size_pt": values["size"],
            "display": values["display"],
            "color": values["color"],
            "preamble": values["preamble"],
            "font": values["font"],
            "use_cache": True,
        }
        thread = RenderThread(request, self)
        self._thread = thread
        thread.rendered.connect(self._on_rendered)
        thread.failed.connect(self._on_failed)
        thread.finished.connect(self._on_thread_finished)
        thread.start()

    def _on_rendered(self, result: RenderResult) -> None:
        self._set_busy(False)
        self.result = result
        if not self.preview.set_svg(result.svg_path):
            self._set_copy_enabled(False)
            self.preview_status.setText("预览加载失败")
            self._warn("生成的 SVG 无法读取，请重新生成。")
            self._pending_copy = False
            return
        self.preview_meta.setText(
            f"{result.width_pt:.4g} × {result.height_pt:.4g} pt · 透明"
        )
        self._set_copy_enabled(True)
        self.preview_status.setText(self._result_status(result))
        if result.warnings:
            names = "、".join(result.warnings)
            self.warning_label.setText(f"已自动忽略与当前字体冲突的宏包：{names}（当前字体已提供对应符号）")
            self.warning_label.setVisible(True)
        else:
            self.warning_label.setVisible(False)
        self._add_history(self._render_values)
        auto_copy = self._pending_copy
        self._pending_copy = False
        if auto_copy:
            self._copy_emf()

    def _on_failed(self, message: str, log: str) -> None:
        self._set_busy(False)
        self.result = None
        self._set_copy_enabled(False)
        self._pending_copy = False
        self._status_timer.stop()
        self.preview.set_message("渲染失败\n" + message, error=True)
        self.preview_meta.setText("—")
        self.preview_status.setText("渲染失败")
        self.warning_label.setVisible(False)
        self._show_error(message, log)

    def _on_thread_finished(self) -> None:
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.deleteLater()

    def _result_status(self, result: RenderResult) -> str:
        font = FONT_OPTIONS.get(result.font, {}).get("label", result.font).replace(" Math", "")
        style = "整行" if result.display else "行内"
        kb = result.emf_bytes / 1024.0
        cache = " · 缓存" if result.cached else ""
        return f"已就绪 · {font} · {result.size_pt:g} pt · {style} · {kb:.1f} KB{cache}"

    def _restore_status(self) -> None:
        if self._busy:
            return
        if self.result is None:
            self.preview_status.setText("等待生成")
        else:
            self.preview_status.setText(self._result_status(self.result))

    def _notify(self, message: str) -> None:
        self.preview_status.setText(message)
        self._status_timer.start(2600)

    def _copy_emf(self) -> None:
        if self.result is None:
            return
        try:
            copy_emf(self.result.emf_path)
        except ClipboardError as exc:
            self._warn(str(exc))
            return
        self._notify("✓ 已复制 EMF 到剪贴板")

    def _copy_word(self) -> None:
        if self.result is None:
            return
        try:
            copy_word_inline(
                self.result.emf_path,
                self.result.width_pt,
                self.result.height_pt,
                self.result.depth_pt,
            )
        except ClipboardError as exc:
            self._warn(str(exc))
            return
        self._notify("✓ 已复制 Word 行内 RTF（基线对齐）")

    def _save_emf(self) -> None:
        if self.result is None:
            return
        base_dir = str(self.settings.value("last_export_dir", str(Path.home())))
        filename, _selected = QFileDialog.getSaveFileName(
            self,
            "保存 EMF",
            str(Path(base_dir) / "formula.emf"),
            "EMF 图片 (*.emf)",
        )
        if not filename:
            return
        destination = Path(filename)
        if destination.suffix.lower() != ".emf":
            destination = destination.with_suffix(".emf")
        try:
            shutil.copyfile(self.result.emf_path, destination)
        except OSError as exc:
            self._warn(f"无法保存 EMF：{exc}")
            return
        self.settings.setValue("last_export_dir", str(destination.parent))
        self.settings.sync()
        self._notify(f"✓ 已保存到 {destination.name}")

    def _warn(self, message: str) -> None:
        QMessageBox.warning(self, "MathFormula", message)

    def _show_error(self, message: str, log: str) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("MathFormula")
        box.setText("公式渲染失败")
        box.setInformativeText(message)
        if log:
            box.setDetailedText(log)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    try:
        os.chdir(ROOT)
    except OSError:
        pass
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MathFormula.Desktop")
        except Exception:  # noqa: BLE001 - cosmetic taskbar grouping only
            pass
    app = QApplication(sys.argv if argv is None else [sys.argv[0], *argv])
    app.setApplicationName("MathFormula")
    app.setOrganizationName("MathFormula")
    app.setStyle("Fusion")
    app.setFont(ui_font(9.0))
    app.setStyleSheet(STYLE)
    if ICON_PATH.is_file():
        app.setWindowIcon(QIcon(str(ICON_PATH)))
    window = MainWindow()
    window.show()
    window.raise_()
    window.activateWindow()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

