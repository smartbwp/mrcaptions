"""assets/icon_source.png (the rounded neon logo on white) -> app.ico (16..256, PNG entries), app.png, assets/icon.png"""
import struct, sys
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPainterPath
app = QGuiApplication(sys.argv)
src = QImage("assets/icon_source.png").convertToFormat(QImage.Format_ARGB32_Premultiplied)
x0, y0, x1, y1, r = 44, 48, 1210, 1214, 205  # outer edge of the green rim
side = max(x1 - x0, y1 - y0)
out = QImage(side, side, QImage.Format_ARGB32_Premultiplied)
out.fill(Qt.transparent)
p = QPainter(out)
p.setRenderHint(QPainter.Antialiasing, True)
p.setRenderHint(QPainter.SmoothPixmapTransform, True)
path = QPainterPath()
path.addRoundedRect(QRectF(0, 0, side, side), r, r)
p.setClipPath(path)
p.drawImage(QRectF(0, 0, side, side), src, QRectF(x0, y0, side, side))
p.end()
big = out.scaled(512, 512, Qt.KeepAspectRatio, Qt.SmoothTransformation)
big.save("assets/icon.png")
out.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation).save("app.png")
sizes = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
blobs = []
for s in sizes:
    im = out.scaled(s, s, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.WriteOnly); im.save(buf, "PNG")
    blobs.append(bytes(ba))
hdr = struct.pack("<HHH", 0, 1, len(sizes))
off = 6 + 16 * len(sizes)
ent = b""
for s, b in zip(sizes, blobs):
    ent += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(b), off)
    off += len(b)
open("app.ico", "wb").write(hdr + ent + b"".join(blobs))
print("icon ok", len(sizes), "sizes")
