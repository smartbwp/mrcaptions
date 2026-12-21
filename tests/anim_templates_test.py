"""Animated caption templates: draw every "Animated" template at several moments and check that words come in
when spoken, that the movement settles, that the export keeps every moving frame, and that Fast export draws them
with the app (libass can't). Run: python tests/anim_templates_test.py [out_dir]  (writes a contact sheet there)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase, QGuiApplication, QImage, QPainter

app = QGuiApplication.instance() or QGuiApplication([])
from acs import templates
from acs.ai_decision_engine import can_use_fast_ass_captions
from acs.paths import ROOT
from acs.render import anim_windows, draw_caption, resolve

for fn in os.listdir(os.path.join(ROOT, "fonts")):
    if fn.lower().endswith((".ttf", ".otf")):
        QFontDatabase.addApplicationFont(os.path.join(ROOT, "fonts", fn))

W, H = 640, 360
FAIL = []


def check(ok, msg):
    if not ok:
        FAIL.append(msg)
        print("FAIL", msg)


def cap_of(text, gap=0.45, tail=0.6):
    ws = [{"t": x, "s": 0.1 + i * gap, "e": 0.1 + (i + 1) * gap} for i, x in enumerate(text.split())]
    return {"s": 0.0, "e": ws[-1]["e"] + tail, "words": ws}


def frame(st, cap, t):
    im = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    im.fill(Qt.transparent)
    p = QPainter(im)
    draw_caption(p, st, cap, t, W, H)
    p.end()
    return im


def ink(im):
    """Number of painted pixels (alpha > 0), on a coarse grid."""
    n = 0
    for y in range(0, im.height(), 2):
        for x in range(0, im.width(), 2):
            if im.pixelColor(x, y).alpha() > 8:
                n += 1
    return n


def same(a, b):
    return a == b


anim = [t for t in templates.TEMPLATES if "Animated" in t["cats"]]
check(8 <= len(anim) <= 15, "expected 8 to 15 animated templates, got %d" % len(anim))
check(len({t["id"] for t in templates.TEMPLATES}) == len(templates.TEMPLATES), "template ids are not unique")
check("Animated" in templates.CATEGORIES, "Animated category missing")
check(len(templates.in_category("Animated")) == len(anim), "in_category('Animated') does not list them")

out_dir = sys.argv[1] if len(sys.argv) > 1 else None
times = [0.02, 0.08, 0.16, 0.30, 0.60, 0.68, 1.05, 1.5, 1.82, 1.95]
sheet = QImage(W // 2 * len(times), H // 2 * len(anim), QImage.Format_RGB32) if out_dir else None
sp = None
if sheet is not None:
    sheet.fill(QColor("#30343b"))
    sp = QPainter(sheet)

for row, tpl in enumerate(anim):
    st = resolve(tpl, {})
    cap = cap_of(tpl.get("sample") or "The quick brown fox", tail=0.6)
    n = len(cap["words"])
    win = st.get("word_in", "none")
    # 1. painted at all, and the settled picture is stable (no movement left once everything is in)
    last = cap["words"][-1]["s"] + 0.40
    a, b = frame(st, cap, last), frame(st, cap, last + 0.02)
    check(ink(a) > 50, "%s: nothing drawn" % tpl["id"])
    loops = st["anim"] in ("jitter", "wave") or st.get("word_loop", "none") != "none"
    if not loops:
        check(same(a, b), "%s: still moving after every word is in" % tpl["id"])
    # 2. per-word entrance: a word that is not spoken yet is not drawn, and it is moving just after it is spoken
    if win != "none" and st["mode"] in ("word", "reveal") and n >= 2:
        w1 = cap["words"][1]["s"]
        before, settled = frame(st, cap, w1 - 0.01), frame(st, cap, w1 + 0.40)
        check(ink(before) < ink(settled) or (st.get("box") and not same(before, settled)),
              "%s: second word visible before it is spoken" % tpl["id"])
        check(not same(frame(st, cap, w1 + 0.05), frame(st, cap, w1 + 0.12)) or loops,
              "%s: second word does not move as it comes in" % tpl["id"])
    # 3. the exporter draws frame by frame where the picture moves
    wins = anim_windows(st, cap)
    check(bool(wins), "%s: anim_windows empty" % tpl["id"])
    if win != "none" and st["mode"] in ("word", "reveal"):
        for w in cap["words"][1:]:
            check(any(a_ <= w["s"] + 1e-6 and b_ > w["s"] + 0.05 for a_, b_ in wins),
                  "%s: no export window for word at %.2f" % (tpl["id"], w["s"]))
    if st.get("anim_out", "none") != "none":
        check(any(abs(b_ - cap["e"]) < 1e-6 for a_, b_ in wins), "%s: no export window for the exit" % tpl["id"])
        check(ink(frame(st, cap, cap["e"] - 0.005)) < ink(frame(st, cap, cap["e"] - 0.3)),
              "%s: exit animation does not fade out" % tpl["id"])
    # 4. Fast export: these are drawn by the app (libass would show them still)
    if st["anim"] not in ("none", "pop", "bounce", "zoom", "fade", "slide") or win != "none" \
            or st.get("anim_out", "none") != "none" or st.get("word_loop", "none") != "none" \
            or st.get("hi_anim") == "glide":
        check(not can_use_fast_ass_captions([cap], st, {"supports_ass": True}, True),
              "%s: Fast export would use libass and lose the motion" % tpl["id"])
    if sp is not None:
        for col, t in enumerate(times):
            im = frame(st, cap, t * (cap["e"] / 2.0))
            sp.fillRect(col * W // 2, row * H // 2, W // 2, H // 2, QColor("#3a3f47" if (row + col) % 2 else "#30343b"))
            sp.drawImage(col * W // 2, row * H // 2, im.scaled(W // 2, H // 2, Qt.IgnoreAspectRatio,
                                                                 Qt.SmoothTransformation))
        sp.setPen(QColor("#ffffff"))
        sp.drawText(4, row * H // 2 + 14, tpl["name"])

# glide pill moves between words (and is where the spoken word is once settled)
g = resolve(templates.get("anim_glide_pill"), {})
cap = cap_of("one two three")
w1 = cap["words"][1]["s"]
check(not same(frame(g, cap, w1 + 0.02), frame(g, cap, w1 + 0.07)), "glide pill does not slide")
check(same(frame(g, cap, w1 + 0.20), frame(g, cap, w1 + 0.25)), "glide pill does not settle")

# old templates keep their look: an existing word template with no new keys draws as before at a settled moment
old = resolve(templates.get("word_hormozi"), {})
check(ink(frame(old, cap, 0.9)) > 50, "existing template no longer draws")
# templates whose motion never settles (jitter, wave) are now exported frame by frame for the whole caption
for tid in ("fx_jitter", "fx_candy_wave"):
    st = resolve(templates.get(tid), {})
    check(anim_windows(st, cap) == [(cap["s"], cap["e"])], "%s: export would freeze its motion" % tid)
# a user picking a word entrance on any template (Style panel) works through resolve()
st = resolve(templates.get("classic_white"), {"word_in": "pop"})
check(ink(frame(st, cap, w1 - 0.01)) < ink(frame(st, cap, w1 + 0.4)), "word_in override has no effect")

if sp is not None:
    sp.end()
    os.makedirs(out_dir, exist_ok=True)
    sheet.save(os.path.join(out_dir, "animated_templates.png"))
    print("sheet:", os.path.join(out_dir, "animated_templates.png"))
print("%d templates, %d failures" % (len(anim), len(FAIL)))
print("ALL OK" if not FAIL else "FAILED")
sys.exit(1 if FAIL else 0)
