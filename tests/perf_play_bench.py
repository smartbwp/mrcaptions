"""Heavy-timeline playback benchmark: main video + N video tracks (adjust / fx / transforms) + captions.
Plays PLAY_S seconds and prints UI-thread stalls, player paints/s, distinct layer frames/s and where time goes.
usage: QT_QPA_PLATFORM=offscreen python tests/perf_play_bench.py REPO MEDIA_DIR [layers] [fx 0/1]
MEDIA_DIR holds v1.mp4 .. v4.mp4 (any 1080p clips). Env: PLAY_S=12, BENCH_NOPROXY=1 (no edit proxies),
BENCH_WAIT_PROXY=1 (play once the light edit copies are ready),
MRC_PREVIEW_THREADS=0 (old UI-thread path), MRC_SIMULATE_RAM_GB=4 (low-end tier)."""
import os, sys, time, json
try:
    import resource
except ImportError:  # Windows
    resource = None
if len(sys.argv) < 3:  # run by hand with sample media; without it, say so instead of crashing
    print("SKIP perf_play_bench: needs 2 arguments (REPO, MEDIA); see the top of this file for how to run it")
    sys.exit(0)
REPO, MEDIA = sys.argv[1], sys.argv[2]
NL = int(sys.argv[3]) if len(sys.argv) > 3 else 3
USE_FX = int(sys.argv[4]) if len(sys.argv) > 4 else 1
PLAY_S = float(os.environ.get("PLAY_S", "12"))
sys.path.insert(0, REPO)
os.environ.setdefault("MRC_NO_TELEMETRY", "1")
import acs.main as AM
import acs.ui as UI
import acs.widgets as WG
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

T = {}  # name -> [total_s, calls, max_s]


def wrap(cls, name, label=None):
    f = getattr(cls, name)
    lab = label or name

    def w(*a, **k):
        t0 = time.perf_counter()
        try:
            return f(*a, **k)
        finally:
            d = time.perf_counter() - t0
            r = T.setdefault(lab, [0.0, 0, 0.0])
            r[0] += d; r[1] += 1; r[2] = max(r[2], d)
    setattr(cls, name, w)


MW = UI.MainWindow
for n in ("_vt_layers", "_on_frame", "_sync_vtracks", "_on_tick"):
    if hasattr(MW, n):
        wrap(MW, n)
wrap(WG.VideoView, "paintEvent", "view.paint")
try:
    from PySide6.QtMultimedia import QVideoFrame
    wrap(QVideoFrame, "toImage", "QVideoFrame.toImage")
except Exception as e:
    print("no toImage wrap", e)
from acs import motion as MO, fx as FXM
wrap(MO, "adjust_image", "motion.adjust_image")
wrap(FXM, "clip_frame_image", "fx.clip_frame_image")

orig = QApplication.exec
res = {}


def fake(self=None):
    app = QApplication.instance()
    w = [x for x in app.topLevelWidgets() if x.__class__.__name__ == "MainWindow"][0]
    w.resize(1600, 950)
    w.show()
    gaps = []
    last = [time.perf_counter()]
    rec = [False]
    keys = set()
    mkeys = set()
    paint_ms = []
    nb = [0]
    keyed = [0]
    paints = [0]

    def beat():
        now = time.perf_counter()
        if rec[0]:
            gaps.append(now - last[0])
            fr = w.view.frame
            if fr is not None:
                mkeys.add(fr.cacheKey())
            nb[0] += 1
            if nb[0] % 50 == 0:  # the player's own paint cost, sampled
                t0 = time.perf_counter(); w.view.grab(); paint_ms.append(1000 * (time.perf_counter() - t0))
            for im, _st in (w.view.vlayers or []):
                try:
                    keys.add(im.cacheKey())
                except Exception:
                    pass
        last[0] = now
    hb = QTimer(); hb.setInterval(4); hb.timeout.connect(beat); hb.start()
    pe = WG.VideoView.paintEvent

    def s1():
        if os.environ.get("BENCH_NOPROXY"):
            from acs.media_proxy import PROXY_ENGINE
            PROXY_ENGINE.configure(enabled=False)
        w.load_media(MEDIA + "/v1.mp4")
        for k in range(NL):
            w.add_media([MEDIA + "/v%d.mp4" % (2 + k % 3)], "o%d" % (k + 1), 0.0)
        # small picture-in-picture layers so all are visible, each with a look and (optionally) an effect
        ov = [a for a in w.aclips if a.get("vt")]
        for k, a in enumerate(ov):
            a["tf"] = {"x": -0.3 + 0.3 * (k % 3), "y": -0.25 + 0.5 * (k // 3 % 2), "s": 0.45}
            a["adj"] = {"ct": 1.15, "sat": 0.85, "temp": -0.25, "vig": 0.45}
            if USE_FX and k == 0:
                a["fx"] = [{"id": "e1", "fx": "glow", "amt": 0.6, "enabled": True}]
        w.caps = [{"s": i * 1.0, "e": i * 1.0 + 0.95,
                   "words": [{"t": "Word%d" % i, "s": i * 1.0, "e": i * 1.0 + 0.5},
                             {"t": "next", "s": i * 1.0 + 0.5, "e": i * 1.0 + 0.95}]} for i in range(35)]
        w.caps_changed()
        w._seq_changed()
        w.seek(1.0)

    def s2():
        T.clear()
        rec[0] = True
        res["t0"] = time.perf_counter(); res["c0"] = time.process_time(); res["pt0"] = w._t
        w.toggle_play()

    def s3():
        rec[0] = False
        res["wall"] = time.perf_counter() - res["t0"]
        res["cpu"] = time.process_time() - res["c0"]
        res["played"] = w._t - res["pt0"]
        w.toggle_play()
        g = sorted(gaps)
        out = {
            "layers": NL, "fx": USE_FX,
            "played_s": round(res["played"], 2), "wall_s": round(res["wall"], 2),
            "cpu_pct_of_1core": round(100 * res["cpu"] / res["wall"]),
            "ui_gap_ms_p50": round(1000 * g[len(g) // 2], 1),
            "ui_gap_ms_p95": round(1000 * g[int(len(g) * 0.95)], 1),
            "ui_gap_ms_max": round(1000 * g[-1], 1),
            "ui_stalls_over_50ms": sum(1 for x in g if x > 0.05),
            "distinct_layer_frames_per_s": round(len(keys) / res["wall"], 1),
            "main_frames_per_s": round(len(mkeys) / res["wall"], 1),
            "paint_ms_avg": round(sum(paint_ms) / max(1, len(paint_ms)), 1),
            "paint_ms_max": round(max(paint_ms or [0]), 1),
            "pipeline": (lambda fp: fp and {"workers": fp.n, "done": fp.done, "dropped": fp.dropped,
                                            "busy_pct": round(100 * fp.busy_s / res["wall"])})(w.__dict__.get("_fpipe")),
            "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024) if resource else None,
            "time": {k: {"ms_per_s": round(1000 * v[0] / res["wall"], 1), "calls": v[1], "avg_ms": round(1000 * v[0] / max(1, v[1]), 2),
                         "max_ms": round(1000 * v[2], 1)} for k, v in sorted(T.items(), key=lambda kv: -kv[1][0])},
        }
        print("RESULT " + json.dumps(out))
        app.quit()
    QTimer.singleShot(500, s1)
    def wait_px():
        from acs.media_proxy import PROXY_ENGINE
        srcs = [c["src"] for c in w.clips] + [a["src"] for a in w.aclips if a.get("vt")]
        ready = [PROXY_ENGINE.proxy_for(s) != s for s in srcs]
        res.setdefault("w0", time.perf_counter())
        if all(ready) or time.perf_counter() - res.setdefault("w0", time.perf_counter()) > 240:
            print("proxies ready: %d/%d after %.0f s" % (sum(ready), len(ready), time.perf_counter() - res["w0"]), flush=True)
            w._seq_changed(keep_player=False) if hasattr(w, "_seq_changed") else None
            w.seek(1.0)
            QTimer.singleShot(1500, s2)
            QTimer.singleShot(1500 + int(PLAY_S * 1000), s3)
        else:
            QTimer.singleShot(1000, wait_px)
    if os.environ.get("BENCH_WAIT_PROXY"):
        QTimer.singleShot(6000, wait_px)
    else:
        QTimer.singleShot(6000, s2)
    if not os.environ.get("BENCH_WAIT_PROXY"):
        QTimer.singleShot(6000 + int(PLAY_S * 1000), s3)
        QTimer.singleShot(6000 + int(PLAY_S * 1000) + 8000, app.quit)
    return orig()


QApplication.exec = staticmethod(fake)
sys.argv = [sys.argv[0]]
AM.main()
