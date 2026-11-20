"""Generuje ikonę aplikacji (studio_hd.ico) – fioletowy kafel z iskrami."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QByteArray, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

from studio_hd.core.imaging import qimage_to_pil  # noqa: E402
from studio_hd.ui.icons import svg  # noqa: E402


def render(size: int = 256) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor("#8f6bff"))
    g.setColorAt(1, QColor("#ff3d8b"))
    p.setBrush(g)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(size * 0.04, size * 0.04, size * 0.92, size * 0.92), size * 0.22, size * 0.22)
    r = QSvgRenderer(QByteArray(svg("sparkles", "#ffffff", stroke=1.9).encode()))
    m = size * 0.18
    r.render(p, QRectF(m, m, size - 2 * m, size - 2 * m))
    p.end()
    return img


if __name__ == "__main__":
    app = QGuiApplication([])
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "packaging" / "studio_hd.ico"
    pil = qimage_to_pil(render(256))
    pil.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    pil.save(out.with_suffix(".png"))
    print(out)
