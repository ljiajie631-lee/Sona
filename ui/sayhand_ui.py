"""Polished Sona-faithful UI + Adaptive Translucent Smart Note Overlay for SonaDesk.

Design sources:
- Light minimal language, spacing, 3D ball layers (`ball.png` + `light.png` +
  `pen.png`), pastel halo, 3D keycaps, and spring-animated sliding pills from
  `sayhand_core/assets/settings.html` and `sayhand_core/src/ball.rs`.
- Topmost translucent adaptive-contrast note overlay (`SmartNoteOverlay`):
  scans the active screen for a text-free blank region, adapts white/black
  polarity to the underlying background, auto-fades short answers, keeps long
  multi-step notes open, and reveals a circular close button (`×`) only when
  the cursor moves to the top-right corner.
- Analytical damped-spring physics from `ui/spring.py` (wobble / Core Animation).
"""
from __future__ import annotations

import io
import math
from pathlib import Path
import re
import runpy

from PIL import Image, ImageChops, ImageFilter
from PySide6.QtCore import QBuffer, QEvent, QIODevice, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"

try:
    _spring_mod = runpy.run_path(str(HERE / "spring.py"))
    Spring = _spring_mod["Spring"]
except Exception:
    Spring = None

# Exact design tokens from sayhand_core/assets/settings.html & src/ball.rs
C_BG = "#fcfcfd"
C_WHITE = "#ffffff"
C_SOFT = "#f1f2f4"
C_OVER = "#e5e7ec"
C_DOWN = "#d9dce2"
C_BTN = "#2c303a"
C_BTN_HOVER = "#404654"
C_INK = "#22252d"
C_SUB = "#646771"
C_LINE = "#e6e7ea"
C_SHINE = QColor(118, 146, 255)


def load_pixmap(name: str) -> QPixmap:
    path = ASSETS / name
    if path.is_file():
        return QPixmap(str(path))
    return QPixmap()


def compose_ball_pixmap(
    size: int,
    pointer_in: bool = True,
    enabled: bool = True,
    with_light: bool = True,
) -> QPixmap:
    """HiDPI-crisp 3D Sona ball with specular light layer and optional pointer."""
    dpr = 2
    px = size * dpr
    canvas = QPixmap(px, px)
    canvas.setDevicePixelRatio(dpr)
    canvas.fill(Qt.transparent)
    p = QPainter(canvas)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    ball = load_pixmap("ball.png" if enabled else "ball-off.png")
    if not ball.isNull():
        p.drawPixmap(QRect(0, 0, size, size), ball)
    if with_light and enabled:
        light = load_pixmap("light.png")
        if not light.isNull():
            p.setOpacity(0.55)
            p.drawPixmap(QRect(0, 0, size, size), light)
            p.setOpacity(1.0)
    if pointer_in:
        pen = load_pixmap("pen.png" if enabled else "pen-off.png")
        if not pen.isNull():
            p.drawPixmap(QRect(0, 0, size, size), pen)
    p.end()
    return canvas


def load_app_icon(enabled: bool = True) -> QIcon:
    ico = ASSETS / ("icon.ico" if enabled else "icon-off.ico")
    if ico.is_file():
        return QIcon(str(ico))
    fallback = HERE / "sona.ico"
    if fallback.is_file():
        return QIcon(str(fallback))
    return QIcon(compose_ball_pixmap(64, True, enabled))


LIGHT_MENU_STYLE = """
QMenu {
    background: #ffffff;
    border: 1px solid #e2e5eb;
    border-radius: 14px;
    padding: 6px;
    color: #22252d;
    font: 13px "Microsoft YaHei UI";
}
QMenu::item {
    padding: 8px 20px 8px 14px;
    border-radius: 9px;
}
QMenu::item:selected {
    background: #f1f2f4;
    color: #14171f;
}
QMenu::item:disabled {
    color: #9da2ae;
}
QMenu::separator {
    height: 1px;
    background: #eceef2;
    margin: 5px 10px;
}
"""


# ---------------------------------------------------------------------------
# Crisp vector icon widgets (replacing rough Unicode glyphs)
# ---------------------------------------------------------------------------

class _VectorGlyph(QWidget):
    """Crisp antialiased vector icon rendered via QPainter (no jagged Unicode)."""

    def __init__(self, kind: str, size: int = 18, color: str = C_INK, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.color = QColor(color)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing)
        w, h = float(self.width()), float(self.height())
        pen = QPen(self.color, 1.55, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)

        if self.kind == "send_plane":
            path = QPainterPath()
            path.moveTo(w * 0.16, h * 0.48)
            path.lineTo(w * 0.86, h * 0.16)
            path.lineTo(w * 0.62, h * 0.86)
            path.lineTo(w * 0.46, h * 0.56)
            path.closeSubpath()
            p.drawPath(path)
            p.drawLine(QPointF(w * 0.46, h * 0.56), QPointF(w * 0.86, h * 0.16))
        elif self.kind == "waveform":
            heights = (0.30, 0.62, 0.88, 0.52, 0.34)
            xs = (0.16, 0.33, 0.50, 0.67, 0.84)
            for x_r, h_r in zip(xs, heights):
                x = w * x_r
                bh = h * h_r
                y0 = (h - bh) / 2.0
                p.drawLine(QPointF(x, y0), QPointF(x, y0 + bh))
        elif self.kind == "chevron":
            path = QPainterPath()
            path.moveTo(w * 0.36, h * 0.24)
            path.lineTo(w * 0.64, h * 0.50)
            path.lineTo(w * 0.36, h * 0.76)
            p.drawPath(path)
        elif self.kind == "close":
            m = w * 0.28
            p.drawLine(QPointF(m, m), QPointF(w - m, h - m))
            p.drawLine(QPointF(w - m, m), QPointF(m, h - m))


class _HeroBallWidget(QWidget):
    """Settings header 3D Sona ball with pastel conic halo & specular sheen."""

    def __init__(self, size: int = 86, parent=None):
        super().__init__(parent)
        self._size = size
        self.ready = True
        self.setFixedSize(size + 32, size + 24)
        self._ball = load_pixmap("ball.png")
        self._ball_off = load_pixmap("ball-off.png")
        self._light = load_pixmap("light.png")
        self._pen = load_pixmap("pen.png")
        self._pen_off = load_pixmap("pen-off.png")

    def set_ready(self, ready: bool):
        self.ready = bool(ready)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        cx, cy = self.width() / 2.0, self.height() / 2.0

        # Pastel halo inspired by settings.html #ball .halo
        if self.ready:
            halo_r = self._size * 0.56
            cg = QConicalGradient(QPointF(cx, cy), 40)
            cg.setColorAt(0.00, QColor(205, 214, 246, 130))
            cg.setColorAt(0.32, QColor(234, 220, 243, 125))
            cg.setColorAt(0.62, QColor(251, 230, 216, 115))
            cg.setColorAt(0.85, QColor(223, 234, 246, 130))
            cg.setColorAt(1.00, QColor(205, 214, 246, 130))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(cg))
            p.drawEllipse(QPointF(cx - 2, cy + 1), halo_r, halo_r)
            # Soft radial feather mask
            rg = QRadialGradient(QPointF(cx, cy), halo_r + 6)
            rg.setColorAt(0.55, QColor(252, 252, 253, 0))
            rg.setColorAt(1.00, QColor(252, 252, 253, 255))
            p.setBrush(rg)
            p.drawEllipse(QPointF(cx, cy), halo_r + 6, halo_r + 6)

        target = QRect(
            int(cx - self._size / 2),
            int(cy - self._size / 2),
            self._size,
            self._size,
        )
        ball = self._ball if self.ready else self._ball_off
        if not ball.isNull():
            p.drawPixmap(target, ball)
        if self.ready and not self._light.isNull():
            p.setOpacity(0.55)
            p.drawPixmap(target, self._light)
            p.setOpacity(1.0)
        pen = self._pen if self.ready else self._pen_off
        if not pen.isNull():
            p.drawPixmap(target, pen)


# ---------------------------------------------------------------------------
# Adaptive Translucent Smart Note Overlay (Empty-Space + Auto Contrast)
# ---------------------------------------------------------------------------

_LIST_MARKER_RE = re.compile(
    r"(^|\n)\s*(\d+[\.\、\)\:]|[•\-\*\u2460-\u2473]|第[一二三四五六七八九十\d]+步|步骤|注意[:：])"
)


def classify_persistence(text: str) -> tuple[bool, int]:
    """Decide whether a note stays until dismissed or auto-fades after reading time.

    Returns `(is_persistent, duration_ms)`.
    - Multi-line instructions, numbered/bulleted explanations, or long answers
      stay visible indefinitely until the user hovers the top-right corner and
      clicks the circular close button.
    - Short single-line replies auto-fade smoothly after an adaptive reading window.
    """
    clean = (text or "").strip()
    if not clean:
        return False, 3000
    lines = [ln for ln in clean.splitlines() if ln.strip()]
    if len(lines) >= 2 or len(clean) > 56 or _LIST_MARKER_RE.search(clean):
        return True, 0
    # Smooth reading window: ~3.6s to 6.8s depending on length
    ms = int(max(3600, min(6800, 3000 + len(clean) * 70)))
    return False, ms


def _build_prefix_sum(values: list[float], w: int, h: int) -> list[float]:
    """Build a (h+1) x (w+1) 2D summed-area table for O(1) region queries."""
    stride = w + 1
    ps = [0.0] * ((h + 1) * stride)
    for y in range(h):
        row_src = y * w
        row_cur = (y + 1) * stride
        row_prev = y * stride
        acc = 0.0
        for x in range(w):
            acc += values[row_src + x]
            ps[row_cur + x + 1] = ps[row_prev + x + 1] + acc
    return ps


def _rect_sum(ps: list[float], stride: int, x0: int, y0: int, x1: int, y1: int) -> float:
    return (
        ps[y1 * stride + x1]
        - ps[y0 * stride + x1]
        - ps[y1 * stride + x0]
        + ps[y0 * stride + x0]
    )


def analyze_placement_and_theme(
    pil_image: Image.Image,
    screen_rect: QRect,
    box_w: int,
    box_h: int,
    avoid_rects: list[QRect] | None = None,
) -> tuple[QPoint, str, float]:
    """Find the cleanest text-free spot on screen and choose contrasting theme.

    Combines Pillow C-accelerated high-pass detail (`FIND_EDGES` + local
    unsharp contrast) and background luminance variance over 2D prefix sums, so
    text paragraphs, icons, and dark/light split seams receive high penalties
    while calm blank regions score near zero.

    Returns `(top_left_logical_pos, theme, avg_luma)` where:
    - `theme == "light"` (translucent white card, dark ink) when background is dark (`luma < 128`)
    - `theme == "dark"` (translucent black card, crisp white text) when background is light (`luma >= 128`)
    """
    sw = max(1, screen_rect.width())
    sh = max(1, screen_rect.height())
    gw = 240
    gh = max(80, int(round(gw * sh / sw)))
    gray = pil_image.convert("L").resize((gw, gh), Image.Resampling.BILINEAR)
    edges = gray.filter(ImageFilter.FIND_EDGES)
    blur = gray.filter(ImageFilter.BoxBlur(1))
    detail = ImageChops.difference(gray, blur)

    gray_px = gray.tobytes()
    edge_px = edges.tobytes()
    det_px = detail.tobytes()

    # High-frequency energy + busy-pixel indicator + luminance & squared luminance
    n_px = gw * gh
    energy = [edge_px[i] + det_px[i] * 2.2 for i in range(n_px)]
    busy = [1.0 if (edge_px[i] > 14 or det_px[i] > 6) else 0.0 for i in range(n_px)]
    luma_f = [float(v) for v in gray_px]
    luma_sq = [float(v * v) for v in gray_px]

    ps_e = _build_prefix_sum(energy, gw, gh)
    ps_b = _build_prefix_sum(busy, gw, gh)
    ps_l = _build_prefix_sum(luma_f, gw, gh)
    ps_l2 = _build_prefix_sum(luma_sq, gw, gh)
    stride = gw + 1

    margin = 20
    usable_w = max(1, sw - box_w - margin * 2)
    usable_h = max(1, sh - box_h - margin * 2)
    cols = 11
    rows = 8
    avoids = avoid_rects or []
    # Safety breathing halo around the card so it stays clearly away from nearby text lines
    halo_x = max(1, int(round(12 * gw / sw)))
    halo_y = max(1, int(round(12 * gh / sh)))

    best_score = float("inf")
    best_pos = QPoint(screen_rect.right() - box_w - margin, screen_rect.top() + 88)
    best_luma = 40.0

    for r in range(rows):
        ry = screen_rect.top() + margin + int(usable_h * r / max(1, rows - 1))
        for c in range(cols):
            rx = screen_rect.left() + margin + int(usable_w * c / max(1, cols - 1))
            cand = QRect(rx, ry, box_w, box_h)

            # Heavy penalty for colliding with avoid rects (top 3D ball, settings card)
            overlap_penalty = 0.0
            for av in avoids:
                if not isinstance(av, QRect):
                    continue
                inter = cand.intersected(av)
                if not inter.isEmpty():
                    overlap_penalty += 800.0 * (inter.width() * inter.height()) / max(1, box_w * box_h)

            x0 = max(0, min(gw - 1, int((rx - screen_rect.left()) * gw / sw)))
            y0 = max(0, min(gh - 1, int((ry - screen_rect.top()) * gh / sh)))
            x1 = max(x0 + 1, min(gw, int((rx + box_w - screen_rect.left()) * gw / sw)))
            y1 = max(y0 + 1, min(gh, int((ry + box_h - screen_rect.top()) * gh / sh)))
            total = (x1 - x0) * (y1 - y0)
            if total <= 0:
                continue

            # Evaluate inner card rect + padded breathing halo for zero-text clearance
            hx0 = max(0, x0 - halo_x)
            hy0 = max(0, y0 - halo_y)
            hx1 = min(gw, x1 + halo_x)
            hy1 = min(gh, y1 + halo_y)
            halo_total = max(1, (hx1 - hx0) * (hy1 - hy0))

            mean_energy = _rect_sum(ps_e, stride, x0, y0, x1, y1) / total
            busy_cnt = _rect_sum(ps_b, stride, x0, y0, x1, y1)
            busy_ratio = busy_cnt / total
            halo_busy = _rect_sum(ps_b, stride, hx0, hy0, hx1, hy1) / halo_total
            avg_luma = _rect_sum(ps_l, stride, x0, y0, x1, y1) / total
            mean_l2 = _rect_sum(ps_l2, stride, x0, y0, x1, y1) / total
            luma_std = math.sqrt(max(0.0, mean_l2 - avg_luma * avg_luma))

            # Any text pixel inside the card receives a steep barrier so truly empty areas always win
            text_hit_barrier = 35.0 if busy_cnt >= 2.0 else 0.0

            # Gentle tie-breaker ONLY among equally clean blank spots (prefers calm upper/side margins)
            nx = (c / max(1, cols - 1)) - 0.5
            ny = (r / max(1, rows - 1)) - 0.5
            center_dist = math.hypot(nx, ny)
            aesthetic_bias = (0.50 - min(0.50, center_dist * 0.6)) * 0.45

            score = (
                text_hit_barrier
                + mean_energy * 2.0
                + busy_ratio * 600.0
                + halo_busy * 180.0
                + luma_std * 0.85
                + overlap_penalty
                + aesthetic_bias
            )
            if score < best_score:
                best_score = score
                best_pos = QPoint(rx, ry)
                best_luma = avg_luma

    theme = "light" if best_luma < 128.0 else "dark"
    return best_pos, theme, best_luma


def sample_region_theme(pil_image: Image.Image, screen_rect: QRect, box_rect: QRect) -> str:
    """Determine contrasting theme directly under a specific screen rect."""
    sw = max(1, screen_rect.width())
    sh = max(1, screen_rect.height())
    iw, ih = pil_image.size
    x0 = max(0, min(iw - 1, int((box_rect.left() - screen_rect.left()) * iw / sw)))
    y0 = max(0, min(ih - 1, int((box_rect.top() - screen_rect.top()) * ih / sh)))
    x1 = max(x0 + 1, min(iw, int((box_rect.right() - screen_rect.left()) * iw / sw)))
    y1 = max(y0 + 1, min(ih, int((box_rect.bottom() - screen_rect.top()) * ih / sh)))
    crop = pil_image.crop((x0, y0, x1, y1)).convert("L").resize((24, 16), Image.Resampling.BILINEAR)
    px = crop.tobytes()
    avg = sum(px) / max(1, len(px))
    return "light" if avg < 128.0 else "dark"


def _grab_screen_pil(screen=None, crop_rect: QRect | None = None) -> Image.Image | None:
    """Grab desktop screenshot accurately mapped to `crop_rect` across any Windows DPI."""
    scr = screen or QGuiApplication.primaryScreen()
    if scr is None:
        return None
    pix = scr.grabWindow(0)
    if pix.isNull():
        return None
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not pix.save(buf, "BMP"):
        return None
    try:
        with Image.open(io.BytesIO(bytes(buf.data()))) as im:
            rgb = im.convert("RGB")
            if crop_rect is not None:
                full = scr.geometry()
                if full.width() > 0 and full.height() > 0 and crop_rect != full:
                    iw, ih = rgb.size
                    x0 = max(0, min(iw - 1, int(round((crop_rect.left() - full.left()) * iw / full.width()))))
                    y0 = max(0, min(ih - 1, int(round((crop_rect.top() - full.top()) * ih / full.height()))))
                    x1 = max(x0 + 1, min(iw, int(round((crop_rect.right() + 1 - full.left()) * iw / full.width()))))
                    y1 = max(y0 + 1, min(ih, int(round((crop_rect.bottom() + 1 - full.top()) * ih / full.height()))))
                    rgb = rgb.crop((x0, y0, x1, y1))
            return rgb
    except Exception:
        return None


class SmartNoteOverlay(QWidget):
    """Topmost translucent adaptive-contrast note overlay.

    - Finds a text-free empty spot on the current screen before appearing.
    - Adapts polarity to the underlying background:
      dark background -> translucent white glass with dark ink;
      light background -> translucent obsidian glass with crisp white text.
    - Short replies auto-fade smoothly; multi-step/long explanations stay on
      screen indefinitely until the user hovers the top-right corner to reveal
      and click the circular close button (`×`).
    - Pure text with zero permanent chrome; never steals keyboard focus.
    """

    stop_requested = Signal()
    chat_submitted = Signal(str)
    voice_requested = Signal()

    PAD = 16       # outer margin for soft ambient shadow & hover close button
    CLOSE_D = 24   # circular hover-only close button diameter

    def __init__(self, desk=None):
        super().__init__(
            None,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus,
        )
        self.desk = desk
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)

        self.theme = "light"  # "light" (white glass, black text) | "dark" (black glass, white text)
        self.text = ""
        self.is_persistent = False
        self.chat_mode = False
        self.dismissed = False
        self.last_source = ""
        self.last_phase = ""
        self._pinned_pos: QPoint | None = None
        self._drag: QPoint | None = None

        self._opacity = 0.0
        self._tgt_opacity = 0.0
        self._close_alpha = 0.0
        self._hovered = False
        self._in_close_zone = False
        self._hover_close = False

        # Pure plain-text body (transparent, clean typography, wheel-scrollable if very long)
        self.body = QPlainTextEdit(self)
        self.body.setReadOnly(True)
        self.body.setFocusPolicy(Qt.NoFocus)
        self.body.setFrameShape(QFrame.NoFrame)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.body.document().setDocumentMargin(0)
        self.body.setMouseTracking(True)
        self.body.viewport().setMouseTracking(True)
        self.body.viewport().installEventFilter(self)

        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(16)
        self._fade_timer.timeout.connect(self._tick_anim)

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self._on_auto_dismiss)

        self._apply_text_style()

    def _apply_text_style(self):
        if self.theme == "light":
            fg = "#0f1218"
            sb = "rgba(15, 18, 24, 0.25)"
            sel = "rgba(62, 108, 224, 0.20)"
        else:
            fg = "#ffffff"
            sb = "rgba(255, 255, 255, 0.30)"
            sel = "rgba(118, 146, 255, 0.34)"
        self.body.setStyleSheet(
            f"""
            QPlainTextEdit {{
                background: transparent;
                color: {fg};
                border: none;
                font: 500 15px "Microsoft YaHei UI";
                selection-background-color: {sel};
            }}
            QScrollBar:vertical {{
                width: 4px;
                background: transparent;
            }}
            QScrollBar::handle:vertical {{
                background: {sb};
                border-radius: 2px;
                min-height: 16px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0;
            }}
            """
        )

    def _card_rect(self) -> QRectF:
        return QRectF(
            self.PAD,
            self.PAD,
            max(40, self.width() - self.PAD * 2),
            max(32, self.height() - self.PAD * 2),
        )

    def _close_rect(self) -> QRectF:
        cr = self._card_rect()
        # Neatly tucked at top-right corner of the translucent card
        return QRectF(
            cr.right() - self.CLOSE_D * 0.62,
            cr.top() - self.CLOSE_D * 0.38,
            self.CLOSE_D,
            self.CLOSE_D,
        )

    def _close_zone_rect(self) -> QRectF:
        """Top-right corner trigger area that smoothly reveals the circular `×`."""
        cr = self._card_rect()
        zw = min(cr.width(), max(92.0, cr.width() * 0.42))
        zh = min(cr.height(), max(68.0, cr.height() * 0.42))
        return QRectF(
            cr.right() - zw,
            cr.top() - self.CLOSE_D * 0.55,
            zw + self.CLOSE_D * 0.60,
            zh + self.CLOSE_D * 0.55,
        )

    def _compute_size_for_text(self, text: str) -> tuple[int, int]:
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(15)
        font.setWeight(QFont.Medium)
        fm = QFontMetrics(font)
        max_text_w = 348
        lines = (text or "").splitlines() or [""]
        widest = max(fm.horizontalAdvance(ln) for ln in lines)
        text_w = max(124, min(max_text_w, widest + 10))
        rect = fm.boundingRect(0, 0, text_w, 2000, Qt.TextWordWrap, text)
        # Compact, balanced height without trailing dead space
        text_h = max(fm.lineSpacing() + 4, min(320, rect.height() + 8))
        card_w = text_w + 36
        card_h = text_h + 26
        return card_w + self.PAD * 2, card_h + self.PAD * 2

    def _layout_body(self):
        cr = self._card_rect()
        self.body.setGeometry(
            int(cr.left() + 18),
            int(cr.top() + 13),
            max(40, int(cr.width() - 36)),
            max(20, int(cr.height() - 26)),
        )

    def _avoid_rects(self) -> list[QRect]:
        avoids: list[QRect] = []
        if self.desk is not None:
            for attr in ("island", "settings_win"):
                w = getattr(self.desk, attr, None)
                if isinstance(w, QWidget) and w.isVisible():
                    avoids.append(w.frameGeometry().adjusted(-14, -14, 14, 14))
        return avoids

    def show_smart_note(
        self,
        text: str,
        *,
        persistent: bool | None = None,
        reposition: bool = True,
        screen_image: Image.Image | None = None,
    ):
        clean = (text or "").strip()
        if not clean:
            self.fade_out()
            return

        self.text = clean
        self.dismissed = False
        auto_persist, duration_ms = classify_persistence(clean)
        self.is_persistent = auto_persist if persistent is None else bool(persistent)

        total_w, total_h = self._compute_size_for_text(clean)
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1440, 860)

        need_place = bool(reposition) or self._pinned_pos is None
        if need_place:
            # Temporarily hide before grabbing so we sample true underlying pixels
            if self.isVisible():
                self.hide()
            img = screen_image if screen_image is not None else _grab_screen_pil(screen, area)
            if img is not None:
                pos, theme, _ = analyze_placement_and_theme(
                    img, area, total_w, total_h, avoid_rects=self._avoid_rects()
                )
                self.theme = theme
                self._pinned_pos = pos
            else:
                self._pinned_pos = QPoint(area.right() - total_w - 28, area.top() + 86)

        px = self._pinned_pos.x() if self._pinned_pos else (area.right() - total_w - 28)
        py = self._pinned_pos.y() if self._pinned_pos else (area.top() + 86)
        px = max(area.left() + 4, min(px, area.right() - total_w - 4))
        py = max(area.top() + 4, min(py, area.bottom() - total_h - 4))

        self.setGeometry(px, py, total_w, total_h)
        self._layout_body()
        self._apply_text_style()

        prev = self.body.toPlainText()
        if clean.startswith(prev) and prev:
            cur = self.body.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText(clean[len(prev):])
        else:
            self.body.setPlainText(clean)
        bar = self.body.verticalScrollBar()
        bar.setValue(bar.maximum() if self.last_phase in ("stream", "progress", "listening") else 0)

        self._tgt_opacity = 1.0
        if not self.isVisible():
            self._opacity = 0.0
            self.setWindowOpacity(0.0)
            self.show()
        self.raise_()
        if not self._fade_timer.isActive():
            self._fade_timer.start()

        self._dismiss_timer.stop()
        if not self.is_persistent and duration_ms > 0:
            self._dismiss_timer.start(duration_ms)
        self.update()

    # ---- Compatibility bridge for Desk / Sona / Codex events ----

    def present(self, source: str, phase: str, text: str, force_show: bool = False):
        prev_phase = self.last_phase
        self.last_source = source
        self.last_phase = phase
        clean = (text or "").strip()
        if not clean:
            return
        if force_show or phase in ("start", "stream", "done", "confirm"):
            self.dismissed = False
        if self.dismissed:
            return
        if phase in ("listening", "start", "progress", "stream", "confirm"):
            reposition = (phase in ("listening", "start", "confirm") or not self.isVisible())
            self.show_smart_note(clean, persistent=True, reposition=reposition)
        else:
            # Finalizing a live stream stays steady in place; fresh answers scan the current page
            keep_spot = (prev_phase in ("start", "stream")) and self.isVisible()
            self.show_smart_note(clean, persistent=None, reposition=not keep_spot)

    def fade_out(self):
        self._dismiss_timer.stop()
        self.dismissed = True
        self._tgt_opacity = 0.0
        self._pinned_pos = None
        if not self._fade_timer.isActive():
            self._fade_timer.start()

    def hide_box(self):
        self.fade_out()

    def _on_auto_dismiss(self):
        if self._hovered:
            # Pause fade while user is reading/hovering; retry smoothly once cursor leaves
            self._dismiss_timer.start(1600)
            return
        self.fade_out()

    def _tick_anim(self):
        changed = False
        # Window opacity fade
        od = self._tgt_opacity - self._opacity
        if abs(od) > 0.02:
            step = 0.14 if od > 0 else 0.09
            self._opacity = max(0.0, min(1.0, self._opacity + od * step * 2.2))
            self.setWindowOpacity(self._opacity)
            changed = True
        elif self._opacity != self._tgt_opacity:
            self._opacity = self._tgt_opacity
            self.setWindowOpacity(self._opacity)
            if self._opacity <= 0.01:
                self.hide()
                self._hover_close = False
                self._in_close_zone = False
                self._hovered = False
                self._close_alpha = 0.0

        # Hover-only top-right circular close button fade
        tgt_c = 1.0 if (self._in_close_zone or self._hover_close) else 0.0
        cd = tgt_c - self._close_alpha
        if abs(cd) > 0.02:
            self._close_alpha = max(0.0, min(1.0, self._close_alpha + cd * 0.28))
            changed = True
            self.update()
        elif self._close_alpha != tgt_c:
            self._close_alpha = tgt_c
            self.update()

        if not changed and abs(self._opacity - self._tgt_opacity) <= 0.01 and abs(self._close_alpha - tgt_c) <= 0.01:
            self._fade_timer.stop()

    def _update_hover(self, local_pos: QPointF):
        in_close = self._close_rect().contains(local_pos)
        in_zone = in_close or self._close_zone_rect().contains(local_pos)
        in_card = in_zone or self._card_rect().adjusted(-6, -10, 10, 6).contains(local_pos)
        if in_close != self._hover_close or in_zone != self._in_close_zone or in_card != self._hovered:
            self._hover_close = in_close
            self._in_close_zone = in_zone
            self._hovered = in_card
            self.setCursor(Qt.PointingHandCursor if in_close else Qt.ArrowCursor)
            if not self._fade_timer.isActive():
                self._fade_timer.start()
            self.update()

    def eventFilter(self, obj, event):
        if obj is self.body.viewport():
            et = event.type()
            if et == QEvent.MouseMove:
                mapped = self.body.viewport().mapTo(self, event.position().toPoint())
                self._update_hover(QPointF(mapped))
            elif et == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                mapped = self.body.viewport().mapTo(self, event.position().toPoint())
                if self._close_rect().contains(QPointF(mapped)):
                    self.fade_out()
                    return True
                self._drag = event.globalPosition().toPoint() - self.pos()
            elif et == QEvent.MouseButtonRelease:
                if self._drag is not None:
                    self._finish_drag()
        return super().eventFilter(obj, event)

    def _finish_drag(self):
        self._drag = None
        self._pinned_pos = self.pos()
        # Re-sample background under new location and adapt contrast automatically!
        if self.isVisible():
            self.hide()
            scr = QGuiApplication.primaryScreen()
            area = scr.availableGeometry() if scr else QRect(0, 0, 1440, 860)
            img = _grab_screen_pil(scr, area)
            if img is not None:
                new_theme = sample_region_theme(img, area, self.frameGeometry())
                if new_theme != self.theme:
                    self.theme = new_theme
                    self._apply_text_style()
            self.show()
            self.raise_()
            self.update()

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)
            return
        self._update_hover(event.position())

    def enterEvent(self, event):
        self._hovered = True
        self._update_hover(event.position())
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._in_close_zone = False
        self._hover_close = False
        self.unsetCursor()
        if not self._fade_timer.isActive():
            self._fade_timer.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self._close_rect().contains(event.position()):
                self.fade_out()
                return
            self._drag = event.globalPosition().toPoint() - self.pos()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._drag is not None:
            self._finish_drag()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        cr = self._card_rect()
        r = 16.0

        # 1. Soft ambient drop shadow
        for spread, yoff, alpha in ((11, 5, 14), (6, 3, 20), (2, 1, 24)):
            sh = cr.adjusted(-spread * 0.35, yoff - 1, spread * 0.35, yoff + spread * 0.45)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(sh, r + 1.5, r + 1.5)

        # 2. Translucent adaptive glass body (airy ~68-70% alpha, razor-sharp text on top)
        if self.theme == "light":
            bg = QColor(250, 252, 255, 178)       # ~70% frosted white glass on dark screens
            border = QColor(255, 255, 255, 165)
            top_sheen = QColor(255, 255, 255, 105)
        else:
            bg = QColor(14, 17, 24, 172)          # ~67% smoked obsidian glass on light screens
            border = QColor(255, 255, 255, 52)
            top_sheen = QColor(255, 255, 255, 32)

        p.setBrush(bg)
        p.setPen(QPen(border, 1.0))
        p.drawRoundedRect(cr, r, r)

        # Delicate top inner glass highlight
        sheen_r = QRectF(cr.left() + 12, cr.top() + 1.0, cr.width() - 24, 1.2)
        p.setPen(Qt.NoPen)
        p.setBrush(top_sheen)
        p.drawRect(sheen_r)

        # 3. Hover-only circular close button (`×`) at top-right corner
        if self._close_alpha > 0.02:
            p.setOpacity(self._close_alpha)
            cl = self._close_rect()
            if self.theme == "light":
                c_bg = QColor(34, 37, 45, 235 if self._hover_close else 195)
                c_fg = QColor(255, 255, 255)
                c_ring = QColor(255, 255, 255, 180)
            else:
                c_bg = QColor(246, 248, 252, 240 if self._hover_close else 205)
                c_fg = QColor(22, 25, 34)
                c_ring = QColor(14, 16, 22, 160)

            p.setBrush(c_bg)
            p.setPen(QPen(c_ring, 1.0))
            p.drawEllipse(cl)

            cx, cy = cl.center().x(), cl.center().y()
            d = 4.2
            p.setPen(QPen(c_fg, 1.65, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
            p.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))
            p.setOpacity(1.0)


# Backward-compatible alias
SonaBlackHud = SmartNoteOverlay


# ---------------------------------------------------------------------------
# Sona-faithful Top Floating 3D Ball (with Spring Physics)
# ---------------------------------------------------------------------------

class _InlineEdit(QLineEdit):
    escape_pressed = Signal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.escape_pressed.emit()
            return
        super().keyPressEvent(event)


class SonaBall(QWidget):
    """Minimal top-edge 3D sphere + spring-expanding white pill modeled on Sona."""

    PAD = 20          # room for soft drop shadow & breathing glow
    BALL_SIZE = 54    # Sona FRAME = 54
    BAR_H = 44        # Sona HIGH = 44
    TOP_Y = 12        # Sona TOP = 12

    def __init__(self, desk):
        super().__init__(
            None,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint,
        )
        self.desk = desk
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setToolTip("左键打字 · 双击离线语音 · 右键菜单/AI会话/设置 · 可横向拖动")

        self.ball_on = load_pixmap("ball.png")
        self.ball_off = load_pixmap("ball-off.png")
        self.light_pm = load_pixmap("light.png")
        self.pen_on = load_pixmap("pen.png")
        self.pen_off = load_pixmap("pen-off.png")

        self.state = "idle"
        self.label_text = ""
        self.confirm_question = ""
        self.notice_text = ""
        self.force_show = False
        self.x_offset = 0
        self._drag_origin: QPoint | None = None
        self._drag_moved = False
        self._hover_part = ""
        self._pulse_t = 0.0

        self._cur_w = float(self.BALL_SIZE)
        self._tgt_w = float(self.BALL_SIZE)
        self._w_spring = Spring(float(self.BALL_SIZE), stiffness=300.0, damping=26.0) if Spring else None
        self._custom_submit = None

        self.edit = _InlineEdit(self)
        self.edit.setPlaceholderText("想做什么？回车执行…")
        self.edit.setStyleSheet(
            """
            QLineEdit {
                background: transparent;
                border: none;
                color: #22252d;
                font: 14px "Microsoft YaHei UI";
                selection-background-color: #dbe6ff;
            }
            """
        )
        self.edit.hide()
        self.edit.returnPressed.connect(self._submit_typed)
        self.edit.escape_pressed.connect(self.close_typing)
        self.edit.textChanged.connect(self._on_text_changed)

        self._anim = QTimer(self)
        self._anim.setInterval(16)
        self._anim.timeout.connect(self._tick)
        self._anim.start()

        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self._clear_notice)

        self._sync_geometry(instant=True)

    # ---- Compatibility surface with Desk / existing tests ----

    def show_reply(self, text: str, query: str = ""):
        if hasattr(self.desk, "hud") and self.desk.hud is not None:
            src = "AI 会话" if getattr(self.desk.hud, "chat_mode", False) else "Sona"
            self.desk.hud.present(src, "done", text, force_show=True)

    def clear_reply(self):
        pass

    def caption_active(self) -> bool:
        return bool(hasattr(self.desk, "hud") and self.desk.hud and self.desk.hud.isVisible())

    def peek(self, seconds: float = 2.0):
        if not self.isVisible():
            self.show()
        self.raise_()

    def sync(self):
        self._refresh_state()

    def show_notice(self, text: str, ms: int = 3600):
        self.notice_text = (text or "").strip()
        if self.notice_text:
            self._notice_timer.start(ms)
        else:
            self._notice_timer.stop()
        self._refresh_state()

    def _clear_notice(self):
        self.notice_text = ""
        self._refresh_state()

    def ask_confirm(self, question: str):
        self.confirm_question = (question or "确认执行此操作？").strip()
        self._refresh_state()

    def clear_confirm(self):
        self.confirm_question = ""
        self._refresh_state()

    # ---- State computation ----

    def _compute_state(self) -> tuple[str, str]:
        d = self.desk
        if self.confirm_question and getattr(d, "busy", False):
            return "confirm", self.confirm_question
        if getattr(d, "busy", False):
            status = getattr(d, "task_label", "") or "执行中"
            return "working", status
        if getattr(d, "mic", None) is not None:
            live = (getattr(d, "live_text", "") or "").removeprefix("我：").strip()
            return "listening", live if live else "聆听中"
        if self.edit.isVisible():
            return "typing", ""
        if self.notice_text:
            return "notice", self.notice_text
        return "idle", ""

    def _desired_width(self, state: str, text: str) -> int:
        if state == "idle":
            return self.BALL_SIZE
        fm = QFontMetrics(QFont("Microsoft YaHei UI", 11))
        if state == "typing":
            tw = fm.horizontalAdvance(self.edit.text())
            return 392 if tw > 135 else 248
        if state == "confirm":
            tw = min(220, max(78, fm.horizontalAdvance(text)))
            return int(self.BALL_SIZE + 14 + tw + 14 + 58 + 8 + 58 + 12)
        if state in ("listening", "working"):
            tw = min(240, max(62, fm.horizontalAdvance(text)))
            return int(self.BALL_SIZE + 14 + tw + 14 + 34 + 10)
        tw = min(250, max(70, fm.horizontalAdvance(text)))
        return int(self.BALL_SIZE + 14 + tw + 18)

    def _refresh_state(self):
        new_state, new_text = self._compute_state()
        if new_state != "typing" and self.edit.isVisible():
            self.edit.hide()
        self.state = new_state
        self.label_text = new_text
        self._tgt_w = float(self._desired_width(new_state, new_text))
        if self._w_spring is not None and abs(self._w_spring.to_value - self._tgt_w) > 0.1:
            self._w_spring.retarget(self._tgt_w)
        self._layout_edit()
        self.update()

    def _sync_geometry(self, instant: bool = False):
        if instant:
            self._cur_w = self._tgt_w
            if self._w_spring is not None:
                self._w_spring.snap(self._tgt_w)
        total_w = int(round(max(self.BALL_SIZE, self._cur_w))) + self.PAD * 2
        total_h = self.BALL_SIZE + self.PAD * 2
        screen = QGuiApplication.primaryScreen().availableGeometry()
        cx = screen.center().x() + self.x_offset
        x = int(cx - total_w / 2)
        x = max(screen.left() - self.PAD + 4, min(x, screen.right() - total_w + self.PAD - 4))
        y = screen.top() + self.TOP_Y - self.PAD
        if self.width() != total_w or self.height() != total_h or self.x() != x or self.y() != y:
            self.setGeometry(x, y, total_w, total_h)
            self._layout_edit()

    def _layout_edit(self):
        if not self.edit.isVisible():
            return
        pill = self._pill_rect()
        left = int(self.PAD + self.BALL_SIZE + 6)
        right = int(pill.right() - 42)
        width = max(80, right - left)
        top = int(pill.top() + (pill.height() - 28) / 2)
        self.edit.setGeometry(left, top, width, 28)

    def _tick(self):
        self._refresh_state()
        changed = False
        if self._w_spring is not None:
            prev = self._cur_w
            if self._w_spring.advance():
                self._cur_w = self._w_spring.value
            else:
                self._cur_w = self._w_spring.value
            if abs(self._cur_w - prev) > 0.15:
                changed = True
        else:
            diff = self._tgt_w - self._cur_w
            if abs(diff) > 0.6:
                self._cur_w += diff * 0.24
                changed = True
            elif self._cur_w != self._tgt_w:
                self._cur_w = self._tgt_w
                changed = True
        if self.state == "listening":
            self._pulse_t += 0.08
            changed = True
        if changed:
            self._sync_geometry()
            self.update()

    # ---- Inline typing control ----

    def open_typing(self, placeholder: str | None = None, on_submit=None):
        if getattr(self.desk, "busy", False):
            return
        if getattr(self.desk, "mic", None) is not None:
            self.desk.off()
        self._custom_submit = on_submit
        self.edit.setPlaceholderText(placeholder or "想做什么？回车执行…")
        self.edit.clear()
        self.edit.show()
        self._refresh_state()
        self._sync_geometry()
        self.show()
        self.raise_()
        self.activateWindow()
        self.edit.setFocus(Qt.ActiveWindowFocusReason)

    def close_typing(self):
        self._custom_submit = None
        if self.edit.isVisible():
            self.edit.clear()
            self.edit.hide()
            self._refresh_state()

    def _on_text_changed(self, _text: str):
        self._refresh_state()

    def _submit_typed(self):
        text = self.edit.text().strip()
        cb = self._custom_submit
        self.close_typing()
        if text:
            if cb is not None:
                cb(text)
            else:
                self.desk.submit_text(text)

    def changeEvent(self, event):
        if event.type() == QEvent.ActivationChange and not self.isActiveWindow():
            if self.edit.isVisible() and not self.edit.text().strip():
                self.close_typing()
        super().changeEvent(event)

    # ---- Geometry & hit testing ----

    def _ball_rect(self) -> QRectF:
        return QRectF(self.PAD, self.PAD, self.BALL_SIZE, self.BALL_SIZE)

    def _pill_rect(self) -> QRectF:
        top = self.PAD + (self.BALL_SIZE - self.BAR_H) / 2
        left = self.PAD + 4
        w = max(self.BAR_H, self._cur_w - 4)
        return QRectF(left, top, w, self.BAR_H)

    def _stop_rect(self) -> QRectF:
        pill = self._pill_rect()
        d = 32.0
        return QRectF(pill.right() - d - 6, pill.center().y() - d / 2, d, d)

    def _confirm_rects(self) -> tuple[QRectF, QRectF]:
        pill = self._pill_rect()
        h = 32.0
        w = 56.0
        y = pill.center().y() - h / 2
        ok_r = QRectF(pill.right() - w - 6, y, w, h)
        cancel_r = QRectF(ok_r.left() - w - 6, y, w, h)
        return cancel_r, ok_r

    def _hit_test(self, pos: QPointF) -> str:
        if self.state == "confirm":
            cancel_r, ok_r = self._confirm_rects()
            if ok_r.contains(pos):
                return "confirm_ok"
            if cancel_r.contains(pos):
                return "confirm_cancel"
        if self.state in ("listening", "working", "typing"):
            if self._stop_rect().contains(pos):
                return "mic" if self.state == "typing" else "stop"
        if self._ball_rect().contains(pos):
            return "ball"
        if self._pill_rect().contains(pos):
            return "pill"
        return ""

    # ---- Painting ----

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(
            QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform
        )

        pill = self._pill_rect()
        ball = self._ball_rect()
        expanded = self._cur_w > self.BALL_SIZE + 8

        # 1. Soft multi-layer ambient shadow & pure white pill when expanded
        if expanded:
            for spread, yoff, alpha in ((12, 6, 10), (7, 4, 16), (3, 2, 22)):
                sh = pill.adjusted(-spread * 0.4, yoff - 2, spread * 0.4, yoff + spread * 0.5)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(24, 28, 38, alpha))
                p.drawRoundedRect(sh, self.BAR_H / 2 + 2, self.BAR_H / 2 + 2)

            p.setBrush(QColor(C_WHITE))
            p.setPen(QPen(QColor(224, 227, 234, 220), 1.0))
            p.drawRoundedRect(pill, self.BAR_H / 2, self.BAR_H / 2)
        else:
            # Subtle ambient lift shadow under standalone 3D ball
            p.setPen(Qt.NoPen)
            for rad, alpha in ((26, 14), (22, 22)):
                p.setBrush(QColor(20, 24, 34, alpha))
                p.drawEllipse(QPointF(ball.center().x(), ball.center().y() + 4), rad, rad)

        # 2. Listening soft halo
        if self.state == "listening":
            glow_r = self.BALL_SIZE * 0.74
            alpha = int(54 + 34 * (0.5 + 0.5 * math.sin(self._pulse_t)))
            grad = QRadialGradient(ball.center(), glow_r)
            c = QColor(C_SHINE)
            c.setAlpha(alpha)
            grad.setColorAt(0.0, c)
            c2 = QColor(C_SHINE)
            c2.setAlpha(0)
            grad.setColorAt(1.0, c2)
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawEllipse(ball.center(), glow_r, glow_r)

        # 3. 3D Ball + specular light + nested pointer (flies out while working!)
        enabled = bool(getattr(self.desk, "ready", True))
        pointer_in = self.state != "working"
        ball_pm = self.ball_on if enabled else self.ball_off
        if not ball_pm.isNull():
            p.drawPixmap(ball.toRect(), ball_pm)
        if enabled and not self.light_pm.isNull():
            p.setOpacity(0.50 if self._hover_part == "ball" else 0.32)
            p.drawPixmap(ball.toRect(), self.light_pm)
            p.setOpacity(1.0)
        if pointer_in:
            pen_pm = self.pen_on if enabled else self.pen_off
            if not pen_pm.isNull():
                p.drawPixmap(ball.toRect(), pen_pm)

        if not expanded:
            return

        # 4. Pill label text
        if self.state in ("listening", "working", "confirm", "notice") and self.label_text:
            text_left = ball.right() + 8
            if self.state == "confirm":
                cancel_r, _ = self._confirm_rects()
                text_right = cancel_r.left() - 8
            elif self.state in ("listening", "working"):
                text_right = self._stop_rect().left() - 8
            else:
                text_right = pill.right() - 14
            if text_right > text_left + 16:
                font = QFont("Microsoft YaHei UI", 11)
                p.setFont(font)
                p.setPen(QColor(C_INK))
                elided = QFontMetrics(font).elidedText(
                    self.label_text, Qt.ElideRight, int(text_right - text_left)
                )
                p.drawText(
                    QRectF(text_left, pill.top(), text_right - text_left, pill.height()),
                    Qt.AlignVCenter | Qt.AlignLeft,
                    elided,
                )

        # 5. Right-side controls
        if self.state in ("listening", "working"):
            sr = self._stop_rect()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C_OVER if self._hover_part == "stop" else C_SOFT))
            p.drawEllipse(sr)
            sq = QRectF(sr.center().x() - 5.2, sr.center().y() - 5.2, 10.4, 10.4)
            p.setBrush(QColor(C_BTN))
            p.drawRoundedRect(sq, 2.6, 2.6)
        elif self.state == "typing":
            mr = self._stop_rect()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C_OVER if self._hover_part == "mic" else C_SOFT))
            p.drawEllipse(mr)
            cx, cy = mr.center().x(), mr.center().y()
            p.setPen(QPen(QColor(C_BTN), 1.75, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(cx - 3.2, cy - 6.5, 6.4, 9.0), 3.2, 3.2)
            path = QPainterPath()
            path.arcMoveTo(QRectF(cx - 6.0, cy - 5.0, 12.0, 10.5), 200)
            path.arcTo(QRectF(cx - 6.0, cy - 5.0, 12.0, 10.5), 200, 140)
            p.drawPath(path)
            p.drawLine(QPointF(cx, cy + 5.5), QPointF(cx, cy + 8.0))
        elif self.state == "confirm":
            cancel_r, ok_r = self._confirm_rects()
            font = QFont("Microsoft YaHei UI", 10)
            p.setFont(font)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C_OVER if self._hover_part == "confirm_cancel" else C_SOFT))
            p.drawRoundedRect(cancel_r, 16, 16)
            p.setPen(QColor(C_INK))
            p.drawText(cancel_r, Qt.AlignCenter, "取消")

            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C_BTN_HOVER if self._hover_part == "confirm_ok" else C_BTN))
            p.drawRoundedRect(ok_r, 16, 16)
            p.setPen(QColor(C_WHITE))
            p.drawText(ok_r, Qt.AlignCenter, "确认")

    # ---- Mouse interaction ----

    def mouseMoveEvent(self, event):
        if self._drag_origin is not None:
            delta = event.globalPosition().toPoint() - self._drag_origin
            if abs(delta.x()) > 4:
                self._drag_moved = True
                self.x_offset += delta.x()
                self._drag_origin = event.globalPosition().toPoint()
                self._sync_geometry(instant=True)
            return
        part = self._hit_test(event.position())
        if part != self._hover_part:
            self._hover_part = part
            self.setCursor(Qt.PointingHandCursor if part else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, _event):
        self._hover_part = ""
        self.unsetCursor()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.desk.show_context_menu(event.globalPosition().toPoint())
            return
        if event.button() != Qt.LeftButton:
            return
        part = self._hit_test(event.position())
        if part == "stop":
            self.desk.stop_all()
            return
        if part == "mic":
            self.close_typing()
            self.desk.voice()
            return
        if part == "confirm_ok":
            self.clear_confirm()
            self.desk.confirm_action(True)
            return
        if part == "confirm_cancel":
            self.clear_confirm()
            self.desk.confirm_action(False)
            return
        if part == "ball":
            self._drag_origin = event.globalPosition().toPoint()
            self._drag_moved = False

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        if self._drag_origin is not None:
            moved = self._drag_moved
            self._drag_origin = None
            self._drag_moved = False
            if moved:
                self.desk.save_ball_offset(self.x_offset)
                return
            if self.state == "idle" or self.state == "notice":
                self.open_typing()
            elif self.state == "typing":
                self.close_typing()
            elif self.state == "listening":
                if hasattr(self.desk, "commit_listening"):
                    self.desk.commit_listening()
                else:
                    self.desk.off()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self._hit_test(event.position()) == "ball":
            self.close_typing()
            self.desk.voice()


# ---------------------------------------------------------------------------
# Sona-faithful Frameless Pure-White Settings Window (with Spring Pill)
# ---------------------------------------------------------------------------

class _SpringSegmentedPill(QWidget):
    """Exact Sona `.seg` sliding thumb control with spring physics."""

    changed = Signal(int)

    def __init__(self, labels: list[str], cell_w: int = 76, height: int = 38, parent=None):
        super().__init__(parent)
        self.labels = list(labels)
        self.cell_w = cell_w
        self.pad = 3
        self._index = 0
        self._hover = -1
        self._pos = 0.0
        self._spring = Spring(0.0, stiffness=340.0, damping=26.0) if Spring else None
        self.setFixedSize(cell_w * len(self.labels) + self.pad * 2, height)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._step)

    def _step(self):
        if self._spring is not None:
            moving = self._spring.advance()
            self._pos = self._spring.value
            if not moving:
                self._pos = float(self._index)
                self._timer.stop()
        else:
            diff = self._index - self._pos
            if abs(diff) < 0.01:
                self._pos = float(self._index)
                self._timer.stop()
            else:
                self._pos += diff * 0.28
        self.update()

    def set_index(self, idx: int, animate: bool = False):
        idx = max(0, min(idx, len(self.labels) - 1))
        self._index = idx
        if animate and self._spring is not None:
            self._spring.retarget(float(idx))
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._pos = float(idx)
            if self._spring is not None:
                self._spring.snap(float(idx))
        self.update()

    def current_index(self) -> int:
        return self._index

    def _cell_at(self, x: float) -> int:
        idx = int((x - self.pad) // self.cell_w)
        return max(0, min(idx, len(self.labels) - 1))

    def mouseMoveEvent(self, e):
        h = self._cell_at(e.position().x())
        if h != self._hover:
            self._hover = h
            self.update()

    def leaveEvent(self, _e):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            idx = self._cell_at(e.position().x())
            if idx != self._index:
                self.set_index(idx, animate=True)
                self.changed.emit(idx)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        w, h = float(self.width()), float(self.height())

        # Soft track
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C_SOFT))
        p.drawRoundedRect(QRectF(0, 0, w, h), 12, 12)

        # Sliding dark thumb with subtle drop shadow (matching settings.html .thumb)
        tx = self.pad + self._pos * self.cell_w
        th = h - self.pad * 2
        thumb = QRectF(tx, self.pad, self.cell_w, th)
        p.setBrush(QColor(20, 24, 34, 42))
        p.drawRoundedRect(thumb.translated(0, 1.5), 9.5, 9.5)
        p.setBrush(QColor(C_BTN))
        p.drawRoundedRect(thumb, 9.5, 9.5)

        # Labels
        font = QFont("Microsoft YaHei UI", 10)
        p.setFont(font)
        for i, text in enumerate(self.labels):
            r = QRectF(self.pad + i * self.cell_w, 0, self.cell_w, h)
            if i == self._index:
                p.setPen(QColor(C_WHITE))
            elif i == self._hover:
                p.setPen(QColor(C_INK))
            else:
                p.setPen(QColor(C_SUB))
            p.drawText(r, Qt.AlignCenter, text)


class _KeycapBadge(QWidget):
    """Tactile 3D `<kbd>` keycap matching Sona's settings.html `.keys kbd`."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self._text = text
        fm = QFontMetrics(QFont("Segoe UI", 10))
        w = max(56, fm.horizontalAdvance(text) + 24)
        self.setFixedSize(w, 34)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 4)
        # Tactile bottom lip
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#cfd2d9"))
        p.drawRoundedRect(r.translated(0, 2.0), 8.5, 8.5)
        # White keycap face
        p.setBrush(QColor(C_WHITE))
        p.setPen(QPen(QColor("#d9dbe0"), 1.0))
        p.drawRoundedRect(r, 8.5, 8.5)
        p.setPen(QColor(C_INK))
        p.setFont(QFont("Segoe UI", 10))
        p.drawText(r, Qt.AlignCenter, self._text)


class _ModelCard(QPushButton):
    """Polished rounded card matching Sona's `settings.html .card` (height 118, radius 18)."""

    def __init__(self, eyebrow: str, glyph_kind: str, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(114)
        self.setObjectName("modelCard")
        self.setStyleSheet(
            """
            #modelCard {
                background: #f1f2f4;
                border: 1.5px solid transparent;
                border-radius: 18px;
                text-align: left;
            }
            #modelCard:hover {
                background: #e7e9ee;
            }
            #modelCard:pressed {
                background: #dcdfe6;
            }
            """
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 13, 15, 14)
        lay.setSpacing(2)

        top = QHBoxLayout()
        ey = QLabel(eyebrow)
        ey.setStyleSheet('color:#646771;font:13px "Microsoft YaHei UI";background:transparent;')
        ey.setAttribute(Qt.WA_TransparentForMouseEvents)
        glyph = _VectorGlyph(glyph_kind, size=18, color=C_INK)
        top.addWidget(ey)
        top.addStretch(1)
        top.addWidget(glyph)
        lay.addLayout(top)
        lay.addStretch(1)

        self.title_lbl = QLabel("")
        self.title_lbl.setStyleSheet('color:#22252d;font:500 19px "Microsoft YaHei UI";background:transparent;')
        self.title_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.sub_lbl = QLabel("")
        self.sub_lbl.setStyleSheet('color:#646771;font:12px "Microsoft YaHei UI";background:transparent;')
        self.sub_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(self.title_lbl)
        lay.addWidget(self.sub_lbl)

    def set_info(self, title: str, subtitle: str):
        self.title_lbl.setText(title)
        self.sub_lbl.setText(subtitle)


class _HoverActionRow(QPushButton):
    """Full-width hover-pill row matching Sona's `button.row`."""

    def __init__(self, title: str, note: str = "", parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(48)
        self.setObjectName("hoverRow")
        self.setStyleSheet(
            """
            #hoverRow {
                background: transparent;
                border: none;
                border-radius: 12px;
                padding: 0 10px;
                text-align: left;
            }
            #hoverRow:hover {
                background: #eceef2;
            }
            #hoverRow:pressed {
                background: #dfe2e9;
            }
            """
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(8)
        t = QLabel(title)
        t.setStyleSheet('color:#22252d;font:14px "Microsoft YaHei UI";background:transparent;')
        t.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.note_lbl = QLabel(note)
        self.note_lbl.setStyleSheet('color:#646771;font:13px "Microsoft YaHei UI";background:transparent;')
        self.note_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        chev = _VectorGlyph("chevron", size=14, color=C_SUB)
        lay.addWidget(t)
        lay.addStretch(1)
        lay.addWidget(self.note_lbl)
        lay.addWidget(chev)


class SonaSettingsWindow(QWidget):
    """Frameless pure-white rounded settings card faithfully matching Sona."""

    def __init__(self, desk):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.desk = desk
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Sona  ·  设置")
        self.setWindowIcon(load_app_icon(True))
        self._drag: QPoint | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 24)

        self.card = QFrame()
        self.card.setObjectName("settingsCard")
        self.card.setFixedWidth(428)
        self.card.setStyleSheet(
            """
            #settingsCard {
                background: #fcfcfd;
                border: 1px solid #e4e6ec;
                border-radius: 22px;
            }
            #settingsCard QLabel {
                color: #22252d;
                font: 14px "Microsoft YaHei UI";
                background: transparent;
            }
            #settingsCard QLabel#muted {
                color: #646771;
                font: 12px "Microsoft YaHei UI";
            }
            #settingsCard QFrame#divider {
                background: #eceef2;
                max-height: 1px;
                min-height: 1px;
            }
            #settingsCard QPushButton#winClose {
                background: transparent;
                border: none;
                border-radius: 15px;
            }
            #settingsCard QPushButton#winClose:hover {
                background: #eceef2;
            }
            #settingsCard QPushButton#footerLink {
                background: transparent;
                border: none;
                color: #646771;
                font: 13px "Microsoft YaHei UI";
                padding: 5px 6px;
                border-radius: 8px;
            }
            #settingsCard QPushButton#footerLink:hover {
                color: #22252d;
                background: #eff1f5;
            }
            """
        )
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(36)
        shadow.setOffset(0, 12)
        shadow.setColor(QColor(20, 24, 34, 52))
        self.card.setGraphicsEffect(shadow)
        outer.addWidget(self.card)

        root = QVBoxLayout(self.card)
        root.setContentsMargins(30, 16, 30, 20)
        root.setSpacing(0)

        # Frameless header bar with subtle close button
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, -10, 0)
        top_bar.addStretch(1)
        close_btn = QPushButton()
        close_btn.setObjectName("winClose")
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setToolTip("关闭设置")
        cl = QHBoxLayout(close_btn)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setAlignment(Qt.AlignCenter)
        cl.addWidget(_VectorGlyph("close", size=14, color=C_SUB))
        close_btn.clicked.connect(self.hide)
        top_bar.addWidget(close_btn)
        root.addLayout(top_bar)

        # Centered 3D hero ball with pastel halo
        hero = QVBoxLayout()
        hero.setAlignment(Qt.AlignCenter)
        hero.setSpacing(4)
        self.hero_ball = _HeroBallWidget(84)
        self.status_lbl = QLabel("● Sona 0.3.0 内核已就绪")
        self.status_lbl.setObjectName("muted")
        self.status_lbl.setAlignment(Qt.AlignCenter)
        hero.addWidget(self.hero_ball, 0, Qt.AlignCenter)
        hero.addWidget(self.status_lbl)
        root.addLayout(hero)
        root.addSpacing(18)

        # Two side-by-side main cards: 操作模型 | 离线听写
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.model_card = _ModelCard("操作模型", "send_plane")
        self.model_card.clicked.connect(self._pick_provider)
        self.voice_card = _ModelCard("离线听写", "waveform")
        self.voice_card.clicked.connect(self._pick_asr)
        cards.addWidget(self.model_card, 1)
        cards.addWidget(self.voice_card, 1)
        root.addLayout(cards)
        root.addSpacing(16)

        def add_divider():
            d = QFrame()
            d.setObjectName("divider")
            root.addWidget(d)

        def add_row(title: str, widget: QWidget):
            box = QWidget()
            box.setFixedHeight(50)
            r = QHBoxLayout(box)
            r.setContentsMargins(0, 0, 0, 0)
            r.addWidget(QLabel(title))
            r.addStretch(1)
            r.addWidget(widget)
            root.addWidget(box)

        add_divider()
        self.mode_seg = _SpringSegmentedPill(["只读", "操控", "输入"], cell_w=64, height=36)
        self.mode_seg.changed.connect(self.desk.set_mode_index)
        add_row("工作模式", self.mode_seg)
        add_divider()

        self.hotkey_badge = _KeycapBadge("Ctrl+Alt+Space")
        add_row("离线语音快捷键", self.hotkey_badge)
        add_divider()

        self.resp_seg = _SpringSegmentedPill(["普通", "快速"], cell_w=74, height=36)
        self.resp_seg.changed.connect(
            lambda i: self.desk.update_kernel_pref("response_speed", "fast" if i == 1 else "normal")
        )
        add_row("响应速度", self.resp_seg)
        add_divider()

        self.mouse_seg = _SpringSegmentedPill(["慢", "快"], cell_w=74, height=36)
        self.mouse_seg.changed.connect(
            lambda i: self.desk.update_kernel_pref("mouse_speed", "fast" if i == 1 else "slow")
        )
        add_row("鼠标移动速度", self.mouse_seg)
        add_divider()

        self.precise_seg = _SpringSegmentedPill(["关", "开"], cell_w=74, height=36)
        self.precise_seg.changed.connect(
            lambda i: self.desk.update_kernel_pref("precise", i == 1)
        )
        add_row("精确点击", self.precise_seg)
        add_divider()

        self.ask_seg = _SpringSegmentedPill(["关", "开"], cell_w=74, height=36)
        self.ask_seg.changed.connect(
            lambda i: self.desk.update_kernel_pref("ask_first", i == 1)
        )
        add_row("高危操作前确认", self.ask_seg)
        add_divider()

        # Action rows with Sona full-row pill hover
        inst_row = _HoverActionRow("自定义指令")
        inst_row.clicked.connect(self._open_instructions)
        root.addWidget(inst_row)
        add_divider()

        hud_row = _HoverActionRow("智能文字浮窗", "避障反色")
        hud_row.clicked.connect(lambda: (self.hide(), self.desk.preview_smart_note()))
        root.addWidget(hud_row)
        add_divider()

        root.addSpacing(14)

        footer = QHBoxLayout()
        sh_btn = QPushButton("Sona 高级设置")
        sh_btn.setObjectName("footerLink")
        sh_btn.setCursor(Qt.PointingHandCursor)
        sh_btn.clicked.connect(self.desk.open_sayhand_settings)

        log_btn = QPushButton("执行记录")
        log_btn.setObjectName("footerLink")
        log_btn.setCursor(Qt.PointingHandCursor)
        log_btn.clicked.connect(self._open_log)

        cx_btn = QPushButton("Codex 试验面板")
        cx_btn.setObjectName("footerLink")
        cx_btn.setCursor(Qt.PointingHandCursor)
        cx_btn.clicked.connect(self.desk.open_codex_panel)

        footer.addWidget(sh_btn)
        footer.addStretch(1)
        footer.addWidget(log_btn)
        footer.addStretch(1)
        footer.addWidget(cx_btn)
        root.addLayout(footer)

        self.adjustSize()
        self.refresh()

    def refresh(self):
        d = self.desk
        ready = bool(getattr(d, "ready", False))
        self.hero_ball.set_ready(ready)
        if ready:
            self.status_lbl.setText("● Sona 0.3.0 常驻热内核已就绪 · 急停 Esc×2")
        else:
            self.status_lbl.setText("○ " + (getattr(d, "status_detail", "") or "正在连接 Sona 内核…"))

        prov = d.current_provider()
        card_map = {
            "chatgpt": ("GPT", "ChatGPT 订阅"),
            "deepseek": ("DeepSeek", "API Key"),
            "openai": ("OpenAI", "API Key"),
            "custom": ("Gemini", "自定义 API"),
        }
        title, sub = card_map.get(prov, (prov, "自定义"))
        self.model_card.set_info(title, sub)

        asr = d.current_asr()
        asr_map = {
            "X-ASR": ("X-ASR", "本机离线 · 中英流式"),
            "auto": ("Whisper", "本机离线 · 多语自动"),
            "zh": ("Whisper", "本机离线 · 中文"),
            "en": ("Whisper", "本机离线 · 英文"),
            "Vosk": ("Vosk", "本机离线 · 中文轻量"),
        }
        at, asub = asr_map.get(asr, (asr, "本机离线"))
        self.voice_card.set_info(at, asub)

        self.mode_seg.set_index(d.current_mode_index(), animate=False)
        prefs = d.read_kernel_prefs()
        self.resp_seg.set_index(1 if prefs.get("response_speed") == "fast" else 0, animate=False)
        self.mouse_seg.set_index(1 if prefs.get("mouse_speed") == "fast" else 0, animate=False)
        self.precise_seg.set_index(1 if prefs.get("precise") else 0, animate=False)
        self.ask_seg.set_index(1 if prefs.get("ask_first", True) else 0, animate=False)

    def _pick_provider(self):
        m = QMenu(self)
        m.setStyleSheet(LIGHT_MENU_STYLE)
        cur = self.desk.current_provider()
        for label, pid in self.desk.provider_items():
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(pid == cur)
            a.triggered.connect(lambda _=False, p=pid: (self.desk.set_provider(p), self.refresh()))
        m.addSeparator()
        m.addAction("打开 Sona 登录 / 自定义 API…", self.desk.open_sayhand_settings)
        m.exec(self.model_card.mapToGlobal(QPoint(0, self.model_card.height() + 6)))

    def _pick_asr(self):
        m = QMenu(self)
        m.setStyleSheet(LIGHT_MENU_STYLE)
        cur = self.desk.current_asr()
        for label, code in self.desk.asr_items():
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(code == cur)
            a.triggered.connect(lambda _=False, c=code: (self.desk.set_asr(c), self.refresh()))
        m.exec(self.voice_card.mapToGlobal(QPoint(0, self.voice_card.height() + 6)))

    def _open_instructions(self):
        path = self.desk.instructions_path()
        dlg = QDialog(self)
        dlg.setWindowTitle("自定义指令")
        dlg.resize(420, 320)
        dlg.setStyleSheet("QDialog{background:#fcfcfd;color:#22252d;font:14px 'Microsoft YaHei UI';}")
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)
        hint = QLabel("写下希望助手一直遵守的习惯（保存在本机 .sayhand/instructions.md）：")
        hint.setStyleSheet("color:#646771;font:12px 'Microsoft YaHei UI';")
        hint.setWordWrap(True)
        edit = QPlainTextEdit()
        edit.setStyleSheet(
            "QPlainTextEdit{background:#f1f2f4;border:1px solid #e2e5eb;border-radius:12px;padding:12px;color:#22252d;}"
        )
        if path.is_file():
            try:
                edit.setPlainText(path.read_text(encoding="utf-8"))
            except OSError:
                pass
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setStyleSheet("background:#f1f2f4;border:none;border-radius:10px;padding:8px 18px;color:#22252d;")
        cancel.clicked.connect(dlg.reject)
        save = QPushButton("保存")
        save.setStyleSheet("background:#2c303a;color:#ffffff;border:none;border-radius:10px;padding:8px 20px;font-weight:600;")

        def do_save():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(edit.toPlainText().strip(), encoding="utf-8")
            dlg.accept()

        save.clicked.connect(do_save)
        row.addWidget(cancel)
        row.addWidget(save)
        lay.addWidget(hint)
        lay.addWidget(edit, 1)
        lay.addLayout(row)
        dlg.exec()

    def _open_log(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("会话与执行记录")
        dlg.resize(460, 340)
        dlg.setStyleSheet("QDialog{background:#fcfcfd;color:#22252d;font:14px 'Microsoft YaHei UI';}")
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 16, 20, 16)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setStyleSheet(
            "QPlainTextEdit{background:#f1f2f4;border:1px solid #e2e5eb;border-radius:12px;padding:12px;color:#22252d;font:13px 'Microsoft YaHei UI';}"
        )
        view.setPlainText(self.desk.log.toPlainText() or "暂无记录。")
        lay.addWidget(view)
        dlg.exec()

    # Smooth drag anywhere on the frameless card background
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _event):
        self._drag = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        event.ignore()
        self.hide()
