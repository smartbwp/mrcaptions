"""Player (video + live caption preview), timeline and template thumbnails."""
from collections import OrderedDict
import os
import threading

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QThread, QTimer, Signal, QSize
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPen, QPixmap, QBrush,
                           QPainterPath)
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import captions as C
from . import design_system as DS
from .render import draw_caption, resolve

ACCENT = QColor("#5DC387")


class _FxPreviewWorker(QThread):
    """Background QThread that runs heavy per-pixel FX off the Qt UI thread.
    Uses a latest-frame-wins slot so stale playback frames are dropped automatically."""
    ready = Signal(object, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        if hasattr(self, "setUpdateBehavior") and hasattr(_VideoViewBase, "NoPartialUpdate"):
            try:
                self.setUpdateBehavior(_VideoViewBase.NoPartialUpdate)
            except Exception:
                pass
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._pending = None
        self._stop = False

    def submit(self, img: QImage, fxa: list, t: float, cache_key, max_h: int = 360):
        # Downscale BEFORE copying so UI thread never copies full 1080p/4K frames
        small = img.scaledToHeight(int(max_h), Qt.FastTransformation) if (max_h and img.height() > max_h) else img.copy()
        with self._cond:
            self._pending = (small, [dict(e) for e in fxa], float(t), cache_key, max_h)
            self._cond.notify()

    def stop_worker(self):
        with self._cond:
            self._stop = True
            self._pending = None
            self._cond.notify_all()
        if self.isRunning():
            self.wait(400)

    def run(self):
        from . import fx as FX
        while True:
            with self._cond:
                while self._pending is None and not self._stop:
                    self._cond.wait(timeout=0.5)
                if self._stop:
                    return
                job = self._pending
                self._pending = None
            img, fxa, t, cache_key, max_h = job
            try:
                out = FX.frame_image(img, fxa, t, max_h=max_h)
                if out is not None and not out.isNull():
                    self.ready.emit(cache_key, out)
            except Exception:
                pass


def fmt_time(t, cs=True):
    t = max(0.0, t)
    m, s = divmod(t, 60)
    if cs:
        return "%02d:%05.2f" % (m, s)
    return "%02d:%02d" % (m, int(s))


# Use QWidget for VideoView: GPU pixel FX run in acs/gpu_fx_shader.py (235 FPS offscreen GLSL),
# avoiding Qt6 Windows QOpenGLWidget + QPainter / QGraphicsOpacityEffect 0xc0000005 context crashes.
_VideoViewBase = QWidget


class VideoView(_VideoViewBase):
    """Shows the current video frame (or a canvas for audio files) and draws the caption on top.
    Drag the caption with the mouse to place it anywhere (CapCut-like)."""
    moved = Signal(float, float)      # caption centre while dragging, 0..1 of the video
    scaled = Signal(float)            # caption scale factor while dragging corner handle
    stretched = Signal(float, float)  # caption width / height stretch while dragging a corner (Uniform scale off)
    spec_selected = Signal(str)       # emitted when user clicks a spatial effect in Player
    spec_edited = Signal(str, dict, bool)  # (fx_id, {pos_x, pos_y, width, height}, finished)
    move_done = Signal()
    empty_clicked = Signal()          # click on the empty player: choose a file
    layer_pick = Signal(int)          # a click on a video-track layer: its index in vlayers
    layer_edit = Signal(str, dict)    # "start" / "move" / "done", {"x", "y", "s", "r"} of the selected layer
    context_requested = Signal(object)  # right-click global pos for Player context menu
    zoom_changed = Signal(object)       # emitted on Ctrl+Wheel zoom change ("fit" or float)

    def __init__(self, parent=None):
        super().__init__(parent)
        if hasattr(self, "setUpdateBehavior") and hasattr(_VideoViewBase, "NoPartialUpdate"):
            try:
                self.setUpdateBehavior(_VideoViewBase.NoPartialUpdate)
            except Exception:
                pass
        self.setMinimumSize(320, 200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.frame = None
        self.W, self.H = 1920, 1080
        self.bg = QColor("#1b2430")
        self.st = None
        self.caps = []
        self.t = 0.0
        self.has_media = False
        self.placeholder = ""
        self.setLayoutDirection(Qt.LeftToRight)
        self.fit = "fit"       # fit / blur / fill (Shorts canvas)
        self.zoom = 1.0        # clip zoom (Ken Burns) at this moment
        self.mtf = None        # main-track clip position / scale / rotation now (camera moves, angles), or None
        self.flash = None      # (colour, opacity) of a clip's start transition
        self.xf = None         # (transition id, progress, last picture of the clip before, its zoom)
        self.vlayers = []      # (picture, motion state) of the video tracks above the main track, bottom first
        self.adj_clip = None   # the main-track clip shown now (its colour look / adjust)
        self._adj_cache = (None, None)
        self.half = False
        self._half_cache = (None, None)
        self.sel_box = None    # (unused)
        self.no_caps = False   # the captions track is hidden
        self.sel_layer = -1    # index in vlayers of the selected video-track clip: handles to move / size / turn it
        self._lg = None        # the handle drag in progress
        self._blur_src = None
        self._blur_img = None
        self.overlay_below_fn = None  # draws Track 4 (below B-roll) text / title / sticker layers
        self.overlay_fn = None        # draws above-B-roll text / logo / progress layers (video coordinates)
        self.bgrm = None        # background removal of the clip shown (dict) -> fg is drawn over its background
        self.fg = None          # the frame with alpha (QImage), made by the window
        self._bgf = (None, None)  # (path, QImage) picture behind the person
        self.layer_drag = None  # callback(phase, video pos, offset) -> offset; drags a layer
        self._ldrag = None
        self.cap_rect = None   # last drawn caption block, video coordinates
        self._drag = None
        self._cap_resize = None  # (corner_idx, center_pt, start_dist, orig_scale, stretch drag or None)
        self.cap_scale = 1.0     # current caption scale synced from MainWindow
        self.cap_uniform = True  # caption Uniform scale: corners keep the shape; off: corners stretch width / height
        self.cap_stretch = (1.0, 1.0)  # caption width / height stretch synced from MainWindow
        self._spec_drag = None   # dict for Audio Spectrum mouse move/resize in player
        self.sel_fx_id = None    # currently selected FX item id (prevents stray drags moving clips)
        self.drag_state = "IDLE" # explicit interaction state machine
        self.setFocusPolicy(Qt.ClickFocus)
        self.snap = False
        self.playing = False
        self.safe_zone = False
        self.grid_guides = False
        self.center_guides = False
        self.checkerboard = False
        self.clean_playback = True
        self.show_overlays = True
        self.view_zoom = "fit"        # "fit" or float 0.25..2.0 (viewer zoom only; never alters export)
        self.preview_quality = "auto" # "full", "half", "quarter", "auto" (preview only; never alters export)
        self._suppress_guides = False
        self._fx_cache = OrderedDict()  # LRU cache for processed FX frames (max 24 entries)
        self._fx_last_img = None
        self._fx_worker = None
        self.destroyed.connect(self._shutdown_fx_worker)
        self.setMouseTracking(True)

    def _shutdown_fx_worker(self):
        w = getattr(self, "_fx_worker", None)
        if w is not None:
            self._fx_worker = None
            try:
                w.stop_worker()
            except Exception:
                pass

    def _ensure_fx_worker(self):
        if self._fx_worker is None:
            self._fx_worker = _FxPreviewWorker(self)
            self._fx_worker.ready.connect(self._on_fx_ready)
            self._fx_worker.start()
        return self._fx_worker

    def _on_fx_ready(self, cache_key, out_img):
        if out_img is None or out_img.isNull():
            return
        self._fx_cache[cache_key] = out_img
        self._fx_cache.move_to_end(cache_key)
        while len(self._fx_cache) > 24:
            self._fx_cache.popitem(last=False)
        self._fx_last_img = out_img
        self.update()

    def _apply_fx_preview(self, img: QImage, fxa: list) -> QImage:
        """Apply pixel FX using real-time OpenGL GLSL GPU Shader (120-260 FPS with 6+ stacked FX),
        with automatic LRU caching and non-blocking CPU fallback for non-shader custom effects."""
        from . import fx as FX
        sig = FX.fx_cache_sig(fxa, self.t, playing=self.playing)
        if sig is None or img is None or img.isNull():
            return img
        n_fx = len(sig[1]) if isinstance(sig, tuple) and len(sig) > 1 else len(fxa)

        # CapCut-style real-time GPU Fragment Shader fast path (< 4ms for 6+ stacked FX, works on low-end GPUs too!)
        try:
            from .gpu_fx_shader import GPU_FX, can_gpu_accelerate
            act = [e for e in FX.active(fxa, self.t) if FX.resolve_id(e.get("fx", "")) in FX.OPS.RENDERERS]
            if act and can_gpu_accelerate(act):
                low_end = (os.cpu_count() or 4) <= 4
                gpu_mh = 480 if (low_end or self.playing) else 720
                cache_key = ("gpu", img.cacheKey(), img.width(), img.height(), gpu_mh, sig)
                cached = self._fx_cache.get(cache_key)
                if cached is not None:
                    self._fx_cache.move_to_end(cache_key)
                    self._fx_last_img = cached
                    return cached
                work_im = img.scaledToHeight(gpu_mh, Qt.FastTransformation) if img.height() > gpu_mh else img
                gpu_out = GPU_FX.process(work_im, act, self.t)
                if gpu_out is not None and not gpu_out.isNull():
                    self._fx_cache[cache_key] = gpu_out
                    self._fx_cache.move_to_end(cache_key)
                    while len(self._fx_cache) > 24:
                        self._fx_cache.popitem(last=False)
                    self._fx_last_img = gpu_out
                    return gpu_out
        except Exception:
            pass

        # CPU fallback with adaptive resolution + non-blocking background QThread offload
        if self.playing:
            max_h = 360 if n_fx <= 2 else (300 if n_fx == 3 else 240)
        else:
            max_h = 540 if n_fx <= 2 else 420
        cache_key = (img.cacheKey(), img.width(), img.height(), max_h, sig)
        cached = self._fx_cache.get(cache_key)
        if cached is not None:
            self._fx_cache.move_to_end(cache_key)
            self._fx_last_img = cached
            return cached
        heavy = any(FX.resolve_id(e.get("fx", "")) in FX.HEAVY_PREVIEW for e in FX.active(fxa, self.t))
        if (self.playing or n_fx >= 2 or heavy) and not getattr(self, "_suppress_guides", False):
            self._ensure_fx_worker().submit(img, fxa, self.t, cache_key, max_h)
            if self._fx_last_img is not None and not self._fx_last_img.isNull():
                return self._fx_last_img
            return img
        out = FX.frame_image(img, fxa, self.t, max_h=max_h)
        self._fx_cache[cache_key] = out
        self._fx_cache.move_to_end(cache_key)
        while len(self._fx_cache) > 24:
            self._fx_cache.popitem(last=False)
        self._fx_last_img = out
        return out

    def set_view_zoom(self, mode):
        if mode == "fit" or mode is None:
            self.view_zoom = "fit"
        else:
            self.view_zoom = max(0.25, min(2.0, float(mode)))
        self.update()
        self.zoom_changed.emit(self.view_zoom)

    def step_view_zoom(self, direction):
        steps = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0]
        if self.view_zoom == "fit":
            tr = self.target_rect()
            cur = tr.width() / max(1.0, float(self.W))
        else:
            cur = float(self.view_zoom)
        if direction > 0:
            nxt = next((s for s in steps if s > cur + 0.03), steps[-1])
        else:
            nxt = next((s for s in reversed(steps) if s < cur - 0.03), steps[0])
        self.set_view_zoom(nxt)

    def set_preview_quality(self, q):
        q = str(q or "auto").lower()
        if q not in ("full", "half", "quarter", "auto"):
            q = "auto"
        self.preview_quality = q
        self.half = (q == "half")
        self._half_cache = (None, None)
        self._fit_cache = (None, None)
        self.update()

    def grab_composite_frame(self):
        """Render the exact composite video frame (without guides or selection handles) for PNG export / copy."""
        if not self.has_media:
            return QImage()
        prev_sup = self._suppress_guides
        prev_zoom = self.view_zoom
        self._suppress_guides = True
        self.view_zoom = "fit"
        try:
            pm = self.grab()
            tr = self.target_rect()
            dpr = pm.devicePixelRatio()
            crop = QRectF(tr.x() * dpr, tr.y() * dpr, tr.width() * dpr, tr.height() * dpr).toRect()
            img = pm.toImage().copy(crop.intersected(pm.toImage().rect()))
            return img
        finally:
            self._suppress_guides = prev_sup
            self.view_zoom = prev_zoom
            self.update()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            dy = e.angleDelta().y()
            if dy != 0:
                self.step_view_zoom(1 if dy > 0 else -1)
                e.accept()
                return
        super().wheelEvent(e)

    def contextMenuEvent(self, e):
        self.context_requested.emit(e.globalPos())
        e.accept()

    def set_frame(self, img):
        self.frame = img
        self.update()

    def set_bg_file(self, path):
        """The picture (or a video's first frame) shown behind a person whose background is removed."""
        if path == self._bgf[0]:
            return
        img = None
        if path and os.path.isfile(path):
            img = QImage(path)
            if img.isNull():  # a video: its first frame
                import subprocess
                from .paths import tool
                r = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", path, "-frames:v", "1", "-vf",
                                    "scale=960:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                                   capture_output=True, creationflags=0x08000000 if os.name == "nt" else 0)
                img = QImage.fromData(r.stdout, "PNG") if r.stdout else None
        self._bgf = (path, img)

    def set_canvas(self, w, h):
        self.W, self.H = max(2, int(w)), max(2, int(h))
        self.update()

    def target_rect(self):
        r = self.rect().adjusted(8, 8, -8, -8)
        if self.view_zoom == "fit" or self.view_zoom is None:
            k = min(r.width() / self.W, r.height() / self.H)
        else:
            k = float(self.view_zoom)
        w, h = self.W * k, self.H * k
        return QRectF(r.x() + (r.width() - w) / 2, r.y() + (r.height() - h) / 2, w, h)

    def base_params(self, has_fx=False):
        """How the player shrinks a frame before colour / effects (UI thread; the worker threads get a copy)."""
        pq = getattr(self, "preview_quality", "auto")
        tr = self.target_rect()
        dpr = 1.0 if self.playing else self.devicePixelRatioF()
        lim = max(64, int(max(tr.width(), tr.height()) * dpr * (1.6 if self.zoom and self.zoom > 1.01 else 1.0)))
        if self.playing and pq != "full":
            # Keep playback sharp (up to 1280px / 720p normal, 854px / 480p with heavy pixel FX). Low-end
            # profiles and memory pressure preview lighter (854px / 640px) so playback keeps its frame rate.
            from .playback_optimizer import PLAYBACK_OPT as _PO
            light = getattr(_PO, "lightweight", False) or _PO.quality_scale < 0.99
            lim = min(lim, (640 if has_fx else 854) if light else (854 if has_fx else 1280))
        return (pq, bool(self.half), bool(self.playing), lim)

    def _adjusted(self, frame, has_fx=False):
        """The frame with the current clip's colour (look / adjust), downscaled BEFORE heavy per-pixel work."""
        pre = getattr(self, "_pre_adj", None)
        if pre is not None and frame is not None and not frame.isNull() and frame.cacheKey() == pre[0]:
            # the worker threads already shrank this frame (and coloured it, when the clip's settings still match)
            if pre[1] == main_sig(self.adj_clip, self.playing):
                return pre[2]
        elif frame is not None and not frame.isNull():
            k = (frame.cacheKey(),) + self.base_params(has_fx)
            if getattr(self, "_fit_cache", (None,))[0] != k:
                self._fit_cache = (k, base_scale(frame, k[1:]))
            frame = self._fit_cache[1]
        if frame is not None and not frame.isNull() and self.adj_clip is not None:
            frame = tf_image(frame, self.adj_clip, self.__dict__.setdefault("_tf_cache", {}),
                             getattr(self, "adj_src_t", None))
        c = self.adj_clip
        if c is not None and frame is not None and c.get("fx"):
            from . import fx as FX
            loc_t = float(getattr(self, "adj_src_t", 0.0) or 0.0)
            cfx_sig = (frame.cacheKey(), repr([(e.get("id"), e.get("fx"), e.get("amt"), e.get("enabled")) for e in c["fx"]]))
            if getattr(self, "_clip_fx_cache", (None,))[0] != cfx_sig:
                self._clip_fx_cache = (cfx_sig, FX.clip_frame_image(frame, c["fx"], loc_t, max_h=360 if self.playing else 540))
            frame = self._clip_fx_cache[1]
        if c is None or frame is None:
            return frame
        from . import motion as M
        if not M.adj_active(c):
            return frame
        key = (id(frame), frame.cacheKey(), repr(sorted((c.get("adj") or {}).items())))
        if self._adj_cache[0] != key:
            self._adj_cache = (key, M.adjust_image(frame, c))
        return self._adj_cache[1]

    def _draw_pic(self, p, tr, frame, zoom, use_bgrm, mt=None):
        """The picture (fit / blur / fill, zoom, removed background) into rect tr."""
        if getattr(self, "checkerboard", False) and not getattr(self, "_suppress_guides", False):
            p.save()
            p.setClipRect(tr)
            sq = 12.0
            c1, c2 = QColor("#252B33"), QColor("#1A1F26")
            y0 = tr.top()
            row_i = 0
            while y0 < tr.bottom():
                x0 = tr.left()
                col_i = row_i & 1
                while x0 < tr.right():
                    p.fillRect(QRectF(x0, y0, sq, sq), c1 if (col_i & 1) == 0 else c2)
                    x0 += sq
                    col_i += 1
                y0 += sq
                row_i += 1
            p.restore()
        p.save()
        p.setClipRect(tr)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        fw, fh = frame.width(), frame.height()
        cover = max(tr.width() / max(1, fw), tr.height() / max(1, fh))
        k = cover if self.fit == "fill" else min(tr.width() / max(1, fw), tr.height() / max(1, fh))
        p.fillRect(tr, QColor("#000000"))
        if self.fit == "blur":
            if self._blur_src is not frame:  # cheap blur: tiny copy drawn large
                self._blur_src = frame
                self._blur_img = frame.scaled(max(2, fw // 24), max(2, fh // 24), Qt.IgnoreAspectRatio,
                                                   Qt.SmoothTransformation)
            bw, bh = fw * cover, fh * cover
            p.drawImage(QRectF(tr.center().x() - bw / 2, tr.center().y() - bh / 2, bw, bh), self._blur_img)
            p.fillRect(tr, QColor(0, 0, 0, 40))
        k *= zoom
        fr = QRectF(tr.center().x() - fw * k / 2, tr.center().y() - fh * k / 2, fw * k, fh * k)
        if mt:  # the clip's own camera move / angle, as the export draws it
            p.translate(tr.center().x() + mt["x"] * tr.width(), tr.center().y() + mt["y"] * tr.height())
            p.rotate(mt["r"])
            p.scale(mt["s"], mt["s"])
            p.translate(-tr.center().x(), -tr.center().y())
        if use_bgrm and self.bgrm is not None and self.fg is not None:
            fill = self.bgrm.get("fill") or "color"
            if fill == "blur":
                if self._blur_src is not frame:
                    self._blur_src = frame
                    self._blur_img = frame.scaled(max(2, fw // 24), max(2, fh // 24), Qt.IgnoreAspectRatio,
                                                       Qt.SmoothTransformation)
                bw, bh = fw * cover, fh * cover
                p.drawImage(QRectF(tr.center().x() - bw / 2, tr.center().y() - bh / 2, bw, bh), self._blur_img)
                p.fillRect(tr, QColor(0, 0, 0, 40))
            elif fill in ("image", "video") and self._bgf[1] is not None and not self._bgf[1].isNull():
                bi = self._bgf[1]
                kk = max(tr.width() / max(1, bi.width()), tr.height() / max(1, bi.height()))
                p.drawImage(QRectF(tr.center().x() - bi.width() * kk / 2, tr.center().y() - bi.height() * kk / 2,
                                   bi.width() * kk, bi.height() * kk), bi)
            else:
                p.fillRect(tr, QColor(self.bgrm.get("color") or "#1E1E1E"))
            p.drawImage(fr, self.fg)
        else:
            p.drawImage(fr, frame)
        p.restore()

    def paintEvent(self, ev):
        p = QPainter(self)
        try:
            self._paint_view(ev, p)
            if self.has_media:
                p.setRenderHint(QPainter.Antialiasing, True)
                p.setPen(QPen(QColor(255, 255, 255, 22), 1))
                p.setBrush(Qt.NoBrush)
                p.drawRect(self.target_rect().adjusted(-0.5, -0.5, 0.5, 0.5))
        finally:
            p.end()

    def _paint_view(self, ev, p):
        p.fillRect(self.rect(), QColor(DS.BG_PLAYER))
        if not self.has_media:
            p.setPen(QColor(DS.TEXT_SECONDARY))
            p.drawText(self.rect(), Qt.AlignCenter, self.placeholder)
            return
        tr = self.target_rect()
        from . import fx as FX
        fxs = getattr(self, "fx_items", None) or []
        fxa = FX.active(fxs, self.t) if fxs else []
        if getattr(self, "checkerboard", False) and not getattr(self, "_suppress_guides", False):
            p.save()
            p.setClipRect(tr)
            sq = 12.0
            c1, c2 = QColor("#252B33"), QColor("#1A1F26")
            y0 = tr.top()
            row_i = 0
            while y0 < tr.bottom():
                x0 = tr.left()
                col_i = row_i & 1
                while x0 < tr.right():
                    p.fillRect(QRectF(x0, y0, sq, sq), c1 if (col_i & 1) == 0 else c2)
                    x0 += sq
                    col_i += 1
                y0 += sq
                row_i += 1
            p.restore()
        p.save()
        p.setClipRect(tr)
        px_fx = [e for e in fxa if FX.resolve_id(e.get("fx", "")) in FX.OPS.RENDERERS] if fxa else []
        _is_spec = lambda e: FX.resolve_id((e or {}).get("fx", "")).startswith("spec_")
        draw_below_v1 = [e for e in fxa if FX.has_draw(e) and not _is_spec(e) and e.get("vtrack") is not None and int(e.get("vtrack")) < 0] if fxa else []
        draw_at_v1 = [e for e in fxa if FX.has_draw(e) and not _is_spec(e) and e.get("vtrack") is not None and int(e.get("vtrack")) == 0] if fxa else []
        draw_above = [e for e in fxa if FX.has_draw(e) and (_is_spec(e) or e.get("vtrack") is None or int(e.get("vtrack")) >= 1)] if fxa else []
        if draw_below_v1:
            p.save()
            p.translate(tr.topLeft())
            p.scale(tr.width() / self.W, tr.height() / self.H)
            p.setClipRect(QRectF(0, 0, self.W, self.H))
            p.setRenderHint(QPainter.Antialiasing, True)
            FX.draw(p, draw_below_v1, self.t, self.W, self.H)
            p.restore()
        v1_only_fx = [e for e in px_fx if FX.affects_v1(e) and not FX.affects_v2_composite(e)]
        ov_fx = [e for e in px_fx if str(e.get("target_scope") or "all") == "overlays_only"
                 and (e.get("vtrack") is None or int(e.get("vtrack")) >= 1)]
        all_fx = [e for e in px_fx if FX.affects_v1(e) and FX.affects_v2_composite(e)]
        if (v1_only_fx or ov_fx or all_fx) and self.vlayers:
            v1_fx = v1_only_fx
            iw, ih = max(2, int(tr.width())), max(2, int(tr.height()))
            if self.playing and getattr(self, "preview_quality", "auto") != "full":
                cap_side = 854
                if max(iw, ih) > cap_side:
                    sc = cap_side / float(max(iw, ih))
                    iw, ih = max(2, int(iw * sc)), max(2, int(ih * sc))
            scene = QImage(iw, ih, QImage.Format_RGB32)
            qp = QPainter(scene)
            qp.setRenderHint(QPainter.SmoothPixmapTransform, True)
            if self.frame is not None and not self.frame.isNull():
                v1_pic = self._adjusted(self.frame, has_fx=True)
                if v1_fx:
                    v1_pic = self._apply_fx_preview(v1_pic, v1_fx)
                self._draw_pic(qp, QRectF(0, 0, iw, ih), v1_pic, self.zoom, not self.playing, self.mtf)
            else:
                qp.fillRect(0, 0, iw, ih, QColor("#000000"))
            if draw_at_v1:
                qp.save()
                qp.scale(iw / max(1.0, float(self.W)), ih / max(1.0, float(self.H)))
                qp.setClipRect(QRectF(0, 0, self.W, self.H))
                qp.setRenderHint(QPainter.Antialiasing, True)
                FX.draw(qp, draw_at_v1, self.t, self.W, self.H)
                qp.restore()
            if self.overlay_below_fn is not None:
                qp.save()
                qp.scale(iw / max(1.0, float(self.W)), ih / max(1.0, float(self.H)))
                qp.setClipRect(QRectF(0, 0, self.W, self.H))
                self.overlay_below_fn(qp, self.t, self.W, self.H)
                qp.restore()
            for lay in self.vlayers:
                im, st = lay[0], (lay[1] if len(lay) > 1 else None)
                if ov_fx and im is not None and not im.isNull():
                    im = self._apply_fx_preview(im, ov_fx)
                qp.save()
                lay_fit = (st.get("fit") if isinstance(st, dict) else None) or self.fit
                kk = (max if lay_fit == "fill" else min)(iw / max(1, im.width()), ih / max(1, im.height()))
                w_, h_ = im.width() * kk, im.height() * kk
                if lay_fit == "fill":
                    sx, sy = (w_ - iw) / 2 / kk, (h_ - ih) / 2 / kk
                    src = QRectF(sx, sy, iw / kk, ih / kk)
                    w_, h_ = iw, ih
                else:
                    src = QRectF(0, 0, im.width(), im.height())
                if st:
                    qp.translate(iw / 2 + st["x"] * iw, ih / 2 + st["y"] * ih)
                    qp.rotate(st["r"])
                    qp.scale(st["s"] * (-1 if st["fh"] else 1), st["s"] * (-1 if st["fv"] else 1))
                    qp.setOpacity(max(0.0, min(1.0, st["o"])))
                    qp.drawImage(QRectF(-w_ / 2, -h_ / 2, w_, h_), im, src)
                else:
                    qp.drawImage(QRectF(iw / 2 - w_ / 2, ih / 2 - h_ / 2, w_, h_), im, src)
                qp.restore()
            qp.end()
            if all_fx:
                scene = self._apply_fx_preview(scene, all_fx)
            p.drawImage(tr, scene)
        else:
            if fxa:
                dx, dy, sc = FX.view_transform(fxa, self.t, self.W, self.H)
                if dx or dy or sc != 1.0:
                    k0 = tr.width() / self.W
                    p.translate(tr.center().x() + dx * k0, tr.center().y() + dy * k0)
                    p.scale(sc, sc)
                    p.translate(-tr.center().x(), -tr.center().y())
            cur_src = (self.xf[4] if self.xf is not None and len(self.xf) > 4 and self.xf[4] is not None else self.frame)
            if self.xf is not None and cur_src is not None and not cur_src.isNull():
                # a transition from the last picture of the clip before: both drawn as the export draws them
                tid, prog, prev, pzoom = self.xf[:4]
                cfg = self.xf[5] if len(self.xf) > 5 else None
                iw, ih = max(2, int(tr.width())), max(2, int(tr.height()))
                cur = QImage(iw, ih, QImage.Format_RGB32)
                q = QPainter(cur)
                self._draw_pic(q, QRectF(0, 0, iw, ih), self._adjusted(cur_src), self.zoom, True, self.mtf)
                q.end()
                pv = QImage(iw, ih, QImage.Format_RGB32)
                q = QPainter(pv)
                if prev is not None and not prev.isNull():
                    self._draw_pic(q, QRectF(0, 0, iw, ih), prev, pzoom, False)
                else:
                    q.fillRect(0, 0, iw, ih, QColor("#000000"))
                q.end()
                from . import transitions as TR
                TR.paint(p, tr, pv, cur, tid, prog, cfg=cfg)
                if self.flash and self.flash[0]:
                    c = QColor(self.flash[0])
                    c.setAlphaF(max(0.0, min(1.0, self.flash[1])))
                    p.fillRect(tr, c)
            elif self.frame is not None and not self.frame.isNull():
                v1_active_px = [e for e in px_fx if FX.affects_v1(e)]
                pic = self._adjusted(self.frame, has_fx=bool(v1_active_px))
                if v1_active_px:
                    pic = self._apply_fx_preview(pic, v1_active_px)
                self._draw_pic(p, tr, pic, self.zoom, not self.playing, self.mtf)
                if self.flash and self.flash[0]:
                    c = QColor(self.flash[0])
                    c.setAlphaF(max(0.0, min(1.0, self.flash[1])))
                    p.fillRect(tr, c)
            else:
                if self.vlayers:
                    p.fillRect(tr, QColor("#000000"))
                else:
                    g = QLinearGradient(tr.topLeft(), tr.bottomRight())
                    g.setColorAt(0, self.bg.lighter(130))
                    g.setColorAt(1, self.bg)
                    p.fillRect(tr, QBrush(g))
                if self.flash and self.flash[0]:
                    c = QColor(self.flash[0])
                    c.setAlphaF(max(0.0, min(1.0, self.flash[1])))
                    p.fillRect(tr, c)
            if draw_at_v1:
                p.save()
                p.translate(tr.topLeft())
                p.scale(tr.width() / self.W, tr.height() / self.H)
                p.setClipRect(QRectF(0, 0, self.W, self.H))
                p.setRenderHint(QPainter.Antialiasing, True)
                FX.draw(p, draw_at_v1, self.t, self.W, self.H)
                p.restore()
            if self.overlay_below_fn is not None:
                p.save()
                p.translate(tr.topLeft())
                p.scale(tr.width() / self.W, tr.height() / self.H)
                p.setClipRect(QRectF(0, 0, self.W, self.H))
                self.overlay_below_fn(p, self.t, self.W, self.H)
                p.restore()
            for lay in self.vlayers:
                im, st = lay[0], (lay[1] if len(lay) > 1 else None)
                p.save()
                p.setClipRect(tr)
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                lay_fit = (st.get("fit") if isinstance(st, dict) else None) or self.fit
                kk = (max if lay_fit == "fill" else min)(tr.width() / max(1, im.width()), tr.height() / max(1, im.height()))
                w_, h_ = im.width() * kk, im.height() * kk
                if lay_fit == "fill":  # the export crops the layer to the frame before it moves it
                    sx, sy = (w_ - tr.width()) / 2 / kk, (h_ - tr.height()) / 2 / kk
                    src = QRectF(sx, sy, tr.width() / kk, tr.height() / kk)
                    w_, h_ = tr.width(), tr.height()
                else:
                    src = QRectF(0, 0, im.width(), im.height())
                if st:
                    p.translate(tr.center().x() + st["x"] * tr.width(), tr.center().y() + st["y"] * tr.height())
                    p.rotate(st["r"])
                    p.scale(st["s"] * (-1 if st["fh"] else 1), st["s"] * (-1 if st["fv"] else 1))
                    p.setOpacity(max(0.0, min(1.0, st["o"])))
                    msk = st.get("mask")
                    if msk and msk != "none":
                        mp = QPainterPath()
                        if msk == "circle":
                            sd = min(w_, h_)
                            mp.addEllipse(QRectF(-sd / 2, -sd / 2, sd, sd))
                        elif msk == "rounded":
                            rad = min(w_, h_) * 0.16
                            mp.addRoundedRect(QRectF(-w_ / 2, -h_ / 2, w_, h_), rad, rad)
                        elif msk == "split_l":
                            mp.addRect(QRectF(-w_ / 2, -h_ / 2, w_ / 2, h_))
                        elif msk == "split_r":
                            mp.addRect(QRectF(0, -h_ / 2, w_ / 2, h_))
                        if not mp.isEmpty():
                            p.setClipPath(mp, Qt.IntersectClip)
                    p.drawImage(QRectF(-w_ / 2, -h_ / 2, w_, h_), im, src)
                else:
                    p.drawImage(QRectF(tr.center().x() - w_ / 2, tr.center().y() - h_ / 2, w_, h_), im, src)
                p.restore()
        p.restore()
        show_handles = (
            getattr(self, "show_overlays", True)
            and not getattr(self, "_suppress_guides", False)
            and not (self.playing and getattr(self, "clean_playback", True))
        )
        if show_handles:
            self._draw_handles(p, tr)
        if self.overlay_fn is not None:
            p.save()
            p.translate(tr.topLeft())
            p.scale(tr.width() / self.W, tr.height() / self.H)
            p.setClipRect(QRectF(0, 0, self.W, self.H))
            self.overlay_fn(p, self.t, self.W, self.H)
            p.restore()
        if self.st is not None and not self.no_caps:
            i = C.at_time(self.caps, self.t)
            if i >= 0:
                p.save()
                p.translate(tr.topLeft())
                p.scale(tr.width() / self.W, tr.height() / self.H)
                p.setClipRect(QRectF(0, 0, self.W, self.H))
                r = draw_caption(p, self.st, self.caps[i], self.t, self.W, self.H)
                p.restore()
                self.cap_rect = r
                if show_handles and r is not None and (self._drag or self._cap_resize or self.underMouse()):
                    k = tr.width() / self.W
                    sr = QRectF(tr.x() + r.x() * k, tr.y() + r.y() * k, r.width() * k, r.height() * k)
                    box = sr.adjusted(-4, -4, 4, 4)
                    active_cap = bool(self._drag or self._cap_resize)
                    p.setPen(QPen(ACCENT if active_cap else QColor(255, 255, 255, 140), 1.3, Qt.DashLine))
                    p.setBrush(Qt.NoBrush)
                    p.drawRect(box)
                    # 4 corner resize handles so users can resize captions directly with the mouse
                    hs = 8.0
                    p.setPen(QPen(ACCENT, 1.4))
                    p.setBrush(QColor("#FFFFFF"))
                    for pt in (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight()):
                        p.drawRoundedRect(QRectF(pt.x() - hs / 2, pt.y() - hs / 2, hs, hs), 2.0, 2.0)
                    if self._drag and self.snap:
                        p.setPen(QPen(ACCENT, 1, Qt.DotLine))
                        p.drawLine(QPointF(tr.center().x(), tr.top()), QPointF(tr.center().x(), tr.bottom()))
            else:
                self.cap_rect = None
        if draw_above:
            p.save()
            p.translate(tr.topLeft())
            p.scale(tr.width() / self.W, tr.height() / self.H)
            p.setClipRect(QRectF(0, 0, self.W, self.H))
            p.setRenderHint(QPainter.Antialiasing, True)
            FX.draw(p, draw_above, self.t, self.W, self.H)
            p.restore()
        # Interactive bounding box + 4 corner resize handles for active Audio Spectrum on player
        if show_handles:
            sp_item, sp_vrect, _sp_par = self._active_spec_fx()
            sp_selected = bool(sp_item is not None and self.sel_fx_id and str(sp_item.get("id") or "") == str(self.sel_fx_id))
            if sp_item is not None and sp_vrect is not None and (self._spec_drag or sp_selected or self.underMouse()):
                k = tr.width() / max(1.0, float(self.W))
                sbox = QRectF(tr.x() + sp_vrect.x() * k, tr.y() + sp_vrect.y() * k,
                              sp_vrect.width() * k, sp_vrect.height() * k)
                cyan = QColor("#25C7E8")
                p.setPen(QPen(cyan if self._spec_drag else QColor(37, 199, 232, 165), 1.4, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(sbox)
                hs = 8.0
                p.setPen(QPen(cyan, 1.4))
                p.setBrush(QColor("#FFFFFF"))
                for pt in (sbox.topLeft(), sbox.topRight(), sbox.bottomLeft(), sbox.bottomRight()):
                    p.drawRoundedRect(QRectF(pt.x() - hs / 2, pt.y() - hs / 2, hs, hs), 2.0, 2.0)
                if self._spec_drag and self._spec_drag.get("snap_x"):
                    p.setPen(QPen(cyan, 1.0, Qt.DotLine))
                    p.drawLine(QPointF(tr.center().x(), tr.top()), QPointF(tr.center().x(), tr.bottom()))
        if not getattr(self, "_suppress_guides", False) and getattr(self, "show_overlays", True):
            if getattr(self, "grid_guides", False):
                p.save()
                p.setClipRect(tr)
                p.setPen(QPen(QColor(255, 255, 255, 75), 1.0, Qt.SolidLine))
                for frac in (1.0 / 3.0, 2.0 / 3.0):
                    gx = tr.left() + tr.width() * frac
                    gy = tr.top() + tr.height() * frac
                    p.drawLine(QPointF(gx, tr.top()), QPointF(gx, tr.bottom()))
                    p.drawLine(QPointF(tr.left(), gy), QPointF(tr.right(), gy))
                p.restore()
            if getattr(self, "center_guides", False):
                p.save()
                p.setClipRect(tr)
                p.setPen(QPen(QColor(32, 217, 91, 165), 1.0, Qt.DashLine))
                cx, cy = tr.center().x(), tr.center().y()
                p.drawLine(QPointF(cx, tr.top()), QPointF(cx, tr.bottom()))
                p.drawLine(QPointF(tr.left(), cy), QPointF(tr.right(), cy))
                p.setBrush(QColor(32, 217, 91, 200))
                p.drawEllipse(QPointF(cx, cy), 3.0, 3.0)
                p.restore()
        if not getattr(self, "_suppress_guides", False) and getattr(self, "show_overlays", True) and getattr(self, "safe_zone", False):
            p.save()
            p.setClipRect(tr)
            vertical = self.H > self.W
            top_m = tr.height() * (0.12 if vertical else 0.06)
            bot_m = tr.height() * (0.22 if vertical else 0.08)
            right_m = tr.width() * (0.14 if vertical else 0.06)
            left_m = tr.width() * 0.06
            safe = QRectF(tr.left() + left_m, tr.top() + top_m,
                          max(10.0, tr.width() - left_m - right_m),
                          max(10.0, tr.height() - top_m - bot_m))
            p.setPen(QPen(QColor(0, 229, 255, 175), 1.2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(safe)
            p.fillRect(QRectF(tr.left(), tr.top(), tr.width(), top_m), QColor(0, 0, 0, 55))
            p.fillRect(QRectF(tr.left(), safe.bottom(), tr.width(), tr.bottom() - safe.bottom()), QColor(0, 0, 0, 55))
            f = p.font()
            f.setPixelSize(10)
            p.setFont(f)
            p.setPen(QColor(0, 229, 255, 220))
            p.drawText(safe.adjusted(6, 4, -4, -4), Qt.AlignLeft | Qt.AlignTop,
                       "9:16 Safe Zone" if vertical else "Title Safe Zone")
            p.restore()


    # ------------------------------------------------------------------ handles of the selected layer
    def _layer_geom(self):
        """(centre, half width, half height, angle in degrees, state) of the selected layer in widget pixels."""
        if not (0 <= self.sel_layer < len(self.vlayers)):
            return None
        im, st = self.vlayers[self.sel_layer][0], self.vlayers[self.sel_layer][1]
        if not st:
            return None
        tr = self.target_rect()
        kk = (max if self.fit == "fill" else min)(tr.width() / max(1, im.width()), tr.height() / max(1, im.height()))
        w_, h_ = (tr.width(), tr.height()) if self.fit == "fill" else (im.width() * kk, im.height() * kk)
        c = QPointF(tr.center().x() + st["x"] * tr.width(), tr.center().y() + st["y"] * tr.height())
        return c, w_ * abs(st["s"]) / 2, h_ * abs(st["s"]) / 2, st["r"], st

    def _rot(self, c, dx, dy, ang):
        import math
        a = math.radians(ang)
        return QPointF(c.x() + dx * math.cos(a) - dy * math.sin(a), c.y() + dx * math.sin(a) + dy * math.cos(a))

    def _draw_handles(self, p, tr):
        g = self._layer_geom()
        if g is None:
            return
        c, hw, hh, ang, st = g
        from PySide6.QtGui import QPolygonF
        pts = [self._rot(c, sx * hw, sy * hh, ang) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(ACCENT, 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(QPolygonF(pts))
        top = self._rot(c, 0, -hh, ang)
        knob = self._rot(c, 0, -hh - 22, ang)
        p.drawLine(top, knob)
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(QColor("#111"), 1))
        for q in pts:
            p.drawRect(QRectF(q.x() - 5, q.y() - 5, 10, 10))
        p.setBrush(ACCENT)
        p.drawEllipse(knob, 6, 6)
        if self._lg is not None:  # size and angle while dragging, like "69% · 0°"
            txt = "%d%% · %d°" % (round(st["s"] * 100), round(st["r"]))
            f = p.font()
            f.setPixelSize(12)
            p.setFont(f)
            bw = p.fontMetrics().horizontalAdvance(txt) + 14
            bot = self._rot(c, 0, hh + 20, ang)
            r = QRectF(bot.x() - bw / 2, bot.y() - 10, bw, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(ACCENT)
            p.drawRoundedRect(r, 6, 6)
            p.setPen(QColor("#0d0d0d"))
            p.drawText(r, Qt.AlignCenter, txt)
        p.restore()

    def _layer_hit(self, pos):
        """The top video-track layer under pos (-1 = none)."""
        import math
        keep = self.sel_layer
        try:
            for n in range(len(self.vlayers) - 1, -1, -1):
                self.sel_layer = n
                g = self._layer_geom()
                if g is None:
                    continue
                c, hw, hh, ang, st = g
                a = math.radians(-ang)
                dx, dy = pos.x() - c.x(), pos.y() - c.y()
                if abs(dx * math.cos(a) - dy * math.sin(a)) <= hw and abs(dx * math.sin(a) + dy * math.cos(a)) <= hh:
                    return n
            return -1
        finally:
            self.sel_layer = keep

    def _handle_at(self, pos):
        import math
        g = self._layer_geom()
        if g is None:
            return None
        c, hw, hh, ang, st = g
        knob = self._rot(c, 0, -hh - 22, ang)
        if math.hypot(pos.x() - knob.x(), pos.y() - knob.y()) <= 10:
            return "rot"
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            q = self._rot(c, sx * hw, sy * hh, ang)
            if math.hypot(pos.x() - q.x(), pos.y() - q.y()) <= 9:
                return "size"
        # inside the turned box?
        a = math.radians(-ang)
        dx, dy = pos.x() - c.x(), pos.y() - c.y()
        lx, ly = dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a)
        if abs(lx) <= hw and abs(ly) <= hh:
            return "move"
        return None

    def _handle_press(self, pos):
        import math
        mode = self._handle_at(pos)
        if mode is None:
            return False
        c, hw, hh, ang, st = self._layer_geom()
        self._lg = dict(mode=mode, p0=pos, c0=c, st0=dict(st), d0=max(4.0, math.hypot(pos.x() - c.x(), pos.y() - c.y())),
                        a0=math.degrees(math.atan2(pos.y() - c.y(), pos.x() - c.x())))
        self.layer_edit.emit("start", {})
        return True

    def _handle_move(self, pos):
        import math
        g = self._lg
        tr = self.target_rect()
        st0, c0 = g["st0"], g["c0"]
        out = {}
        if g["mode"] == "move":
            out["dx"] = (pos.x() - g["p0"].x()) / max(1.0, tr.width())
            out["dy"] = (pos.y() - g["p0"].y()) / max(1.0, tr.height())
        elif g["mode"] == "size":
            d = math.hypot(pos.x() - c0.x(), pos.y() - c0.y())
            out["ks"] = d / g["d0"]
        else:
            a = math.degrees(math.atan2(pos.y() - c0.y(), pos.x() - c0.x()))
            out["dr"] = a - g["a0"]
        self.layer_edit.emit("move", out)

    def _to_video(self, pos):
        tr = self.target_rect()
        k = self.W / max(1.0, tr.width())
        return QPointF((pos.x() - tr.x()) * k, (pos.y() - tr.y()) * k)

    def _active_spec_fx(self):
        """Return (fx_item, video_rect, params) for the top active Audio Spectrum effect at self.t."""
        fxs = getattr(self, "fx_items", None) or []
        if not fxs:
            return None, None, None
        from . import fx as FX
        act = [e for e in FX.active(fxs, self.t) if FX.resolve_id(e.get("fx", "")).startswith("spec_")]
        if not act:
            return None, None, None
        e = act[-1]
        fid = FX.resolve_id(e.get("fx", ""))
        par = FX.resolve_params(e)
        def_y = 0.72 if fid.startswith("spec_classic") or fid in (
            "spec_vert_eq", "spec_mirrored", "spec_minimal_eq", "spec_glow_eq", "spec_neon_bars", "spec_retro"
        ) else 0.50
        cx = float(par.get("pos_x", 0.50)) * self.W
        cy = float(par.get("pos_y", def_y)) * self.H
        vw = max(40.0, float(par.get("width", 0.75)) * self.W)
        vh = max(30.0, float(par.get("height", 0.35)) * self.H)
        return e, QRectF(cx - vw / 2.0, cy - vh / 2.0, vw, vh), par

    def _spec_screen_box(self):
        e, vr, par = self._active_spec_fx()
        if e is None or vr is None:
            return None, None, None, None
        tr = self.target_rect()
        k = tr.width() / max(1.0, float(self.W))
        sbox = QRectF(tr.x() + vr.x() * k, tr.y() + vr.y() * k, vr.width() * k, vr.height() * k)
        return e, vr, par, sbox

    def _spec_corner_at(self, pos):
        e, vr, par, sbox = self._spec_screen_box()
        if sbox is None:
            return -1, None, None, None
        for idx, pt in enumerate((sbox.topLeft(), sbox.topRight(), sbox.bottomLeft(), sbox.bottomRight())):
            if abs(pos.x() - pt.x()) <= 10.0 and abs(pos.y() - pt.y()) <= 10.0:
                return idx, e, vr, par
        return -1, e, vr, par

    def _on_spec(self, pos):
        corner, e, vr, _par = self._spec_corner_at(pos)
        if e is None or vr is None:
            return False
        if corner >= 0:
            return True
        return vr.adjusted(-8, -8, 8, 8).contains(self._to_video(pos))

    def _cap_screen_box(self):
        if self.cap_rect is None:
            return None
        tr = self.target_rect()
        k = tr.width() / max(1.0, float(self.W))
        r = self.cap_rect
        sr = QRectF(tr.x() + r.x() * k, tr.y() + r.y() * k, r.width() * k, r.height() * k)
        return sr.adjusted(-4, -4, 4, 4)

    def _cap_corner_at(self, pos):
        """Return corner index 0..3 (TL, TR, BL, BR) if pos is over a caption resize handle, else -1."""
        box = self._cap_screen_box()
        if box is None:
            return -1
        for idx, pt in enumerate((box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight())):
            if abs(pos.x() - pt.x()) <= 10.0 and abs(pos.y() - pt.y()) <= 10.0:
                return idx
        return -1

    def _on_caption(self, pos):
        if self.cap_rect is None:
            return False
        if self._cap_corner_at(pos) >= 0:
            return True
        return self.cap_rect.adjusted(-15, -15, 15, 15).contains(self._to_video(pos))

    def cancel_drag(self):
        """Cancel any active Player drag without modifying the project or pushing an undo entry."""
        if self._spec_drag is not None:
            sd = self._spec_drag
            self._spec_drag = None
            orig = sd.get("orig_params") or {}
            par = sd["fx"].setdefault("params", {})
            for k, v in orig.items():
                par[k] = v
            self.spec_edited.emit(str(sd["fx"].get("id") or ""), dict(orig), False)
        if self._cap_resize is not None:
            orig_sc, free = self._cap_resize[3], self._cap_resize[4]
            self._cap_resize = None
            if free is not None:
                self.cap_stretch = (free[2], free[3])
                self.stretched.emit(free[2], free[3])
            else:
                self.cap_scale = orig_sc
                self.scaled.emit(orig_sc)
        if self._drag is not None:
            self._drag = None
            self.snap = False
        if self._ldrag is not None:
            self._ldrag = None
        if self._lg is not None:
            self._lg = None
        self.drag_state = "EFFECT_SELECTED" if self.sel_fx_id else ("CLIP_SELECTED" if self.sel_layer >= 0 else "IDLE")
        self.setCursor(Qt.ArrowCursor)
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.drag_state not in ("IDLE", "CLIP_SELECTED", "EFFECT_SELECTED", "OVERLAY_SELECTED"):
            self.cancel_drag()
            e.accept()
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if not self.has_media:
            self.empty_clicked.emit()
            return
        pos = e.position()

        # PRIORITY 1 (Topmost): Active Spatial Effect / Audio Spectrum handles & body
        sc_idx, sp_e, sp_vr, sp_par = self._spec_corner_at(pos)
        if sp_e is not None and sp_vr is not None:
            v = self._to_video(pos)
            orig_p = {
                "pos_x": round(sp_vr.center().x() / max(1.0, float(self.W)), 4),
                "pos_y": round(sp_vr.center().y() / max(1.0, float(self.H)), 4),
                "width": round(sp_vr.width() / max(1.0, float(self.W)), 4),
                "height": round(sp_vr.height() / max(1.0, float(self.H)), 4),
            }
            if sc_idx >= 0:
                self.sel_fx_id = str(sp_e.get("id") or "")
                self.sel_layer = -1
                self.spec_selected.emit(self.sel_fx_id)
                self._spec_drag = {
                    "mode": "resize", "corner": sc_idx, "fx": sp_e,
                    "cx": sp_vr.center().x(), "cy": sp_vr.center().y(),
                    "w0": sp_vr.width(), "h0": sp_vr.height(),
                    "orig_params": dict(orig_p), **orig_p,
                }
                self.drag_state = "RESIZE_HANDLE_DRAGGING"
                self.setCursor(Qt.SizeFDiagCursor if sc_idx in (0, 3) else Qt.SizeBDiagCursor)
                self.update()
                return
            if sp_vr.adjusted(-8, -8, 8, 8).contains(v):
                self.sel_fx_id = str(sp_e.get("id") or "")
                self.sel_layer = -1
                self.spec_selected.emit(self.sel_fx_id)
                self._spec_drag = {
                    "mode": "move", "fx": sp_e,
                    "ox": v.x() - sp_vr.center().x(), "oy": v.y() - sp_vr.center().y(),
                    "orig_params": dict(orig_p), **orig_p,
                }
                self.drag_state = "EFFECT_DRAGGING"
                self.setCursor(Qt.ClosedHandCursor)
                self.update()
                return

        # PRIORITY 2: Caption corner resize handles & caption body
        if self._cap_corner_at(pos) >= 0:
            corner = self._cap_corner_at(pos)
            v = self._to_video(pos)
            c = self.cap_rect.center()
            dist0 = max(12.0, ((v.x() - c.x()) ** 2 + (v.y() - c.y()) ** 2) ** 0.5)
            free = None
            if not getattr(self, "cap_uniform", True):  # Uniform scale off: width and height follow the mouse apart
                kx0, ky0 = getattr(self, "cap_stretch", (1.0, 1.0)) or (1.0, 1.0)
                free = (max(6.0, abs(v.x() - c.x())), max(6.0, abs(v.y() - c.y())), float(kx0), float(ky0))
            self._cap_resize = (corner, c, dist0, float(getattr(self, "cap_scale", 1.0) or 1.0), free)
            self.drag_state = "RESIZE_HANDLE_DRAGGING"
            self.setCursor(Qt.SizeFDiagCursor if corner in (0, 3) else Qt.SizeBDiagCursor)
            self.update()
            return
        if self._on_caption(pos):
            v = self._to_video(pos)
            c = self.cap_rect.center()
            self._drag = (v.x() - c.x(), v.y() - c.y())
            self.drag_state = "OVERLAY_DRAGGING"
            self.setCursor(Qt.ClosedHandCursor)
            self.update()
            return

        # PRIORITY 3: Stickers & Text Overlays
        if self.layer_drag is not None:
            off = self.layer_drag("press", self._to_video(pos), None)
            if off is not None:
                self._ldrag = off
                self.drag_state = "OVERLAY_DRAGGING"
                self.setCursor(Qt.ClosedHandCursor)
                return

        # PRIORITY 4: Guard — when a non-spatial effect (e.g. Video Blur) is actively selected,
        # never interpret a stray click/drag on the player as moving the underlying B-Roll clip.
        if self.sel_fx_id:
            self.drag_state = "EFFECT_SELECTED"
            self.update()
            return

        # PRIORITY 5 (Lowest): Underlying Video / B-Roll clip transform handles & selection
        if self._handle_press(pos):
            self.drag_state = "TRANSFORM_HANDLE_DRAGGING" if (self._lg and self._lg.get("mode") != "move") else "CLIP_DRAGGING"
            self.update()
            return
        n = self._layer_hit(pos)
        if n >= 0 and n != self.sel_layer:
            self.layer_pick.emit(n)
            self.drag_state = "CLIP_SELECTED"
            if n == self.sel_layer and self._handle_press(pos):
                self.drag_state = "CLIP_DRAGGING"
                self.update()
            return

    def mouseMoveEvent(self, e):
        if self._lg is not None:
            self._handle_move(e.position())
            return
        if self._ldrag is not None:
            self.layer_drag("move", self._to_video(e.position()), self._ldrag)
            return
        if self._spec_drag is not None:
            sd = self._spec_drag
            v = self._to_video(e.position())
            if sd["mode"] == "move":
                nx = (v.x() - sd["ox"]) / max(1.0, float(self.W))
                ny = (v.y() - sd["oy"]) / max(1.0, float(self.H))
                sd["snap_x"] = abs(nx - 0.5) < 0.015
                if sd["snap_x"]:
                    nx = 0.5
                sd["pos_x"] = round(max(0.02, min(0.98, nx)), 4)
                sd["pos_y"] = round(max(0.02, min(0.98, ny)), 4)
            else:
                nw = max(0.10, min(1.0, (abs(v.x() - sd["cx"]) * 2.0) / max(1.0, float(self.W))))
                nh = max(0.08, min(1.0, (abs(v.y() - sd["cy"]) * 2.0) / max(1.0, float(self.H))))
                sd["width"] = round(nw, 4)
                sd["height"] = round(nh, 4)
            par = sd["fx"].setdefault("params", {})
            par["pos_x"], par["pos_y"] = sd["pos_x"], sd["pos_y"]
            par["width"], par["height"] = sd["width"], sd["height"]
            self.spec_edited.emit(str(sd["fx"].get("id") or ""), {
                "pos_x": sd["pos_x"], "pos_y": sd["pos_y"],
                "width": sd["width"], "height": sd["height"],
            }, False)
            self.update()
            return
        if self._cap_resize is not None:
            corner, c, dist0, orig_sc, free = self._cap_resize
            v = self._to_video(e.position())
            if free is not None:
                dx0, dy0, kx0, ky0 = free
                kx = max(0.3, min(3.0, kx0 * max(3.0, abs(v.x() - c.x())) / dx0))
                ky = max(0.3, min(3.0, ky0 * max(3.0, abs(v.y() - c.y())) / dy0))
                self.cap_stretch = (kx, ky)
                self.stretched.emit(kx, ky)
                return
            dist1 = max(6.0, ((v.x() - c.x()) ** 2 + (v.y() - c.y()) ** 2) ** 0.5)
            new_sc = max(0.35, min(3.0, orig_sc * (dist1 / dist0)))
            self.cap_scale = new_sc
            self.scaled.emit(new_sc)
            return
        if self._drag:
            v = self._to_video(e.position())
            fx = (v.x() - self._drag[0]) / self.W
            fy = (v.y() - self._drag[1]) / self.H
            self.snap = abs(fx - 0.5) < 0.015
            if self.snap:
                fx = 0.5
            self.moved.emit(max(0.0, min(1.0, fx)), max(0.0, min(1.0, fy)))
        else:
            pos = e.position()
            sc_idx, _se, _svr, _sp = self._spec_corner_at(pos)
            if sc_idx >= 0:
                self.setCursor(Qt.SizeFDiagCursor if sc_idx in (0, 3) else Qt.SizeBDiagCursor)
            elif self._on_spec(pos):
                self.setCursor(Qt.OpenHandCursor)
            elif self._cap_corner_at(pos) >= 0:
                cc = self._cap_corner_at(pos)
                self.setCursor(Qt.SizeFDiagCursor if cc in (0, 3) else Qt.SizeBDiagCursor)
            elif self._on_caption(pos):
                self.setCursor(Qt.OpenHandCursor)
            elif not self.sel_fx_id:
                hd = self._handle_at(pos)
                if hd is not None:
                    self.setCursor({"move": Qt.SizeAllCursor, "size": Qt.SizeFDiagCursor}.get(hd, Qt.CrossCursor))
                else:
                    self.setCursor(Qt.ArrowCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, e):
        if self._spec_drag is not None:
            sd = self._spec_drag
            self._spec_drag = None
            self.drag_state = "EFFECT_SELECTED"
            self.setCursor(Qt.ArrowCursor)
            self.spec_edited.emit(str(sd["fx"].get("id") or ""), {
                "pos_x": sd["pos_x"], "pos_y": sd["pos_y"],
                "width": sd["width"], "height": sd["height"],
            }, True)
            self.update()
            return
        if self._lg is not None:
            self._lg = None
            self.drag_state = "CLIP_SELECTED"
            self.layer_edit.emit("done", {})
            self.update()
            return
        if self._ldrag is not None:
            self.layer_drag("done", self._to_video(e.position()), self._ldrag)
            self._ldrag = None
            self.drag_state = "IDLE"
            self.setCursor(Qt.ArrowCursor)
            return
        if self._cap_resize is not None:
            self._cap_resize = None
            self.drag_state = "IDLE"
            self.setCursor(Qt.ArrowCursor)
            self.move_done.emit()
            self.update()
            return
        if self._drag:
            self._drag = None
            self.snap = False
            self.drag_state = "IDLE"
            self.setCursor(Qt.OpenHandCursor)
            self.move_done.emit()
            self.update()

    def leaveEvent(self, e):
        self.update()


def base_scale(frame, params):
    """The player's frame shrunk for the view (quarter / half preview, then the view size): pure, any thread."""
    pq, half, playing, lim = params
    if frame is None or frame.isNull():
        return frame
    if pq == "quarter" and frame.width() > 320:
        frame = frame.scaled(max(160, frame.width() // 4), max(90, frame.height() // 4),
                             Qt.IgnoreAspectRatio, Qt.FastTransformation)
    elif (pq == "half" or half or (pq == "auto" and playing and frame.width() > 960)) and frame.width() > 640:
        frame = frame.scaled(frame.width() // 2, frame.height() // 2, Qt.IgnoreAspectRatio, Qt.FastTransformation)
    if max(frame.width(), frame.height()) > lim * 1.15:
        mode = Qt.FastTransformation if pq == "quarter" else Qt.SmoothTransformation
        frame = frame.scaled(lim, lim, Qt.KeepAspectRatio, mode)
    return frame


def main_sig(c, playing):
    """What the main-track clip's look depends on (to know whether a frame coloured on a worker still fits)."""
    if c is None:
        return None
    from . import sequence as _Q
    return (id(c), repr(sorted((c.get("adj") or {}).items())), bool(c.get("enh")),
            repr([(e.get("id"), e.get("fx"), e.get("amt"), e.get("enabled")) for e in (c.get("fx") or [])]),
            repr(_Q.crop_of(c)), bool(_Q.reframe_of(c)), _Q.rot_of(c), bool(c.get("fh")), bool(playing))


def main_process(frame, c, src_t, playing):
    """tf (crop / reframe / turn / mirror) -> clip effects -> colour of the main-track picture: what _adjusted does
    after shrinking, as a pure function for the worker threads."""
    if frame is None or frame.isNull() or c is None:
        return frame
    frame = tf_image(frame, c, None, src_t)
    if c.get("fx"):
        from . import fx as FX
        frame = FX.clip_frame_image(frame, c["fx"], float(src_t or 0.0), max_h=360 if playing else 540)
    from . import motion as M
    if M.adj_active(c):
        frame = M.adjust_image(frame, c)
    return frame


def tf_image(img, c, cache=None, src_t=None):
    """A picture with the clip's crop (or auto reframe box at src_t), 90° rotation and mirror (what the export does
    with src_tf)."""
    from . import sequence as _Q
    cr, r, fh = _Q.crop_of(c), _Q.rot_of(c), bool(c.get("fh"))
    if _Q.reframe_of(c):
        cr = _Q.reframe_at(c, src_t if src_t is not None else c.get("in", 0.0))
    if not cr and not r and not fh:
        return img
    key = (img.cacheKey(), tuple(round(v, 4) for v in (cr or ())), r, fh)
    if cache is not None and cache.get("k") == key:
        return cache["v"]
    out = img
    if cr:
        x, y, w, h = cr
        out = out.copy(int(x * img.width()), int(y * img.height()), max(2, int(w * img.width())),
                       max(2, int(h * img.height())))
    if r:
        from PySide6.QtGui import QTransform
        out = out.transformed(QTransform().rotate(r))
    if fh:
        out = out.mirrored(True, False)
    if cache is not None:
        cache.clear()
        cache.update(k=key, v=out)
    return out


def template_thumb(tpl, opts, w=150, h=96, fav=False, dpr=1.0, at=None):
    """Small preview card for the template grid (CapCut-like). at = the moment of the sample caption to draw
    (seconds; the grid plays the "Animated" templates on hover with it)."""
    W, H = 640, 410
    img = QImage(int(w * dpr), int(h * dpr), QImage.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(QColor("#2a2a2a"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QColor("#3a3f47"))
    g.setColorAt(1, QColor("#22252b"))
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), 8, 8)
    p.fillPath(path, QBrush(g))
    if str(tpl.get("id") or "").startswith("fx_"):
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0.0, QColor("#090B10"))
        g.setColorAt(1.0, QColor("#121620"))
        p.fillPath(path, QBrush(g))
        sample = tpl.get("sample") or tpl.get("name") or "Caption FX"
        toks = sample.split()
        words = [{"t": x, "s": i * 0.5, "e": i * 0.5 + 0.5} for i, x in enumerate(toks)]
        cap = {"s": 0.0, "e": len(words) * 0.5 + 1, "words": words}
        st = resolve(tpl, dict(opts, pos="middle", y_off=0.0, scale=1.0))
        st["size"] = st["size"] * 2.15
        p.save()
        p.scale(w / W, h / H)
        draw_caption(p, st, cap, (0.35 if len(words) == 1 else 0.75) if at is None else at, W, H)
        p.restore()
    else:
        sample = tpl.get("sample") or "The quick brown fox"
        toks = sample.split()
        words = [{"t": x, "s": i * 0.5, "e": i * 0.5 + 0.5} for i, x in enumerate(toks)]
        cap = {"s": 0.0, "e": len(words) * 0.5 + 1, "words": words}
        st = resolve(tpl, dict(opts, pos="middle", y_off=0.0, scale=1.0))
        st["size"] = st["size"] * (2.6 if st["mode"] == "single" else 2.0)
        if tpl.get("pos") == "middle" and st["mode"] != "single":
            st["size"] *= 0.9
        p.save()
        p.scale(w / W, h / H)
        t = 0.75 + (0.6 if st["mode"] == "karaoke" else 0.0)
        if st["mode"] == "reveal":
            t = 1.25
        t += 0.3
        if "Animated" in (tpl.get("cats") or ()):
            t = len(words) * 0.5 + 0.25  # every word in and settled, before the caption leaves
        draw_caption(p, st, cap, t if at is None else at, W, H)
        p.restore()
    # Subtle capability indicator pill (bottom-left) from template metadata
    from .templates import template_badges
    badges = template_badges(tpl)
    if badges:
        btxt = badges[0]
        bf = QFont()
        bf.setPixelSize(8)
        bf.setBold(True)
        p.setFont(bf)
        bw = min(w - 14, QFontMetricsF(bf).horizontalAdvance(btxt) + 10)
        br = QRectF(5, h - 17, bw, 13)
        is_em = "Emoji" in btxt
        is_wh = "Word" in btxt or "Kinetic" in btxt or btxt == "Animated"
        p.setPen(QPen(QColor("#3BA166" if is_em else ("#12DCEB" if is_wh else "#475569")), 0.8))
        p.setBrush(QColor(8, 22, 16, 210) if is_em else (QColor(8, 24, 32, 210) if is_wh else QColor(18, 22, 28, 200)))
        p.drawRoundedRect(br, 4.0, 4.0)
        p.setPen(QColor("#5DC387" if is_em else ("#67e8f9" if is_wh else "#cbd5e1")))
        p.drawText(br, Qt.AlignCenter, btxt)
    if fav:
        p.setPen(QColor("#FFD54A"))
        f = QFont()
        f.setPixelSize(14)
        p.setFont(f)
        p.drawText(QRectF(w - 22, 4, 18, 18), Qt.AlignCenter, "★")
    p.end()
    return QPixmap.fromImage(img)


def Q_blank(d):
    from . import sequence
    return sequence.make_blank(d)


def Q_place(clips, c, t0):
    from . import sequence
    return sequence.place(clips, c, t0)


def Q_dur(c):
    return max(0.0, (c["out"] - c["in"]) / float(c.get("speed") or 1.0))


def Q_speed(c):
    return float(c.get("speed") or 1.0)



class ResizeRelay(QObject):
    """Calls `fn` whenever the watched widget is resized (used to keep the timeline as wide as its view)."""

    def __init__(self, watched, fn):
        super().__init__(watched)
        self._fn = fn
        watched.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Resize:
            self._fn()
        return False

class Timeline(QWidget):
    """CapCut-like timeline: ruler, captions track, main video track (clips back to back), its linked audio
    (waveform + volume line) and an extra audio track (voice-over / music, free position).
    Captions: drag to move, edges to retime, double-click to edit. Clips: click to select, drag to reorder,
    drag edges to trim. Drop files from Explorer onto the video or audio track."""
    seek = Signal(float)
    selected = Signal(int)
    edited = Signal()          # caption timing changed (after drag)
    about_to_edit = Signal()   # before a drag changes anything (undo snapshot)
    edit_text = Signal(int)
    clip_selected = Signal(str, int)   # "v" main track / "a" audio track, index (-1 = none)
    clips_about = Signal()             # before a clip drag changes anything
    clips_edited = Signal()            # after a clip drag
    files_dropped = Signal(list, str, float)  # paths, "v" / "a", time
    drop_refused = Signal(list)  # a drop with no file on this PC in it (a web link, a file inside a zip...)
    trans_clicked = Signal(int)        # click on a transition badge: the clip whose start is that cut
    trans_obj_clicked = Signal(str, int)  # ("v"|"a", idx) click on V1 or V2+ overlay transition badge
    trans_dropped = Signal(int, str)   # drop a transition from library onto cut index `i`, tid
    trans_obj_dropped = Signal(str, int, str)  # ("v"|"a", idx, tid) drop onto V1 or V2+ overlay cut
    fx_dropped = Signal(str, float, float)  # drop an effect from library onto adjustment lane (fid, start, dur)
    fx_clip_dropped = Signal(str, str, int)  # drop an effect directly onto a specific clip (fid, kind, idx)
    text_dropped = Signal(str, float)
    sticker_dropped = Signal(str, float)
    items_about = Signal()             # before an effect / text / sticker bar is dragged (undo snapshot)
    items_edited = Signal()            # after it
    item_picked = Signal(str, str)     # "fx" / "layer", its id
    context = Signal(str, int, float, object)  # right click: "c" caption / "v" clip / "a" audio clip / "m" several marked / "", index, time, global pos
    multi_selected = Signal(int)       # how many items are marked (box drag / Ctrl+A / Ctrl+click), 0 = none
    blade = Signal(str, int, float)    # blade mode click: "c" / "v" / "a", index, time (split it there)
    hover_preview = Signal(float)      # preview axis: time under the mouse (-1 = the mouse left: back to the playhead)
    zoomed = Signal(float)             # Ctrl + wheel zoomed the timeline (pixels per second)
    range_changed = Signal()           # In / Out points changed
    dup_made = Signal()                # Alt + drag made a copy
    markers_about = Signal()           # before a timeline marker is dragged (undo snapshot)
    markers_changed = Signal()         # after it
    marker_edit = Signal(int)          # double click on a timeline marker
    open_compound = Signal(str, int)   # double click on a compound clip: open it in its own tab
    word_extracted = Signal(int, int, int)  # (cap_idx, word_idx, target_lane) extracted to independent layer
    brain_mark_clicked = Signal(str, int, str)  # AI Brain mark: suggestion id, place in its list (-1 = none), "go"/"cut"

    RULER = 24
    CAP_Y, CAP_H = 28, 36
    VID_Y, VID_H = 70, 50
    AUD_Y, AUD_H = 122, 34
    EXT_Y, EXT_H = 162, 34
    SFX_Y, SFX_H = 200, 24   # sound effects: their own thin row under the audio track
    OV_H = 48                # a video track above the main track
    NEW_H = 24               # the empty row on top that starts a new track
    ITEMS_Y, ITEM_H = 28, 20  # effects, texts and stickers: bars on their own lanes under the ruler
    LABEL_W = 0
    # CapCut-inspired refined track palette: cohesive obsidian-balanced saturation
    COL_MAIN = DS.TL_VIDEO
    COL_AUD = DS.TL_AUDIO
    TRACK_COLS = ["#2B6CB0", "#7C3AED", "#B45309", "#0F766E", "#BE185D", "#4D7C0F", "#0369A1"]

    def __init__(self, parent=None):
        super().__init__(parent)
        if hasattr(self, "setUpdateBehavior") and hasattr(_VideoViewBase, "NoPartialUpdate"):
            try:
                self.setUpdateBehavior(_VideoViewBase.NoPartialUpdate)
            except Exception:
                pass
        self.setLayoutDirection(Qt.LeftToRight)
        self.caps = []
        self.clips = []
        self.aclips = []
        self.duration = 0.0
        self.pps = 80.0
        self.t = 0.0
        self.sel = -1
        self.csel = ("", -1)
        self.waves = {}      # src -> (env, rate)
        self.thumbs = {}     # (src, rounded in) -> QImage (bounded LRU)
        from collections import OrderedDict as _OD
        self.strip = _OD()   # filmstrip frames (src, source time) -> QImage, newest last (bounded)
        self.want_strip = None  # fn(src, t, key): the window loads that frame in the background
        self._strip_seen = set()  # keys on screen at the last paint (a stale request is skipped)
        self.strip_fail = set()   # frames that could not be read (not asked for again)
        self._wave_cache = {}  # bounded waveform QLineF geometry cache
        self.show_waveform = True
        self.drag = None
        self.cdrag = None
        self.drop_hint = None
        self.scrub = False
        self.placeholder = ""
        self.new_track_text = ""
        self.tsel = -1           # the selected transition (index of the clip it starts)
        self.flags = {}          # track switches {key: {"lock", "hide", "mute", "h" height, "wave" size}} (the window's dict)
        self.snap = True         # the main track magnet (P): no gaps on the main track
        self.snapping = True     # auto snapping (N): dragged edges / playhead stick to edges, markers, In / Out
        self.mode = "select"     # cursor: "select" (A) / "blade" (B) / "left" ([) / "right" (])
        self.preview_axis = False  # (S) the mouse over a clip shows that frame in the player
        self.hover_t = None
        self.blade_x = None
        self.in_t = None         # In / Out points (I / O): loop playback and export of that range
        self.out_t = None
        self.fps = 30.0
        self.adrag = None        # dragging a volume line / fade dot / keyframe diamond
        self.markers = []        # timeline markers [{"t", "d" (0 = a point), "name", "color"}] (the window's list)
        self.mk_sel = None       # index of the selected timeline marker
        self.mkdrag = None
        self.brain_marks = []    # coloured marks for what the AI Brain noticed (acs/brain/marks.py)
        self._bm_hits = []       # [(rect, id, item, "go" / "cut")] of the drawn mark tags
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.ntracks = 0
        self.fx = []
        self.layers = []
        self.idrag = None
        self.isel = None
        self.lanes = {}
        self.nlanes = 0
        self.below_lanes = {}
        self.nbelow_lanes = 0
        self.BELOW_ITEMS_Y = self.CAP_Y + self.CAP_H + 4
        self._pin_item_id = None
        self.msel = set()        # marked items: ("v" / "a" / "c", id(obj)) - several at once (CapCut-like)
        self.band = None         # the selection box being dragged on an empty spot: [x0, y0, x1, y1]
        self.band_base = set()
        self.relayout()
        self.setFocusPolicy(Qt.ClickFocus)
        self._resize()

    def th(self, key, default):
        """A track's height (dragged on its header divider), else the default."""
        try:
            return int((self.flags.get(key) or {}).get("h") or default)
        except (TypeError, ValueError):
            return default

    def wave_k(self, key):
        if not getattr(self, "show_waveform", True):
            return 0.0
        return float((self.flags.get(key) or {}).get("wave") or 1.0)

    def relayout(self):
        """Rows from the top: captions, video tracks (highest first, plus one empty row to start a new track),
        main video, its audio, the audio track, sound effects. Each track can have its own height."""
        n = max(
            [int(a["vt"]) for a in self.aclips if a.get("vt")]
            + [int(it["vtrack"]) for _k, it in self.items() if it.get("vtrack") is not None and int(it["vtrack"]) >= 1]
            + [int(c["vtrack"]) for c in self.caps if c.get("vtrack") is not None and int(c["vtrack"]) >= 1]
            + [0]
        )
        self.ntracks = n
        rows = n + 1 if (self.clips or self.aclips) else 0
        self.OV_ROWS = rows
        self._pack_items()
        self.CAP_H = self.th("cap", Timeline.CAP_H)
        self.VID_H = self.th("main", Timeline.VID_H)
        self.EXT_H = self.th("ext", Timeline.EXT_H)
        self.SFX_H = self.th("sfx", Timeline.SFX_H)
        self.CAP_Y = self.ITEMS_Y + (self.nlanes * (self.ITEM_H + 2) + 2 if self.nlanes else 0)
        self.BELOW_ITEMS_Y = self.CAP_Y + self.CAP_H + 2
        y = self.BELOW_ITEMS_Y + (self.nbelow_lanes * (self.ITEM_H + 2) + 2 if self.nbelow_lanes else 2)
        self.ov_y = {}
        for k in range(rows, 0, -1):
            self.ov_y[k] = y
            y += self.row_h(k) + 2
        self.VID_Y = y
        self.AUD_Y = y + self.VID_H + 2
        self.EXT_Y = self.AUD_Y + self.AUD_H + 6
        self.SFX_Y = self.EXT_Y + self.EXT_H + 4
        self.setMinimumHeight(self.SFX_Y + self.SFX_H + 8)
        self.updateGeometry()
        if getattr(self, "heads", None) is not None:
            self.heads.update()
        if hasattr(self, "pps"):
            self._resize()

    # ------------------------------------------------------------------ effects / texts / stickers bars
    def items(self):
        """[(kind, item)] - kind "fx" (start + dur) or "layer" (s .. e)."""
        return [("fx", e) for e in (self.fx or [])] + [("layer", l) for l in (self.layers or [])]

    @staticmethod
    def it_span(kind, it):
        return (it["start"], it["start"] + it["dur"]) if kind == "fx" else (it["s"], it["e"])

    @staticmethod
    def it_set(kind, it, a, b):
        if kind == "fx":
            it["start"], it["dur"] = round(a, 3), round(max(0.1, b - a), 3)
        else:
            it["s"], it["e"] = round(a, 3), round(max(a + 0.1, b), 3)

    def _shift_explicit_lanes_down(self, exclude_id=None, below_cap=False):
        """Shift existing explicit lanes in the given zone down by +1 to open a free top lane 0."""
        for it in (self.fx or []) + (self.layers or []):
            if id(it) != exclude_id and bool(it.get("below_cap")) == bool(below_cap) and it.get("lane") is not None:
                it["lane"] = int(it["lane"]) + 1
        if not below_cap:
            for c in (self.caps or []):
                if id(c) != exclude_id and c.get("lane") is not None:
                    c["lane"] = int(c["lane"]) + 1

    def _pack_items(self):
        """Pack effects, overlays, and layered captions onto above-caption and below-caption item lanes."""
        if self.idrag or (self.drag and self.drag.get("to_lane") is not None):
            return
        all_items = [("fx", e) for e in (self.fx or []) if e.get("vtrack") is None] + \
                    [("layer", l) for l in (self.layers or []) if l.get("vtrack") is None]
        above_pool = [(k, it) for k, it in all_items if not it.get("below_cap")]
        above_pool += [("cap", c) for c in (self.caps or []) if c.get("lane") is not None]
        below_pool = [(k, it) for k, it in all_items if it.get("below_cap")]

        def span(k, it):
            return (float(it["s"]), float(it["e"])) if k == "cap" else self.it_span(k, it)

        def free_on(lane_spans, a, b):
            return all(b <= x + 1e-3 or a >= y - 1e-3 for x, y in lane_spans)

        def _pack_zone(zone_pool):
            ends, out_map = [], {}
            explicit = [(k, it) for k, it in zone_pool if it.get("lane") is not None]
            auto = [(k, it) for k, it in zone_pool if it.get("lane") is None]
            pin_id = getattr(self, "_pin_item_id", None)
            if pin_id is not None:
                for idx, (k, it) in enumerate(explicit):
                    if id(it) == pin_id:
                        a, b = span(k, it)
                        n = max(0, int(it["lane"]))
                        while len(ends) <= n:
                            ends.append([])
                        ends[n].append((a, b))
                        it["lane"] = n
                        out_map[id(it)] = n
                        explicit.pop(idx)
                        break
            for k, it in sorted(explicit, key=lambda x: (int(x[1]["lane"]), span(*x)[0])):
                a, b = span(k, it)
                n = max(0, int(it["lane"]))
                while len(ends) <= n:
                    ends.append([])
                while not free_on(ends[n], a, b):
                    n += 1
                    if len(ends) <= n:
                        ends.append([])
                ends[n].append((a, b))
                it["lane"] = n
                out_map[id(it)] = n
            for k, it in sorted(auto, key=lambda x: span(*x)[0]):
                a, b = span(k, it)
                for n, spans in enumerate(ends):
                    if free_on(spans, a, b):
                        break
                else:
                    n = len(ends)
                    ends.append([])
                ends[n].append((a, b))
                out_map[id(it)] = n
            # Compact empty lanes so deleting/moving items never leaves blank vertical gaps
            non_empty = [i for i, spans in enumerate(ends) if spans]
            if len(non_empty) != len(ends):
                remap = {old_i: new_i for new_i, old_i in enumerate(non_empty)}
                for _k, it in zone_pool:
                    oid = id(it)
                    if oid in out_map and out_map[oid] in remap:
                        nl = remap[out_map[oid]]
                        out_map[oid] = nl
                        if it.get("lane") is not None:
                            it["lane"] = nl
                ends = [ends[i] for i in non_empty]
            return out_map, len(ends)

        self.lanes, self.nlanes = _pack_zone(above_pool)
        self.below_lanes, self.nbelow_lanes = _pack_zone(below_pool)

        # CapCut rule: NEVER let overlapping effects/layers hide inside each other on any vtrack!
        vt_items = [("fx", e) for e in (self.fx or []) if e.get("vtrack") is not None] + \
                   [("layer", l) for l in (self.layers or []) if l.get("vtrack") is not None]
        if vt_items:
            occ = {}  # vtrack_int -> list of (a, b) occupied time spans
            # Seed occupied spans from V1 main clips (vtrack=0) and V2+ B-roll/overlay clips (vtrack>=1)
            sts = self._starts() if self.clips else []
            for idx, c in enumerate(self.clips or []):
                if not c.get("blank"):
                    a0 = float(sts[idx])
                    occ.setdefault(0, []).append((a0, a0 + Q_dur(c)))
            for a in (self.aclips or []):
                vt_a = int(a.get("vt") or 0)
                if vt_a >= 1:
                    s0 = float(a.get("start", 0.0))
                    occ.setdefault(vt_a, []).append((s0, s0 + Q_dur(a)))
            # Resolve overlaps for every vtrack-placed FX/layer item (pinned dragged item gets priority)
            pin_id = getattr(self, "_pin_item_id", None)
            ordered = sorted(
                vt_items,
                key=lambda x: (0 if id(x[1]) == pin_id else 1, int(x[1]["vtrack"]), span(*x)[0]),
            )
            for k, it in ordered:
                a, b = span(k, it)
                vt = int(it["vtrack"])
                if vt >= 0:
                    while not free_on(occ.get(vt, ()), a, b):
                        vt += 1
                else:
                    while not free_on(occ.get(vt, ()), a, b):
                        vt -= 1
                it["vtrack"] = vt
                occ.setdefault(vt, []).append((a, b))

    def compact_empty_vtracks(self):
        """Remove completely empty V2+ video tracks without altering any clip's start/end timing."""
        used_vts = sorted({int(a["vt"]) for a in self.aclips if a.get("vt")})
        if not used_vts:
            return False
        remap = {old_vt: idx + 1 for idx, old_vt in enumerate(used_vts)}
        changed = any(k != v for k, v in remap.items())
        if changed:
            for a in self.aclips:
                if a.get("vt") and int(a["vt"]) in remap:
                    a["vt"] = remap[int(a["vt"])]
            self.relayout()
            self.update()
        return changed

    def set_items(self, fx, layers):
        self.fx, self.layers = fx or [], layers or []
        n, nb = self.nlanes, self.nbelow_lanes
        self._pack_items()
        if n != self.nlanes or nb != self.nbelow_lanes:
            self.relayout()
        self.update()

    def _item_rect(self, kind, it):
        a, b = self.it_span(kind, it)
        vt = it.get("vtrack")
        if vt is not None:
            vtk = int(vt)
            if vtk == 0:
                y = self.VID_Y + 4
                hh = max(self.ITEM_H, min(self.VID_H - 8, 28))
            elif vtk == -1:
                y = self.EXT_Y + 4
                hh = max(self.ITEM_H, min(self.AUD_H - 8, 28))
            elif vtk == -2:
                y = self.SFX_Y + 4
                hh = max(self.ITEM_H, min(self.SFX_H - 8, 28))
            else:
                yy = self.ov_y.get(vtk, self.VID_Y)
                y = yy + 4
                hh = max(self.ITEM_H, min(self.row_h(vtk) - 8, 28))
        else:
            hh = self.ITEM_H
            if it.get("below_cap"):
                y = self.BELOW_ITEMS_Y + self.below_lanes.get(id(it), 0) * (self.ITEM_H + 2)
            else:
                y = self.ITEMS_Y + self.lanes.get(id(it), 0) * (self.ITEM_H + 2)
        x0 = self.x_of(a)
        return QRectF(x0, y, max(6.0, self.x_of(b) - x0), hh)

    def _hit_item(self, pos):
        for kind, it in reversed(self.items()):
            r = self._item_rect(kind, it)
            if r.adjusted(-4, 0, 4, 0).contains(pos):
                part = "l" if pos.x() - r.left() < 7 else ("r" if r.right() - pos.x() < 7 else "m")
                return kind, it, part
        return None, None, None

    def _paint_items(self, p, r, vtrack_only=False):
        has_vt = any(it.get("vtrack") is not None for _k, it in self.items())
        if not vtrack_only and not self.nlanes and not self.nbelow_lanes:
            return
        if vtrack_only and not has_vt:
            return
        from . import fx as FX
        if not vtrack_only:
            if self.nlanes:
                p.fillRect(QRectF(r.left(), self.ITEMS_Y - 2, r.width(), self.nlanes * (self.ITEM_H + 2) + 2), QColor("#1a1a1a"))
            if self.nbelow_lanes:
                p.fillRect(QRectF(r.left(), self.BELOW_ITEMS_Y - 2, r.width(), self.nbelow_lanes * (self.ITEM_H + 2) + 2), QColor("#1a1a1a"))
        f0 = p.font()
        f0.setPixelSize(11)
        p.setFont(f0)
        for kind, it in self.items():
            if vtrack_only != (it.get("vtrack") is not None):
                continue
            rc = self._item_rect(kind, it)
            if rc.right() < r.left() or rc.left() > r.right():
                continue
            if kind == "fx":
                fid = FX.resolve_id(it.get("fx", ""))
                on = bool(it.get("enabled", True)) and FX.effective_amt(it) > 0.001
                col = QColor("#7b3fd1") if on else QColor("#413159")
                name = ("✦ " if on else "✦ [Off] ") + FX.NAMES.get(fid, FX.NAMES.get(it.get("fx", ""), it.get("fx", "")))
            else:
                k = it.get("kind")
                col = QColor("#b07a12") if k in ("text", "title", "subscribe") else QColor("#1f6f9c")
                name = ("T " if k in ("text", "title") else "★ ") + ((it.get("text") or "").replace("\n", " ")
                                                                    or os.path.basename(it.get("img") or "") or k)
            sel = (self.isel is not None and self.isel[1] is it) or (kind, id(it)) in self.msel
            p.setPen(QPen(QColor("#ffffff") if sel else col.lighter(140), 1.5 if sel else 1))
            p.setBrush(col)
            p.drawRoundedRect(rc, 4, 4)
            if kind == "layer":
                if (it.get("anim") or "none") != "none":
                    iw = min(rc.width() * 0.45, max(3.0, float(it.get("anim_in_dur", 0.35)) * self.pps))
                    p.fillRect(QRectF(rc.left() + 2, rc.bottom() - 4, iw, 2.5), QColor(22, 217, 74, 200))
                if (it.get("exit_anim") or "none") != "none":
                    ow = min(rc.width() * 0.45, max(3.0, float(it.get("anim_out_dur", 0.35)) * self.pps))
                    p.fillRect(QRectF(rc.right() - ow - 2, rc.bottom() - 4, ow, 2.5), QColor(18, 220, 235, 200))
            p.setPen(QColor("#ffffff"))
            p.drawText(rc.adjusted(6, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(
                name, Qt.ElideRight, max(0, int(rc.width() - 10))))
            if sel:  # handles: drag an edge to make it longer / shorter
                p.fillRect(QRectF(rc.left() + 1, rc.top() + 4, 3, rc.height() - 8), QColor("#ffffff"))
                p.fillRect(QRectF(rc.right() - 4, rc.top() + 4, 3, rc.height() - 8), QColor("#ffffff"))

    def row_key(self, row):
        return {"c": "cap", "v": "main", "a": "ext", "s": "sfx"}.get(row) or ("v" + row[1:] if row.startswith("o") else "")

    def _akey(self, a):
        return "v%d" % int(a["vt"]) if a.get("vt") else ("sfx" if a.get("sfx") else "ext")

    def locked(self, key):
        return bool((self.flags.get(key) or {}).get("lock"))

    def rows(self):
        """(key, y, h) of every track row, top to bottom (the track heads draw these)."""
        out = ([("items", self.ITEMS_Y, self.nlanes * (self.ITEM_H + 2))] if self.nlanes else []) + \
            [("cap", self.CAP_Y, self.CAP_H)]
        for k in sorted(self.ov_y, reverse=True):
            if k <= self.ntracks:
                out.append(("v%d" % k, self.ov_y[k], self.row_h(k)))
        out += [("main", self.VID_Y, self.AUD_Y + self.AUD_H - self.VID_Y), ("ext", self.EXT_Y, self.EXT_H),
                ("sfx", self.SFX_Y, self.SFX_H)]
        return out

    def _layer_target(self, a0, a1, k, y, skip=None):
        """Where a clip dropped on video track k at a0..a1 lands (CapCut-like): ("on", k) when that row is free
        there; on a busy row, the upper half puts it above that clip and the lower half under it - a new track
        is made there when needed: ("new", k)."""
        def busy(n):
            return any(b is not skip and b.get("vt") == n and b["start"] < a1 - 0.02 and a0 < b["start"] + Q_dur(b) - 0.02
                       for b in self.aclips)
        if k > self.ntracks or not busy(k):
            return "on", k
        if y < self.ov_y.get(k, 0) + self.row_h(k) / 2:
            return ("on", k + 1) if not busy(k + 1) else ("new", k + 1)
        return "new", k

    def _new_track_at(self, k, skip=None):
        """Make room: every clip, effect, and overlay on track k or above goes one track up."""
        for b in self.aclips:
            if b is not skip and b.get("vt") and int(b["vt"]) >= k:
                b["vt"] = int(b["vt"]) + 1
        for it in (self.fx or []) + (self.layers or []):
            if it is not skip and it.get("vtrack") is not None and int(it["vtrack"]) >= k:
                it["vtrack"] = int(it["vtrack"]) + 1

    def _disp_starts(self):
        """Where the main clips show: while one is dragged (CapCut-like) the others close its gap at once, and open
        a gap where it would land; -> (starts, index of the lifted clip or None)."""
        sts = self._starts()
        d = self.cdrag
        if not (d and d.get("moved") and d["kind"] == "v" and d["part"] == "m" and 0 <= d["i"] < len(self.clips)):
            return sts, None
        i = d["i"]
        if not self.snap:  # magnet off: the others stay where they are (a gap is left)
            return sts, i
        order = [k for k in range(len(self.clips)) if k != i]
        gap_at = None
        if d.get("to") is None and d.get("ins_i") is not None:
            gap_at = d["ins_i"] - (1 if d["ins_i"] > i else 0)
        out, t = list(sts), 0.0
        for n, k in enumerate(order):
            if n == gap_at:
                t += Q_dur(self.clips[i])
            out[k] = t
            t += Q_dur(self.clips[k])
        return out, i

    def _paint_float(self, p, c):
        """The dragged main clip with its picture, following the mouse."""
        d = self.cdrag
        x = d.get("mx", d["x"]) - d.get("grab", 0.0)
        y = d.get("my", self.VID_Y + self.VID_H / 2) - self.VID_H / 2
        w = max(24.0, Q_dur(c) * self.pps)
        rc = QRectF(x, y, w, self.VID_H)
        p.save()
        p.setOpacity(0.85)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.COL_MAIN))
        p.drawRoundedRect(rc, 4, 4)
        p.setClipRect(rc)
        img = self.thumbs.get((c["src"], round(c["in"], 1)))
        if img is not None and not img.isNull():
            th = self.VID_H - 4
            tw = img.width() * th / max(1, img.height())
            xx = x + 2
            while xx < x + w and tw >= 4:
                p.drawImage(QRectF(xx, y + 2, tw, th), img)
                xx += tw + 1
        p.setClipping(False)
        p.setOpacity(1.0)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawRoundedRect(rc, 4, 4)
        p.restore()

    def _snap_points(self, skip=None):
        pts = [self.t] + [x for x in (self.in_t, self.out_t) if x is not None]
        pts += [m.get("t", 0.0) for m in getattr(self, "markers", []) or []]
        t = 0.0
        for c in self.clips:
            pts.append(t)
            t += (c["out"] - c["in"]) / max(0.05, float(c.get("speed") or 1.0))
        pts.append(t)
        for a in self.aclips:
            if a is skip or (isinstance(skip, (set, frozenset)) and id(a) in skip):
                continue
            pts += [a.get("start", 0.0), a.get("start", 0.0) + Q_dur(a)]
        for c in self.caps:
            pts += [c["s"], c["e"]]
        sts = self._starts()
        for n, c in enumerate(self.clips):  # clip markers
            for m in c.get("mk") or []:
                pts.append(sts[n] + (m.get("st", 0.0) - c["in"]) / Q_speed(c))
        for a in self.aclips:
            for m in a.get("mk") or []:
                pts.append(a["start"] + (m.get("st", 0.0) - a["in"]) / Q_speed(a))
        return pts

    SNAP_PX = 8.0
    SNAP_COL = "#00E5FF"

    def snapping_now(self):
        """Auto snapping (N) - off while Ctrl is held (fine, free moves)."""
        from PySide6.QtWidgets import QApplication
        return self.snapping and not (QApplication.keyboardModifiers() & Qt.ControlModifier)

    def snap_move(self, start, dur, skip=None):
        """A start moved by a drag, stuck to the nearest edge / playhead / marker / In-Out within 8 pixels."""
        self.snap_at = None
        if not self.snapping_now():
            return start
        best, lim, at = None, self.SNAP_PX / self.pps, None
        for p in self._snap_points(skip):
            for edge in (start, start + dur):
                d = p - edge
                if abs(d) <= lim and (best is None or abs(d) < abs(best)):
                    best, at = d, p
        self.snap_at = at  # CapCut-like: a blue guide line where it stuck
        return start + best if best is not None else start

    def snap_point(self, t):
        """The playhead dragged on the ruler sticks to clip edges, markers and In / Out (within 8 px)."""
        self.snap_at = None
        if not self.snapping_now():
            return t
        pts = self._snap_points()[1:]  # not the playhead itself
        best = min(pts, key=lambda p: abs(p - t), default=None)
        if best is not None and abs(best - t) * self.pps <= self.SNAP_PX:
            self.snap_at = best
            return best
        return t

    def frame_t(self, t):
        """A time on a frame boundary."""
        f = max(1.0, float(self.fps or 30.0))
        return round(t * f) / f

    def row_h(self, k):
        idle_new = 14 if not (self.cdrag or self.drop_hint) else self.NEW_H
        return self.th("v%d" % k, self.OV_H) if k <= self.ntracks else idle_new

    def track_col(self, k):
        return QColor(self.TRACK_COLS[(int(k) - 1) % len(self.TRACK_COLS)])

    # ------------------------------------------------------------------ several items at once (box / Ctrl+A / Ctrl+click)
    def _pool(self):
        """Every item that can be marked: (kind, obj) - 'v' main clip, 'a' B-roll/audio/sfx, 'c' caption, 'fx' effect, 'layer' text/sticker."""
        return (
            [("v", c) for c in self.clips if not c.get("blank")]
            + [("a", a) for a in self.aclips]
            + [("c", c) for c in self.caps]
            + [("fx", e) for e in (self.fx or [])]
            + [("layer", l) for l in (self.layers or [])]
        )

    def _obj_locked(self, kind, o):
        if kind in ("fx", "layer"):
            vt = o.get("vtrack")
            return self.locked("v%d" % int(vt)) if (vt is not None and int(vt) >= 1) else False
        return self.locked({"c": "cap", "v": "main"}.get(kind) or self._akey(o))

    def selection(self):
        """The marked items, timeline order: [(kind, obj)]."""
        if not self.msel:
            return []
        return [(k, o) for k, o in self._pool() if (k, id(o)) in self.msel]

    def marked(self, kind, o):
        return (kind, id(o)) in self.msel

    def _emit_marks(self):
        self.multi_selected.emit(len(self.selection()))

    def clear_marks(self):
        if self.msel:
            self.msel = set()
            self._emit_marks()
            self.update()

    def select_all(self):
        """Ctrl+A: every clip, layer, sound and caption (not on a locked track)."""
        self.msel = {(k, id(o)) for k, o in self._pool() if not self._obj_locked(k, o)}
        self._emit_marks()
        self.update()

    def _toggle_mark(self, kind, o):
        """Ctrl / Shift + click: add it to the marked items or take it out (the item picked before joins in)."""
        if not self.msel:
            k0, i0 = self.csel
            if k0 == "v" and 0 <= i0 < len(self.clips) and not self.clips[i0].get("blank") and self.clips[i0] is not o:
                self.msel.add(("v", id(self.clips[i0])))
            elif k0 == "a" and 0 <= i0 < len(self.aclips) and self.aclips[i0] is not o:
                self.msel.add(("a", id(self.aclips[i0])))
        key = (kind, id(o))
        if key in self.msel:
            self.msel.discard(key)
        else:
            self.msel.add(key)
        self._emit_marks()
        self.update()

    def _obj_rect(self, kind, o, x0=None):
        if kind == "c":
            return QRectF(self.x_of(o["s"]), self.CAP_Y, max(2.0, (o["e"] - o["s"]) * self.pps), self.CAP_H)
        if kind == "v":
            return QRectF(x0, self.VID_Y, max(2.0, Q_dur(o) * self.pps), self.AUD_Y + self.AUD_H - self.VID_Y)
        w = max(4.0, Q_dur(o) * self.pps)
        xa = self.x_of(o["start"])
        if o.get("vt"):
            y = self.ov_y.get(int(o["vt"]))
            return QRectF(xa, y, w, self.row_h(int(o["vt"]))) if y is not None else QRectF()
        if o.get("sfx"):
            return QRectF(xa, self.SFX_Y, w, self.SFX_H)
        return QRectF(xa, self.EXT_Y, w, self.EXT_H)

    def _band_rect(self):
        x0, y0, x1, y1 = self.band[:4]
        return QRectF(QPointF(min(x0, x1), min(y0, y1)), QPointF(max(x0, x1), max(y0, y1)))

    def _band_pick(self):
        """Everything the box touches is marked (plus what was marked before with Ctrl / Shift held)."""
        r = self._band_rect()
        ids = set(self.band_base)
        sts = self._starts()
        for i, c in enumerate(self.clips):
            if not c.get("blank") and not self.locked("main") and r.intersects(self._obj_rect("v", c, self.x_of(sts[i]))):
                ids.add(("v", id(c)))
        for a in self.aclips:
            if not self._obj_locked("a", a) and r.intersects(self._obj_rect("a", a)):
                ids.add(("a", id(a)))
        for c in self.caps:
            if not self.locked("cap") and r.intersects(self._obj_rect("c", c)):
                ids.add(("c", id(c)))
        for e in (self.fx or []):
            if not self._obj_locked("fx", e) and r.intersects(self._item_rect("fx", e)):
                ids.add(("fx", id(e)))
        for l in (self.layers or []):
            if not self._obj_locked("layer", l) and r.intersects(self._item_rect("layer", l)):
                ids.add(("layer", id(l)))
        if ids != self.msel:
            self.msel = ids
            self._emit_marks()

    # ------------------------------------------------------------------ on-clip audio: volume line (dB), fades, keys
    DB_MIN, DB_MAX = -60.0, 20.0

    def _db_y(self, v, r):
        import math
        db = self.DB_MIN if v <= 0.001 else max(self.DB_MIN, min(self.DB_MAX, 20 * math.log10(v)))
        return r.bottom() - 3 - (db - self.DB_MIN) / (self.DB_MAX - self.DB_MIN) * max(1.0, r.height() - 6)

    def _y_vol(self, y, r):
        db = (r.bottom() - 3 - y) / max(1.0, r.height() - 6) * (self.DB_MAX - self.DB_MIN) + self.DB_MIN
        db = max(self.DB_MIN, min(self.DB_MAX, db))
        return 0.0 if db <= self.DB_MIN + 0.5 else 10 ** (db / 20.0)

    @staticmethod
    def db_text(v):
        import math
        return "-∞ dB" if v <= 0.001 else "%+.1f dB" % (20 * math.log10(v))

    def _paint_audio(self, p, c, r, d):
        """On a clip's sound: the white volume line (dB, keyframes as a curve), fade in / out curves and their dots."""
        from . import motion as M
        x0, pps = r.left(), self.pps
        x1 = x0 + d * pps
        fi, fo = float(c.get("fi") or 0.0), float(c.get("fo") or 0.0)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 120))
        if fi > 0.01:
            xf = x0 + fi * pps
            path = QPainterPath(QPointF(x0, r.top()))
            path.lineTo(xf, r.top())
            path.cubicTo(QPointF(x0 + (xf - x0) * 0.35, r.top()), QPointF(x0, r.bottom() - r.height() * 0.4),
                         QPointF(x0, r.bottom()))
            path.closeSubpath()
            p.drawPath(path)
        if fo > 0.01:
            xf = x1 - fo * pps
            path = QPainterPath(QPointF(x1, r.top()))
            path.lineTo(xf, r.top())
            path.cubicTo(QPointF(x1 - (x1 - xf) * 0.35, r.top()), QPointF(x1, r.bottom() - r.height() * 0.4),
                         QPointF(x1, r.bottom()))
            path.closeSubpath()
            p.drawPath(path)
        pts = (c.get("kf") or {}).get("vol")
        p.setPen(QPen(QColor("#ffffff"), 1.3))
        p.setBrush(Qt.NoBrush)
        vis = getattr(self, "_vis", None)
        a = max(x0, vis.left() - 4) if vis is not None else x0
        b = min(x1, vis.right() + 4) if vis is not None else x1
        if pts:
            path, x = None, a
            while x <= b:
                y = self._db_y(M.vol_at(c, (x - x0) / pps), r)
                if path is None:
                    path = QPainterPath(QPointF(x, y))
                else:
                    path.lineTo(x, y)
                x += 3
            if path is not None:
                p.drawPath(path)
            for q in pts:
                kx, ky = x0 + q[0] * pps, self._db_y(q[1], r)
                dm = QPainterPath(QPointF(kx, ky - 4))
                dm.lineTo(kx + 4, ky)
                dm.lineTo(kx, ky + 4)
                dm.lineTo(kx - 4, ky)
                dm.closeSubpath()
                p.setBrush(QColor("#FFD84D"))
                p.drawPath(dm)
        else:
            y = self._db_y(float(c.get("vol", 1.0)), r)
            p.drawLine(QPointF(a, y), QPointF(b, y))
        if r.height() >= 20 and (pts or abs(float(c.get("vol", 1.0)) - 1.0) > 0.01):
            f0 = p.font()
            f0.setPixelSize(10)
            p.setFont(f0)
            p.setPen(QColor("#ffffff"))
            p.drawText(QRectF(x0 + 4, r.bottom() - 13, 90, 12), Qt.AlignLeft | Qt.AlignVCenter,
                       "◆" if pts else self.db_text(float(c.get("vol", 1.0))))
        # fade dots at the top corners (drag them in)
        p.setPen(QPen(QColor("#111"), 1))
        p.setBrush(QColor("#ffffff"))
        for x in (x0 + fi * pps + 4 if fi <= 0.01 else x0 + fi * pps, x1 - fo * pps - 4 if fo <= 0.01 else x1 - fo * pps):
            p.drawEllipse(QPointF(x, r.top() + 4), 3.2, 3.2)
        p.restore()

    def _paint_clip_marks(self, p, c, r, d):
        """Markers on a clip (kept in its source time, so they stay on their picture)."""
        for m in c.get("mk") or []:
            lt = (m.get("st", 0.0) - c["in"]) / Q_speed(c)
            if not (-1e-3 <= lt <= d + 1e-3):
                continue
            x = r.left() + lt * self.pps
            p.setPen(QPen(QColor("#111"), 1))
            p.setBrush(QColor(m.get("color") or "#00E5FF"))
            p.drawPolygon([QPointF(x - 5, r.top()), QPointF(x + 5, r.top()), QPointF(x, r.top() + 7)])

    def _audio_targets(self):
        """(kind, index, clip, sound rect, length) of every clip whose sound shows a volume line."""
        out = []
        sts = self._starts()
        for i, c in enumerate(self.clips):
            if c.get("blank") or not c["info"].get("has_audio") or c.get("detached"):
                continue
            d = Q_dur(c)
            out.append(("v", i, c, QRectF(self.x_of(sts[i]), self.AUD_Y, max(2.0, d * self.pps - 1), self.AUD_H), d))
        for j, a in enumerate(self.aclips):
            if not a.get("vt") and a["info"].get("has_audio", True):
                out.append(("a", j, a, self._obj_rect("a", a), Q_dur(a)))
        return out

    def _hit_audio(self, pos):
        """A volume line / fade dot / volume keyframe / layer keyframe under the mouse -> dict, else None."""
        from . import motion as M
        for kind, i, o, r, d in reversed(self._audio_targets()):
            if not r.adjusted(-6, -6, 6, 4).contains(pos) or self._obj_locked(kind, o):
                continue
            x0 = r.left()
            x1 = x0 + d * self.pps
            fi, fo = float(o.get("fi") or 0.0), float(o.get("fo") or 0.0)
            hit = dict(kind=kind, i=i, obj=o, rect=QRectF(r), d=d, x0=x0)
            if abs(pos.y() - (r.top() + 4)) <= 6:
                if abs(pos.x() - (x0 + (fi * self.pps if fi > 0.01 else 4))) <= 6:
                    return dict(hit, part="fi")
                if abs(pos.x() - (x1 - (fo * self.pps if fo > 0.01 else 4))) <= 6:
                    return dict(hit, part="fo")
            for q in (o.get("kf") or {}).get("vol") or []:
                if abs(pos.x() - (x0 + q[0] * self.pps)) <= 6 and abs(pos.y() - self._db_y(q[1], r)) <= 6:
                    return dict(hit, part="key", t=q[0])
            if r.contains(pos) and abs(pos.y() - self._db_y(M.vol_at(o, (pos.x() - x0) / self.pps), r)) <= 4:
                return dict(hit, part="vol")
        for j, a in enumerate(self.aclips):  # keyframe diamonds of the layers (bottom of the clip)
            if not a.get("vt") or not a.get("kf") or self._obj_locked("a", a):
                continue
            y = self.ov_y.get(int(a["vt"]))
            if y is None:
                continue
            ky = y + self.row_h(int(a["vt"])) - 6
            if abs(pos.y() - ky) > 6:
                continue
            for kt in M.key_times(a):
                if abs(pos.x() - self.x_of(a["start"] + kt)) <= 6:
                    return dict(kind="a", i=j, obj=a, rect=self._obj_rect("a", a), d=Q_dur(a),
                                x0=self.x_of(a["start"]), part="vkey", t=kt)
        return None

    def _audio_drag(self, pos, gpos):
        from . import motion as M
        from PySide6.QtWidgets import QToolTip
        d = self.adrag
        o, r = d["obj"], d["rect"]
        if not d["moved"]:
            if abs(pos.x() - d["px"]) + abs(pos.y() - d["py"]) < 3:
                return
            d["moved"] = True
            self.clips_about.emit()
        part, tip = d["part"], ""
        if part == "vol":
            nv = round(self._y_vol(pos.y(), r), 4)
            if d.get("kf0"):  # with keyframes: the whole curve goes up / down
                k = nv / max(1e-4, d["v0"])
                for q, q0 in zip(o["kf"]["vol"], d["kf0"]):
                    q[1] = round(max(0.0, min(10.0, q0[1] * k)), 4)
                nv = d["v0"] * k
            else:
                o["vol"] = nv
            tip = self.db_text(nv)
        elif part in ("fi", "fo"):
            other = float(o.get("fo" if part == "fi" else "fi") or 0.0)
            x1 = d["x0"] + d["d"] * self.pps
            v = (pos.x() - d["x0"]) / self.pps if part == "fi" else (x1 - pos.x()) / self.pps
            v = round(max(0.0, min(d["d"] - other, v)), 3)
            if v <= 0.01:
                o.pop(part, None)
            else:
                o[part] = v
            tip = "%s %.2f s" % ("↗" if part == "fi" else "↘", v)
        else:  # a keyframe slides along the clip
            t_new = self.frame_t((pos.x() - d["x0"]) / self.pps)
            d["t"] = M.move_keys(o, d["t"], t_new, d["d"])
            tip = "◆ %s" % self.tc(d["t"])
        QToolTip.showText(gpos.toPoint(), tip, self)
        self.update()

    # ------------------------------------------------------------------ timeline markers (on the ruler)
    def _marker_at(self, pos):
        if pos.y() > self.RULER + 2:
            return None
        best = None
        for n, m in enumerate(self.markers or []):
            x0 = self.x_of(m["t"])
            x1 = self.x_of(m["t"] + float(m.get("d") or 0.0))
            if x0 - 6 <= pos.x() <= max(x1, x0) + 6:
                best = n
        return best

    # ------------------------------------------------------------------ AI Brain marks (under the ruler)
    def set_brain_marks(self, marks):
        self.brain_marks = list(marks or [])
        self.update()

    def _paint_brain_marks(self, p):
        """A light coloured band over the tracks where the Brain found something, a line on top, and a small tag
        with what it is. A tag that can be cut has a Cut part: clicking it cuts just that place (with Undo)."""
        self._bm_hits = []
        if not self.brain_marks:
            return
        f0 = QFont(p.font())
        f0.setPixelSize(10)
        f0.setBold(True)
        p.setFont(f0)
        fm = QFontMetricsF(f0)
        top, h = float(self.RULER), float(self.height())
        tag_h = 15.0
        last_tag_end = -1e9
        for m in self.brain_marks:
            col = QColor(m.get("color") or "#F0B43C")
            x0, x1 = self.x_of(float(m["s"])), self.x_of(float(m["e"]))
            w = max(3.0, x1 - x0)
            band = QColor(col)
            band.setAlpha(38)
            p.fillRect(QRectF(x0, top, w, h - top), band)
            p.fillRect(QRectF(x0, top, w, 2.0), col)
            if x0 < last_tag_end + 4:
                continue  # tags never cover each other; the band still shows the place
            label = str(m.get("label") or "")
            lw = fm.horizontalAdvance(label) + 10
            cw = (fm.horizontalAdvance("\u2715 Cut") + 12) if m.get("cut") else 0.0
            r = QRectF(x0, top + 3, lw + cw, tag_h)
            p.setPen(Qt.NoPen)
            bg = QColor(col)
            bg.setAlpha(225)
            p.setBrush(bg)
            p.drawRoundedRect(r, 4, 4)
            p.setPen(QColor("#111214"))
            p.drawText(QRectF(r.left() + 5, r.top(), lw - 5, tag_h), Qt.AlignVCenter | Qt.AlignLeft, label)
            item = -1 if m.get("item") is None else int(m["item"])
            self._bm_hits.append((QRectF(r.left(), r.top(), lw, tag_h), str(m.get("id")), item, "go"))
            if cw:
                cr = QRectF(r.left() + lw, r.top(), cw, tag_h)
                p.setBrush(QColor(17, 18, 20, 150))
                p.drawRoundedRect(cr.adjusted(1, 1, -1, -1), 3, 3)
                p.setPen(col.lighter(130))
                p.drawText(cr, Qt.AlignCenter, "\u2715 Cut")
                self._bm_hits.append((cr, str(m.get("id")), item, "cut"))
            last_tag_end = r.right()

    def brain_mark_at(self, pos):
        """(id, item, action) of the mark tag under `pos`, or None."""
        for r, sid, item, act in reversed(self._bm_hits):
            if r.contains(pos):
                return sid, item, act
        return None

    def _paint_markers(self, p):
        f0 = p.font()
        f0.setPixelSize(10)
        p.setFont(f0)
        for n, m in enumerate(self.markers or []):
            col = QColor(m.get("color") or "#00E5FF")
            x = self.x_of(m["t"])
            d = float(m.get("d") or 0.0)
            sel = n == self.mk_sel
            if d > 0:
                xe = self.x_of(m["t"] + d)
                c2 = QColor(col)
                c2.setAlpha(150)
                p.fillRect(QRectF(x, self.RULER - 6, max(2.0, xe - x), 6), c2)
            p.setPen(QPen(QColor("#ffffff") if sel else QColor("#111"), 1.5 if sel else 1))
            p.setBrush(col)
            p.drawPolygon([QPointF(x - 5, self.RULER - 13), QPointF(x + 5, self.RULER - 13), QPointF(x + 5, self.RULER - 5),
                           QPointF(x, self.RULER), QPointF(x - 5, self.RULER - 5)])
            if sel:
                p.setPen(QPen(col, 1, Qt.DotLine))
                p.drawLine(QPointF(x, self.RULER), QPointF(x, self.height()))
            if m.get("name"):
                p.setPen(col.lighter(130))
                p.drawText(QPointF(x + 7, self.RULER - 6), m["name"][:30])

    # ------------------------------------------------------------------ data
    @property
    def wave(self):  # old single-file API
        return None

    def _resize(self):
        pad = 60 if self.pps < 2.0 else 260
        w = int(max(self.duration, 1) * self.pps) + pad
        self.setMinimumWidth(w)
        vp = self.parent().height() if self.parent() is not None else 0
        # never narrower than the visible area: a short or empty edit left a bare strip to the right
        vw = self.parent().width() if self.parent() is not None else 0
        self.resize(max(w, vw), max(vp, self.minimumHeight()))

    def set_data(self, caps, duration, clips=None, aclips=None):
        # a list replaced (undo, load, captions re-made): its marks go (their objects are gone)
        gone = {k for k, new, cur in (("c", caps, self.caps), ("v", clips, self.clips), ("a", aclips, self.aclips))
                if new is not None and new is not cur}
        if gone and self.msel:
            self.msel = {m for m in self.msel if m[0] not in gone}
        self.caps = caps
        if clips is not None:
            self.clips = clips
        if aclips is not None:
            self.aclips = aclips
        self.duration = duration
        self.relayout()
        self._resize()
        self.update()

    PPS_MIN, PPS_MAX = 0.05, 2400.0   # whole-edit overview (hours) .. single frames

    def _min_pps(self):
        sa = self._scroll_area()
        vw = sa.viewport().width() if sa is not None else 800
        return min(0.5, max(0.02, (max(200, vw) - 60) / max(1.0, self.duration)))

    def set_zoom(self, pps):
        cap = 15_000_000.0 / max(1.0, self.duration)  # Qt widgets stop at 16.7 M pixels wide
        self.pps = max(self._min_pps(), min(self.PPS_MAX, cap, pps))
        self._resize()
        self.update()

    def _scroll_area(self):
        sa = self.parent().parent() if self.parent() else None
        return sa if sa is not None and hasattr(sa, "horizontalScrollBar") else None

    def zoom_at(self, pps, x):
        """Zoom keeping the moment under widget x where it is on screen."""
        sa = self._scroll_area()
        tm = self.t_of(x)
        vx = x - (sa.horizontalScrollBar().value() if sa else 0)
        self.set_zoom(pps)
        if sa is not None:
            sa.horizontalScrollBar().setValue(int(round(self.x_of(tm) - vx)))
        self.zoomed.emit(self.pps)

    def x_of(self, t):
        return 10 + t * self.pps

    def t_of(self, x):
        return max(0.0, (x - 10) / self.pps)

    def _starts(self):
        out, t = [], 0.0
        for c in self.clips:
            out.append(t)
            t += Q_dur(c)
        return out

    # ------------------------------------------------------------------ paint
    def _wave(self, p, src, s_in, s_out, x0, y, w_px, h, color, gain=1.0):
        wv = self.waves.get(src)
        if wv is None or not len(wv[0]):
            return
        env, rate = wv
        mid = y + h / 2.0
        p.setPen(color)
        stride = max(1, int(rate / max(1.0, self.pps)))
        vis = getattr(self, "_vis", None)
        a = s_in
        if vis is not None and vis.left() > x0:
            a = s_in + (vis.left() - x0) / self.pps
        right = min(x0 + w_px, vis.right() + 2) if vis is not None else x0 + w_px
        i0 = max(0, int(a * rate) // stride * stride)
        # only what is on screen: on a 3-hour clip the rest is millions of samples
        i1 = min(len(env), int(s_out * rate), int((s_in + (right - x0) / self.pps) * rate) + 2 * stride)
        if i1 <= i0:
            return
        half = h / 2.0 - 2.0
        ckey = (src, i0, i1, stride, round(self.pps, 1), round(x0, 1), round(y, 1), round(h, 1), round(gain, 2), round(right, 0))
        lines = self._wave_cache.get(ckey)
        if lines is None:
            import numpy as _np
            from PySide6.QtCore import QLineF
            seg = env[i0:i1]
            if stride > 1:
                n_blk = len(seg) // stride
                vals = seg[:n_blk * stride].reshape(n_blk, stride).max(axis=1)
                if len(seg) > n_blk * stride:
                    vals = _np.append(vals, seg[n_blk * stride:].max())
            else:
                vals = seg
            amps = _np.minimum(half, vals * half * gain)
            xs = x0 + ((i0 + _np.arange(len(amps), dtype=_np.float64) * stride) / rate - s_in) * self.pps
            mask = xs <= right
            xs = xs[mask]
            amps = amps[mask]
            lines = [QLineF(float(xx), mid - float(vv), float(xx), mid + float(vv)) for xx, vv in zip(xs, amps)]
            if len(self._wave_cache) > 64:
                self._wave_cache.clear()
            self._wave_cache[ckey] = lines
        if lines:
            p.drawLines(lines)

    def tc(self, t, frames=True):
        """Timecode HH:MM:SS:FF."""
        f = max(1, int(round(self.fps or 30)))
        n = int(round(max(0.0, t) * f))
        s, ff = divmod(n, f)
        hh, s = divmod(s, 3600)
        mm, ss = divmod(s, 60)
        return "%02d:%02d:%02d:%02d" % (hh, mm, ss, ff) if frames else "%02d:%02d:%02d" % (hh, mm, ss)

    def _ruler_step(self):
        """(major step, minor parts) in seconds so labels are ~110 px apart at any zoom."""
        f = max(1, int(round(self.fps or 30)))
        cands = [(n / f, n if n <= 5 else 5) for n in (1, 2, 5, 10, 15) if n < f] + \
            [(s, 5 if s not in (15, 30, 900, 1800) else 3) for s in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1200, 1800, 3600, 7200)]
        for st, parts in cands:
            if st * self.pps >= 110:
                return st, parts
        return 3600.0, 4

    def paintEvent(self, ev):
        self._vis = ev.rect()
        self._paint_main(ev)
        if self.duration <= 0 and not self.clips and not self.aclips:
            return
        p = QPainter(self)
        r = ev.rect()
        for key, y, h in self.rows():
            f = self.flags.get(key) or {}
            band = QRectF(r.left(), y, r.width(), h)
            if f.get("hide") or f.get("mute"):  # a hidden / muted track looks faded
                p.fillRect(band, QColor(20, 20, 20, 140))
            if f.get("lock"):  # a locked track: thin stripes
                p.save()
                p.setClipRect(band)
                p.setPen(QPen(QColor(255, 204, 51, 45), 1))
                x0 = int(r.left()) - int(r.left()) % 12 - int(h)
                for x in range(x0, int(r.right()) + 12, 12):
                    p.drawLine(QPointF(x, y + h), QPointF(x + h, y))
                p.restore()
        self._paint_top(p, r)
        p.end()

    def _clip_edge(self, p, rect, sel):
        """One clip-boundary style for every track: dark hairline edge + faint top highlight (depth);
        selected = 2 px MrCaptions green with a soft green wash so the selection reads at a glance."""
        p.save()
        p.setBrush(Qt.NoBrush)
        if sel:
            p.fillRect(rect, QColor(22, 217, 74, 26))
            p.setPen(QPen(QColor(DS.TL_SELECT), 2))
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 4, 4)
        else:
            p.setPen(QPen(QColor(DS.TL_CLIP_EDGE), 1))
            p.drawRoundedRect(rect, 4, 4)
            p.setPen(QPen(QColor(255, 255, 255, 26), 1))
            p.drawLine(QPointF(rect.left() + 4, rect.top() + 1.5), QPointF(rect.right() - 4, rect.top() + 1.5))
        p.restore()

    STRIP_STEPS = (0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0, 1200.0, 3600.0)

    def _strip_frame(self, src, st, tile_sec, fallback):
        """Filmstrip: the frame for a tile at source time st (snapped to a grid that follows the zoom, so the
        same frames are reused while scrolling), else the clip's first frame until it is loaded."""
        step = next((x for x in self.STRIP_STEPS if x >= tile_sec), self.STRIP_STEPS[-1])
        key = (src, round(int(max(0.0, st) / step) * step, 2))
        self._strip_seen.add(key)
        img = self.strip.get(key)
        if img is not None:
            self.strip.move_to_end(key)
            return img
        if self.want_strip is not None and key not in self.strip_fail:
            self.want_strip(src, key[1], key)
        return fallback

    def _strip_tiles(self, p, img, src, s_in, sp, x0, x1, y, th, r, still):
        """Tiles across a clip, only those on screen; a video shows its frames along time (filmstrip)."""
        tw = img.width() * th / max(1, img.height())
        if tw < 4:
            p.drawImage(QRectF(x0 + 2, y, tw, th), img)
            return
        xx = x0 + 2
        xx += max(0, int((r.left() - xx) // (tw + 1))) * (tw + 1)
        x_end = min(x1, r.right() + tw + 1)
        tile_sec = (tw + 1) / self.pps * sp
        while xx < x_end:
            im = img if still else self._strip_frame(src, s_in + (xx - x0) / self.pps * sp, tile_sec, img)
            p.drawImage(QRectF(xx, y, tw, th), im)
            xx += tw + 1

    def _paint_main(self, ev):
        p = QPainter(self)
        r = ev.rect()
        self._strip_seen = set()
        p.fillRect(r, QColor(DS.TL_BG))
        if self.duration <= 0 and not self.clips and not self.aclips:
            box = QRectF(20, self.CAP_Y + 4, max(300, self.width() - 40),
                         max(60, min(self.height() - 12, self.SFX_Y + self.SFX_H) - self.CAP_Y - 8))
            p.setPen(QPen(QColor("#5DC387") if self.drop_hint else QColor("#3a3a3a"), 1, Qt.DashLine))
            p.drawRect(box)
            p.setPen(QColor("#bdbdbd"))
            p.drawText(box, Qt.AlignCenter, "🎞  " + self.placeholder)
            return
        self._paint_items(p, r)
        # track backgrounds: calm alternating lanes with a hairline between them (clear track separation)
        lane_line = QColor(DS.TL_LANE_LINE)
        for n, (y, hh) in enumerate(((self.CAP_Y, self.CAP_H), (self.VID_Y, self.VID_H), (self.AUD_Y, self.AUD_H),
                                     (self.EXT_Y, self.EXT_H), (self.SFX_Y, self.SFX_H))):
            p.fillRect(QRectF(r.left(), y, r.width(), hh), QColor(DS.TL_LANE if n % 2 == 0 else DS.TL_LANE_ALT))
            p.fillRect(QRectF(r.left(), y + hh - 1, r.width(), 1), lane_line)
        for k, y in self.ov_y.items():
            p.fillRect(QRectF(r.left(), y, r.width(), self.row_h(k)), QColor(DS.TL_LANE_ALT if k <= self.ntracks else DS.TL_BG))
            p.fillRect(QRectF(r.left(), y + self.row_h(k) - 1, r.width(), 1), lane_line)
        self._paint_items(p, r, vtrack_only=True)
        # ruler: HH:MM:SS:FF, its ticks follow the zoom (down to single frames)
        rg = QLinearGradient(0, 0, 0, self.RULER)
        rg.setColorAt(0, QColor(DS.TL_RULER_TOP))
        rg.setColorAt(1, QColor(DS.TL_RULER_BOTTOM))
        p.fillRect(QRectF(r.left(), 0, r.width(), self.RULER), rg)
        p.setPen(QPen(QColor(DS.BORDER), 1))
        p.drawLine(QPointF(r.left(), self.RULER - 0.5), QPointF(r.right(), self.RULER - 0.5))
        step, parts = self._ruler_step()
        t0 = max(0.0, self.t_of(r.left()) - step)
        t1 = self.t_of(r.right()) + step
        p.setPen(QColor(DS.TL_TICK_TEXT))
        f = p.font()
        f.setPixelSize(10)
        p.setFont(f)
        k = int(t0 // step)
        while k * step <= t1:
            x = self.x_of(k * step)
            p.setPen(QColor(DS.TL_TICK))
            p.drawLine(QPointF(x, self.RULER - 10), QPointF(x, self.RULER))
            p.setPen(QColor(DS.TL_TICK_TEXT))
            p.drawText(QPointF(x + 4, 12), self.tc(k * step, frames=step < 1.0))
            p.setPen(QColor("#2C3540"))
            for sub in range(1, parts):
                xs = self.x_of(k * step + step * sub / parts)
                p.drawLine(QPointF(xs, self.RULER - 4), QPointF(xs, self.RULER))
            k += 1
        # main track: video + linked audio
        f.setPixelSize(11)
        p.setFont(f)
        sts, lift = self._disp_starts()
        for i, c in enumerate(self.clips):
            if i == lift or c.get("blank"):
                continue  # it floats under the mouse (drawn last) / a gap of the main track: empty
            d = Q_dur(c)
            x0, x1 = self.x_of(sts[i]), self.x_of(sts[i] + d)
            if x1 < r.left() - 5 or x0 > r.right() + 5:
                continue
            sel = self.csel == ("v", i) or ("v", id(c)) in self.msel
            vb = QRectF(x0, self.VID_Y, max(2.0, x1 - x0 - 1), self.VID_H)
            ab = QRectF(x0, self.AUD_Y, max(2.0, x1 - x0 - 1), self.AUD_H)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.COL_MAIN) if c["info"].get("has_video") else QColor("#3b2b52"))
            p.drawRoundedRect(vb, 4, 4)
            p.setBrush(QColor(self.COL_AUD))
            p.drawRoundedRect(ab, 4, 4)
            p.save()
            p.setClipRect(vb)
            img = self.thumbs.get((c["src"], round(c["in"], 1)))
            if img is not None and not img.isNull():
                self._strip_tiles(p, img, c["src"], c["in"], Q_speed(c), x0, x1, self.VID_Y + 2, self.VID_H - 4, r,
                                  bool(c["info"].get("image")))
            p.fillRect(QRectF(x0, self.VID_Y, vb.width(), 16), QColor(0, 0, 0, 150))
            p.setPen(QColor("#ffffff"))
            import os as _os
            p.drawText(QRectF(x0 + 5, self.VID_Y, vb.width() - 8, 16), Qt.AlignVCenter | Qt.TextSingleLine,
                       "%s%s%s  ·  %s" % ("🔗 " if c.get("grp") else "", "⧉ " if c.get("compound") else "",
                                         _os.path.basename(c["src"]), fmt_time(d, cs=False)))
            p.restore()
            p.save()
            p.setClipRect(ab)
            self._wave(p, c["src"], c["in"], c["out"], x0, self.AUD_Y, x1 - x0, self.AUD_H,
                       QColor(DS.TL_WAVE) if c["vol"] > 0 else QColor("#4a525c"), self.wave_k("main"))
            if c["info"].get("has_audio") and not c.get("detached"):
                self._paint_audio(p, c, ab, d)
            p.restore()
            self._paint_clip_marks(p, c, vb, d)
            p.setBrush(Qt.NoBrush)
            self._clip_edge(p, vb, sel)
            self._clip_edge(p, ab, sel)
            self._paint_trim_handles(p, vb, sel, "v", i)
            if c.get("off"):  # deactivated: greyed out, still in its place
                p.fillRect(vb, QColor(20, 20, 20, 170))
                p.fillRect(ab, QColor(20, 20, 20, 170))
                p.setPen(QColor("#bbbbbb"))
                p.drawText(vb, Qt.AlignCenter, "🚫")
            if c.get("trans"):
                # the transition's badge on the cut (a bow tie, like CapCut)
                bx = x0 + 10 if i == 0 else x0
                cy = self.VID_Y + self.VID_H / 2
                p.setPen(QPen(QColor("#ffffff"), 2) if self.tsel == i else QPen(QColor("#111"), 1))
                p.setBrush(QColor("#5DC387"))
                p.drawRoundedRect(QRectF(bx - 9, cy - 9, 18, 18), 4, 4)
                bt = QPainterPath(QPointF(bx - 5, cy - 5))
                bt.lineTo(bx + 5, cy + 5)
                bt.lineTo(bx + 5, cy - 5)
                bt.lineTo(bx - 5, cy + 5)
                bt.closeSubpath()
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#0d0d0d"))
                p.drawPath(bt)
        if lift is not None:
            self._paint_float(p, self.clips[lift])
        # extra audio track
        for j, a in enumerate(self.aclips):
            d = a["out"] - a["in"]
            x0, x1 = self.x_of(a["start"]), self.x_of(a["start"] + d)
            if x1 < r.left() - 5 or x0 > r.right() + 5:
                continue
            sel = self.csel == ("a", j) or ("a", id(a)) in self.msel
            if a.get("vt"):
                y = self.ov_y.get(int(a["vt"]))
                if y is None:
                    continue
                oh = self.row_h(int(a["vt"]))
                vb = QRectF(x0, y, max(4.0, x1 - x0 - 1), oh)
                col = self.track_col(a["vt"])
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                p.drawRoundedRect(vb, 4, 4)
                p.save()
                p.setClipRect(vb)
                img = self.thumbs.get((a["src"], round(a["in"], 1)))
                if img is not None and not img.isNull() and oh - 18 >= 4:
                    self._strip_tiles(p, img, a["src"], a["in"], Q_speed(a), x0, x1, y + 16, oh - 18, r,
                                      bool(a["info"].get("image")))
                p.fillRect(QRectF(x0, y, vb.width(), 15), col.darker(140))
                p.setPen(QColor("#ffffff"))
                import os as _os
                p.drawText(QRectF(x0 + 5, y, vb.width() - 8, 15), Qt.AlignVCenter | Qt.TextSingleLine,
                           "%s%s%s  ·  %s" % ("🔗 " if a.get("grp") else "", "⧉ " if a.get("compound") else "",
                                             _os.path.basename(a["src"]), fmt_time(a["out"] - a["in"], cs=False)))
                p.restore()
                self._paint_clip_marks(p, a, vb, Q_dur(a))
                p.setBrush(Qt.NoBrush)
                if sel:
                    self._clip_edge(p, vb, True)
                else:
                    p.setPen(QPen(col.lighter(150), 1))
                    p.drawRoundedRect(vb, 4, 4)
                self._paint_trim_handles(p, vb, sel, "a", j)
                if a.get("off"):
                    p.fillRect(vb, QColor(20, 20, 20, 170))
                    p.setPen(QColor("#bbbbbb"))
                    p.drawText(vb, Qt.AlignCenter, "🚫")
                if a.get("trans"):
                    # Show green bowtie transition badge on V2+ clip cut/start
                    vt_k = int(a["vt"])
                    touches_prev = any(
                        b is not a and int(b.get("vt") or 0) == vt_k
                        and abs((float(b["start"]) + Q_dur(b)) - float(a["start"])) <= 0.15
                        for b in self.aclips
                    )
                    bx = x0 if touches_prev else (x0 + 10)
                    cy = y + oh / 2
                    bsel = self.tsel == ("a", j)
                    p.setPen(QPen(QColor("#ffffff"), 2) if bsel else QPen(QColor("#111"), 1))
                    p.setBrush(QColor("#5DC387"))
                    p.drawRoundedRect(QRectF(bx - 9, cy - 9, 18, 18), 4, 4)
                    bt = QPainterPath(QPointF(bx - 5, cy - 5))
                    bt.lineTo(bx + 5, cy + 5)
                    bt.lineTo(bx + 5, cy - 5)
                    bt.lineTo(bx - 5, cy + 5)
                    bt.closeSubpath()
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor("#0d0d0d"))
                    p.drawPath(bt)
                from . import motion as _M
                an = a.get("anim") or {}
                if any(an.get(k, "none") != "none" for k in ("in", "out", "loop")):
                    p.setPen(QColor("#ffffff"))
                    p.drawText(QRectF(x1 - 20, y, 16, 15), Qt.AlignCenter, "✦")
                for kt in _M.key_times(a):  # keyframes: small diamonds at the bottom of the clip (drag to slide)
                    kx, ky = self.x_of(a["start"] + kt), y + oh - 6
                    dm = QPainterPath(QPointF(kx, ky - 5))
                    dm.lineTo(kx + 5, ky)
                    dm.lineTo(kx, ky + 5)
                    dm.lineTo(kx - 5, ky)
                    dm.closeSubpath()
                    hot = (self.adrag or {}).get("obj") is a and abs((self.adrag or {}).get("t", -9) - kt) < 0.002
                    p.setPen(QPen(QColor("#ffffff") if hot else QColor("#111"), 1.5 if hot else 1))
                    p.setBrush(QColor("#FFD84D"))
                    p.drawPath(dm)
                continue
            if a.get("sfx"):
                ab = QRectF(x0, self.SFX_Y, max(6.0, x1 - x0 - 1), self.SFX_H)
                p.setPen(QPen(QColor(DS.TL_SELECT) if sel else QColor(DS.TL_CLIP_EDGE), 2 if sel else 1))
                p.setBrush(QColor("#5b3a8f") if a["sfx"] == "auto" else QColor("#8f3a6e"))
                p.drawRoundedRect(ab, 3, 3)
                p.save()
                p.setClipRect(ab)
                p.setPen(QColor("#ffffff"))
                import os as _os
                nm = _os.path.splitext(_os.path.basename(a["src"]))[0].replace("-cc0-", " ").replace("-", " ")
                p.drawText(ab.adjusted(3, 0, -2, 0), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextSingleLine,
                           ("🔗 " if a.get("grp") else "") + "🔊 " + nm)
                self._paint_audio(p, a, ab, Q_dur(a))
                p.restore()
                self._paint_trim_handles(p, ab, sel, "a", j)
                continue
            ab = QRectF(x0, self.EXT_Y, max(2.0, x1 - x0 - 1), self.EXT_H)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#4a3410"))
            p.drawRoundedRect(ab, 4, 4)
            p.save()
            p.setClipRect(ab)
            self._wave(p, a["src"], a["in"], a["out"], x0, self.EXT_Y, x1 - x0, self.EXT_H, QColor("#c9902a"),
                       self.wave_k("ext"))
            p.setPen(QColor("#ffffff"))
            import os as _os
            p.drawText(QRectF(x0 + 4, self.EXT_Y, ab.width() - 8, 14), Qt.AlignLeft | Qt.TextSingleLine,
                       "%s♪ %s" % ("🔗 " if a.get("grp") else "", _os.path.basename(a["src"])))
            self._paint_audio(p, a, ab, Q_dur(a))
            p.restore()
            self._paint_clip_marks(p, a, ab, Q_dur(a))
            p.setBrush(Qt.NoBrush)
            self._clip_edge(p, ab, sel)
            self._paint_trim_handles(p, ab, sel, "a", j)
        # captions
        f.setPixelSize(12)
        p.setFont(f)
        for i, c in enumerate(self.caps):
            box = self._cap_rect(c)
            x0, x1 = box.left(), box.right()
            if x1 < r.left() - 5 or x0 > r.right() + 5:
                continue
            sel = i == self.sel or ("c", id(c)) in self.msel
            # caption clip: calm green body, brighter left edge, clear green outline when selected
            p.setPen(QPen(QColor(DS.TL_SELECT), 2) if sel else QPen(QColor("#24482F"), 1))
            p.setBrush(QColor(DS.TL_CAPTION_SEL) if sel else QColor(DS.TL_CAPTION))
            p.drawRoundedRect(box, 4, 4)
            p.fillRect(QRectF(box.left() + 1, box.top() + 2, 2.5, max(0.0, box.height() - 4)),
                       QColor(DS.ACCENT_GREEN) if sel else QColor("#2E7A45"))
            p.setPen(QColor("#ffffff") if sel else QColor("#E3F2E8"))
            p.drawText(box.adjusted(8, 2, -4, -2), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextSingleLine, C.text_of(c))
        # reorder / drop marker
        if self.cdrag and self.cdrag.get("ins") is not None:
            x = self.cdrag["ins"]
            p.setPen(QPen(QColor("#12DCEB"), 3))
            p.drawLine(QPointF(x, self.VID_Y - 2), QPointF(x, self.AUD_Y + self.AUD_H + 2))
        if self.drop_hint:
            kind, x, wpx, name = self.drop_hint
            cyan = QColor("#12DCEB")
            if kind == "trans":
                vt_k = int(wpx or 0)
                if vt_k > 0 and vt_k in self.ov_y:
                    yt = self.ov_y[vt_k]
                    yb = yt + self.row_h(vt_k)
                else:
                    yt, yb = self.VID_Y - 4, self.AUD_Y + self.AUD_H + 4
                p.setPen(QPen(cyan, 3))
                p.drawLine(QPointF(x, yt), QPointF(x, yb))
                cy = (yt + yb) / 2.0
                p.setPen(QPen(QColor("#ffffff"), 1.5))
                p.setBrush(cyan)
                p.drawRoundedRect(QRectF(x - 10, cy - 10, 20, 20), 5, 5)
                if name:
                    p.setPen(QColor("#ffffff"))
                    p.drawText(QRectF(x + 14, yt, 180, 20), Qt.AlignLeft | Qt.AlignVCenter, "⧓ " + name)
                kind = ""
            if kind.startswith("n"):
                k = int(kind[1:])
                yb = (self.ov_y[k - 1] - 2) if (k - 1) in self.ov_y else self.VID_Y - 3
                if k in self.ov_y and k <= self.ntracks:
                    yb = self.ov_y[k] + self.row_h(k) + 1
                p.setPen(Qt.NoPen)
                p.setBrush(cyan)
                p.drawRoundedRect(QRectF(x, yb - 3, max(24.0, wpx), 6), 3, 3)
                kind = ""
            if kind:
                if kind.startswith("bl"):
                    ln = int(kind[2:])
                    yy = self.BELOW_ITEMS_Y + ln * (self.ITEM_H + 2)
                    y0, y1 = yy, yy + self.ITEM_H
                elif kind.startswith("l"):
                    ln = int(kind[1:])
                    yy = self.ITEMS_Y + ln * (self.ITEM_H + 2)
                    y0, y1 = yy, yy + self.ITEM_H
                elif kind.startswith("o"):
                    k = int(kind[1:])
                    yy = self.ov_y.get(k, self.VID_Y)
                    y0, y1 = yy, yy + self.row_h(k)
                else:
                    y0, y1 = {"v": (self.VID_Y + 2, self.VID_Y + self.VID_H - 2),
                              "c": (self.CAP_Y, self.CAP_Y + self.CAP_H),
                              "s": (self.SFX_Y, self.SFX_Y + self.SFX_H)}.get(kind, (self.EXT_Y, self.EXT_Y + self.EXT_H))
                ghost = QRectF(x, y0 + 1, max(24.0, wpx), y1 - y0 - 2)
                p.setPen(QPen(cyan, 1.5, Qt.DashLine))
                p.setBrush(QColor(18, 220, 235, 55))
                p.drawRoundedRect(ghost, 4, 4)
                if name:
                    p.setPen(QColor("#ffffff"))
                    f0 = p.font()
                    f0.setPixelSize(11)
                    p.setFont(f0)
                    p.drawText(ghost.adjusted(6, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextSingleLine, name)
                p.setPen(QPen(cyan, 3))
                p.drawLine(QPointF(x, y0), QPointF(x, y1))
        sa = getattr(self, "snap_at", None)
        if sa is not None and (self.cdrag or self.idrag or self.drag or self.scrub):
            p.setPen(QPen(QColor(self.SNAP_COL), 1.5))  # the snapping guide
            p.drawLine(QPointF(self.x_of(sa), self.RULER), QPointF(self.x_of(sa), self.height()))
        if self.band and self.band[4:5] == [True]:  # the selection box
            p.setPen(QPen(ACCENT, 1, Qt.DashLine))
            p.setBrush(QColor(91, 255, 58, 38))
            p.drawRect(self._band_rect())

    def _paint_top(self, p, r):
        """Over everything: In / Out range, markers, blade line, preview-axis line, playhead."""
        self._paint_brain_marks(p)
        if self.markers:
            self._paint_markers(p)
        a, b = self.in_t, self.out_t
        if a is not None or b is not None:
            xa = self.x_of(a if a is not None else 0.0)
            xb = self.x_of(b if b is not None else max(self.duration, a or 0.0))
            p.fillRect(QRectF(xa, 0, max(1.0, xb - xa), self.RULER), QColor(0, 229, 255, 55))
            p.setPen(QPen(QColor("#00E5FF"), 1.5))
            for x, side in ((self.x_of(a), 1) if a is not None else (None, 0), (self.x_of(b), -1) if b is not None else (None, 0)):
                if x is None:
                    continue
                p.drawLine(QPointF(x, 0), QPointF(x, self.RULER))
                p.drawLine(QPointF(x, 1), QPointF(x + 6 * side, 1))
                p.drawLine(QPointF(x, self.RULER - 1), QPointF(x + 6 * side, self.RULER - 1))
                p.save()
                p.setPen(QPen(QColor(0, 229, 255, 90), 1, Qt.DashLine))
                p.drawLine(QPointF(x, self.RULER), QPointF(x, self.height()))
                p.restore()
        if self.mode == "blade" and self.blade_x is not None:
            p.setPen(QPen(QColor("#ff5252"), 1, Qt.DashLine))
            p.drawLine(QPointF(self.blade_x, self.RULER), QPointF(self.blade_x, self.height()))
        if self.preview_axis and self.hover_t is not None:
            x = self.x_of(self.hover_t)
            p.setPen(QPen(QColor("#FFD600"), 1.2))
            p.drawLine(QPointF(x, self.RULER), QPointF(x, self.height()))
        if getattr(self, "snap_at", None) is not None:
            sx = self.x_of(self.snap_at)
            p.save()
            p.setPen(QPen(QColor(32, 217, 91, 90), 4.0))
            p.drawLine(QPointF(sx, self.RULER), QPointF(sx, self.height()))
            p.setPen(QPen(QColor("#3EA76A"), 1.4, Qt.DashLine))
            p.drawLine(QPointF(sx, self.RULER), QPointF(sx, self.height()))
            p.restore()
        # playhead: CapCut-style razor-sharp white needle + emerald timecode pill
        x = self.x_of(self.t)
        col = QColor(DS.ACCENT_GREEN)
        p.setPen(QPen(QColor(255, 255, 255, 235), 1.6))
        p.drawLine(QPointF(x, 18), QPointF(x, self.height()))
        tc_txt = self.tc(self.t, frames=self.pps >= 60)
        f_tc = p.font()
        f_tc.setPixelSize(10)
        f_tc.setBold(True)
        p.setFont(f_tc)
        tw = max(62, p.fontMetrics().horizontalAdvance(tc_txt) + 14)
        pill = QRectF(max(2.0, x - tw / 2), 2, tw, 16)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(pill, 4, 4)
        p.drawPolygon([QPointF(x - 4.0, 18), QPointF(x + 4.0, 18), QPointF(x, 22.0)])
        p.setPen(QColor("#052210"))
        p.drawText(pill, Qt.AlignCenter, tc_txt)
        self._paint_trim_hud(p)

    def _paint_trim_handles(self, p, box, sel, kind, idx):
        """Draw CapCut-style left/right trim handle grips on selected or edge-hovered clips."""
        if box.width() < 10:
            return
        hc = getattr(self, "_hover_clip", None)
        hov_l = hc == (kind, idx, "l")
        hov_r = hc == (kind, idx, "r")
        cd = self.cdrag
        act_l = bool(cd and cd.get("kind") == kind and cd.get("i") == idx and cd.get("part") == "l")
        act_r = bool(cd and cd.get("kind") == kind and cd.get("i") == idx and cd.get("part") == "r")
        if not (sel or hov_l or hov_r or act_l or act_r):
            return
        hw = min(8.0, box.width() / 4.0)
        for is_left, active, hover in ((True, act_l, hov_l), (False, act_r, hov_r)):
            hx = box.left() + 0.5 if is_left else box.right() - hw - 0.5
            hr = QRectF(hx, box.top() + 1.5, hw, max(6.0, box.height() - 3.0))
            col = QColor(DS.ACCENT_GREEN) if (active or hover) else QColor("#EEF6FF")
            p.save()
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(hr, 2.5, 2.5)
            # subtle center grip line inside handle
            gx = hr.center().x()
            gy0, gy1 = hr.top() + hr.height() * 0.28, hr.bottom() - hr.height() * 0.28
            p.setPen(QPen(QColor("#061318"), 1.3))
            p.drawLine(QPointF(gx, gy0), QPointF(gx, gy1))
            if active:
                ex = box.left() if is_left else box.right()
                p.setPen(QPen(QColor(DS.ACCENT_GREEN), 2.0))
                p.drawLine(QPointF(ex, box.top() - 2), QPointF(ex, box.bottom() + 2))
            p.restore()

    def _paint_trim_hud(self, p):
        """Real-time timecode & duration pill displayed while trimming a clip edge."""
        d = self.cdrag
        if not d or not d.get("moved") or d.get("part") not in ("l", "r"):
            return
        lst = self.clips if d["kind"] == "v" else self.aclips
        if not (0 <= d["i"] < len(lst)):
            return
        c = lst[d["i"]]
        dur_s = Q_dur(c)
        if d["kind"] == "v":
            sts = self._starts()
            tl_s = sts[d["i"]]
            y_ref = self.VID_Y
        else:
            tl_s = c.get("start", 0.0)
            y_ref = self.ov_y.get(int(c["vt"]), self.VID_Y) if c.get("vt") else (self.SFX_Y if c.get("sfx") else self.EXT_Y)
        ex = self.x_of(tl_s if d["part"] == "l" else tl_s + dur_s)
        edge_t = c["in"] if d["part"] == "l" else c["out"]
        lbl = "%s %s  ·  Dur %s" % ("In" if d["part"] == "l" else "Out",
                                     self.tc(edge_t, frames=True), self.tc(dur_s, frames=True))
        f0 = p.font()
        f0.setPixelSize(11)
        f0.setBold(True)
        p.setFont(f0)
        tw = p.fontMetrics().horizontalAdvance(lbl) + 16
        rx = max(4.0, min(self.width() - tw - 4.0, ex - tw / 2.0))
        ry = max(self.RULER + 2.0, y_ref - 24.0)
        rc = QRectF(rx, ry, tw, 20.0)
        p.save()
        p.setPen(QPen(QColor(DS.ACCENT_GREEN), 1.2))
        p.setBrush(QColor(18, 26, 22, 235))
        p.drawRoundedRect(rc, 5, 5)
        p.setPen(QColor("#E8FAFF"))
        p.drawText(rc, Qt.AlignCenter, lbl)
        p.restore()

    def _cap_rect(self, c):
        x0, x1 = self.x_of(c["s"]), self.x_of(c["e"])
        w = max(2.0, x1 - x0 - 1)
        vt = c.get("vtrack")
        if vt is not None:
            vtk = int(vt)
            if vtk == 0:
                return QRectF(x0, self.VID_Y + 4, w, max(self.ITEM_H, min(self.VID_H - 8, 28)))
            if vtk == -1:
                return QRectF(x0, self.EXT_Y + 4, w, max(self.ITEM_H, min(self.AUD_H - 8, 28)))
            if vtk == -2:
                return QRectF(x0, self.SFX_Y + 4, w, max(self.ITEM_H, min(self.SFX_H - 8, 28)))
            yy = self.ov_y.get(vtk, self.VID_Y)
            return QRectF(x0, yy + 4, w, max(self.ITEM_H, min(self.row_h(vtk) - 8, 28)))
        if c.get("below_cap"):
            bl = self.below_lanes.get(id(c), int(c.get("lane") or 0))
            return QRectF(x0, self.BELOW_ITEMS_Y + bl * (self.ITEM_H + 2), w, self.ITEM_H)
        if c.get("lane") is not None:
            ln = self.lanes.get(id(c), int(c["lane"]))
            return QRectF(x0, self.ITEMS_Y + ln * (self.ITEM_H + 2), w, self.ITEM_H)
        return QRectF(x0, self.CAP_Y, w, self.CAP_H)

    def _word_at_x(self, c, px):
        t = self.t_of(px)
        ws = c.get("words") or []
        for wi, w in enumerate(ws):
            if float(w.get("s", 0.0)) - 0.05 <= t <= float(w.get("e", 0.0)) + 0.05:
                return wi
        if ws:
            return min(range(len(ws)), key=lambda k: abs((ws[k]["s"] + ws[k]["e"]) * 0.5 - t))
        return -1

    # ------------------------------------------------------------------ hit tests
    def _hit(self, pos):
        for i, c in enumerate(self.caps):
            box = self._cap_rect(c)
            if not (box.top() - 1 <= pos.y() <= box.bottom() + 1):
                continue
            x0, x1 = box.left(), box.right() + 1.0
            if x0 - 4 <= pos.x() <= x1 + 4:
                if abs(pos.x() - x0) <= 6:
                    return i, "l"
                if abs(pos.x() - x1) <= 6:
                    return i, "r"
                if x0 <= pos.x() <= x1:
                    return i, "m"
        return -1, None

    def _row(self, y):
        for k, yy in self.ov_y.items():
            if yy - 1 <= y <= yy + self.row_h(k) + 1:
                return "o%d" % k
        if self.VID_Y <= y <= self.AUD_Y + self.AUD_H:
            return "v"
        if self.EXT_Y - 2 <= y < self.SFX_Y - 1:
            return "a"
        if self.SFX_Y - 1 <= y <= self.SFX_Y + self.SFX_H + 4:
            return "s"
        if self.CAP_Y <= y <= self.CAP_Y + self.CAP_H:
            return "c"
        if self.nlanes and self.ITEMS_Y - 2 <= y < self.CAP_Y:
            return "i"
        return ""

    def _hit_trans_ex(self, pos):
        """Return (kind, idx) for V1 ('v') or V2+ ('a') transition badge under pos, else (None, -1)."""
        cy = self.VID_Y + self.VID_H / 2
        if abs(pos.y() - cy) <= 11:
            sts = self._starts()
            for i, c in enumerate(self.clips):
                if c.get("trans"):
                    bx = self.x_of(sts[i]) + (10 if i == 0 else 0)
                    if abs(pos.x() - bx) <= 11:
                        return "v", i
        for j, a in enumerate(self.aclips):
            vt_k = int(a.get("vt") or 0)
            if not vt_k or not a.get("trans") or vt_k not in self.ov_y:
                continue
            y = self.ov_y[vt_k]
            oh = self.row_h(vt_k)
            cy_o = y + oh / 2
            if abs(pos.y() - cy_o) <= 11:
                touches_prev = any(
                    b is not a and int(b.get("vt") or 0) == vt_k
                    and abs((float(b["start"]) + Q_dur(b)) - float(a["start"])) <= 0.15
                    for b in self.aclips
                )
                bx = self.x_of(a["start"]) + (0 if touches_prev else 10)
                if abs(pos.x() - bx) <= 11:
                    return "a", j
        return None, -1

    def _hit_trans(self, pos):
        """Index of the V1 clip whose transition badge is under pos (its cut), else -1."""
        k, i = self._hit_trans_ex(pos)
        return i if k == "v" else -1

    def _hit_clip(self, pos):
        row = self._row(pos.y())
        x = pos.x()
        if row == "v":
            sts = self._starts()
            spans = [(self.x_of(sts[i]), self.x_of(sts[i] + Q_dur(c))) for i, c in enumerate(self.clips)]
            for tol in (0, 4):  # inside a clip first, then just next to one
                for i, (x0, x1) in enumerate(spans):
                    if self.clips[i].get("blank"):
                        continue
                    if x0 - tol <= x <= x1 + tol:
                        sel = self.csel == ("v", i)
                        e = min(9.0 if sel else 7.0, max(2.0, (x1 - x0) / 3.5))
                        part = "l" if x - x0 <= e else ("r" if x1 - x <= e else "m")
                        return "v", i, part
        elif row in ("a", "s") or row.startswith("o"):
            for j in range(len(self.aclips) - 1, -1, -1):
                a = self.aclips[j]
                if row.startswith("o"):
                    if int(a.get("vt") or 0) != int(row[1:]):
                        continue
                elif a.get("vt") or bool(a.get("sfx")) != (row == "s"):
                    continue
                x0, x1 = self.x_of(a["start"]), self.x_of(a["start"] + Q_dur(a))
                if x0 - 4 <= x <= x1 + 4:
                    sel = self.csel == ("a", j)
                    e = min(9.0 if sel else 7.0, max(2.0, (x1 - x0) / 3.5))
                    part = "l" if x - x0 <= e else ("r" if x1 - x <= e else "m")
                    return "a", j, part
        return "", -1, None

    # ------------------------------------------------------------------ mouse
    def _near_head(self, pos):
        return abs(pos.x() - self.x_of(self.t)) <= 7 or pos.y() <= self.RULER

    def _head_grab(self, pos):
        """Would a press here grab the playhead? Always on the ruler; on a track only near the line, never on a
        clip's / caption's trim edge, and over a clip / caption body only right on the line (4 px), so a press
        next to the playhead on a clip still drags that clip."""
        if pos.y() <= self.RULER:
            return True
        if not self._near_head(pos):
            return False
        cp, tp = self._hit_clip(pos)[2], self._hit(pos)[1]
        if cp in ("l", "r") or tp in ("l", "r"):
            return False
        if cp == "m" or tp == "m":
            return abs(pos.x() - self.x_of(self.t)) <= 4
        return True

    def mousePressEvent(self, e):
        if self.duration <= 0 and not self.clips and not self.aclips:
            return
        pos = e.position()
        if e.button() != Qt.LeftButton:
            return
        mods = e.modifiers()
        self._hover_off()
        bm = self.brain_mark_at(pos) if self.brain_marks else None
        if bm is not None:  # a Brain mark's tag: go there, or cut that place
            self.brain_mark_clicked.emit(*bm)
            return
        mk = self._marker_at(pos) if pos.y() <= self.RULER else None
        if mk is not None:  # a marker on the ruler: pick it, drag to move it
            self.mk_sel = mk
            self.mkdrag = dict(n=mk, x=pos.x(), t0=self.markers[mk]["t"], moved=False)
            self.update()
            return
        if self.mk_sel is not None:
            self.mk_sel = None
            self.update()
        kind, it, part = self._hit_item(pos) if pos.y() > self.RULER else (None, None, None)
        # grab the playhead (or the ruler) and drag it. Over a clip or caption the playhead still wins, unless the
        # press is on that clip's / caption's trim edge (so edges stay trimmable where the playhead stands)
        if it is None and self._head_grab(pos):
            self.scrub = True
            self.setCursor(Qt.SizeHorCursor)
            self.seek.emit(min(self.duration, self.snap_point(self.t_of(pos.x()))))
            self.update()
            return
        if self.mode == "blade" and it is None:  # blade: the clicked clip is cut right there
            t = self.frame_t(self.t_of(pos.x()))
            i, _ = self._hit(pos)
            if i >= 0:
                if not self.locked("cap"):
                    self.blade.emit("c", i, t)
                return
            k2, j2, _ = self._hit_clip(pos)
            if j2 >= 0 and not self.locked("main" if k2 == "v" else self._akey(self.aclips[j2])):
                self.blade.emit(k2, j2, t)
            return
        if self.mode in ("left", "right") and it is None:  # select everything left / right of the click
            self.select_side(self.t_of(pos.x()), self.mode, bool(mods & (Qt.ControlModifier | Qt.ShiftModifier)))
            return
        if it is not None:
            self.isel = (kind, it)
            self.csel = ("", -1)
            self.sel = -1
            self.item_picked.emit(kind, it["id"])
            a, b = self.it_span(kind, it)
            self.idrag = dict(kind=kind, it=it, part=part, x=pos.x(), y=pos.y(), a=a, b=b,
                              lane=(self.below_lanes.get(id(it), 0) if it.get("below_cap") else self.lanes.get(id(it), 0)),
                              below_cap=bool(it.get("below_cap")), vtrack=it.get("vtrack"),
                              orig_lane=it.get("lane"), orig_vtrack=it.get("vtrack"), moved=False)
            self.update()
            return
        self.isel = None
        add = bool(e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier))
        i, part = self._hit(pos)
        if i >= 0 and add:  # Ctrl / Shift + click: mark it too (or take it out)
            self._toggle_mark("c", self.caps[i])
            return
        if i >= 0:
            self.clear_marks()
            self.sel = i
            self.selected.emit(i)
            c = self.caps[i]
            if self.locked("cap"):  # a locked track: select only
                self.update()
                return
            self.drag = dict(i=i, part=part, x=pos.x(), y=pos.y(), s=c["s"], e=c["e"],
                             word_idx=self._word_at_x(c, pos.x()), orig_lane=c.get("lane"),
                             to_lane=None, extract_word=False, moved=False)
            self.update()
            return
        ah = self._hit_audio(pos) if self.mode == "select" and not (
            mods & (Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier)) else None
        if ah is not None:  # volume line / fade dot / keyframe diamond
            from . import motion as _M
            import copy as _cp
            self.clear_marks()
            self.csel = (ah["kind"], ah["i"])
            self.clip_selected.emit(ah["kind"], ah["i"])
            o = ah["obj"]
            self.adrag = dict(ah, px=pos.x(), py=pos.y(), moved=False,
                              v0=_M.vol_at(o, (pos.x() - ah["x0"]) / self.pps),
                              kf0=_cp.deepcopy((o.get("kf") or {}).get("vol")))
            self.update()
            return
        tk, ti = self._hit_trans_ex(pos)
        if tk is not None and ti >= 0:
            self.tsel = ti if tk == "v" else ("a", ti)
            self.csel = (tk, ti)
            self.clip_selected.emit(tk, ti)
            if tk == "v":
                self.trans_clicked.emit(ti)
            self.trans_obj_clicked.emit(tk, ti)
            self.update()
            return
        self.tsel = -1
        kind, j, part = self._hit_clip(pos)
        ctrl = bool(mods & Qt.ControlModifier)
        if j >= 0 and (mods & Qt.ShiftModifier):
            self._toggle_mark(kind, self.clips[j] if kind == "v" else self.aclips[j])
            return
        if j >= 0:
            src = self.clips[j] if kind == "v" else self.aclips[j]
            locked = self.locked("main" if kind == "v" else self._akey(src))
            if ctrl and locked:
                self._toggle_mark(kind, src)
                return
            group = None
            vgroup = None
            multi_drag = (part == "m" and self.marked(kind, src) and len(self.msel) > 1)
            if src.get("grp") and not ctrl:  # a grouped clip: the whole group is picked and moves together
                g = src["grp"]
                self.msel = {(k, id(o)) for k, o in self._pool() if o.get("grp") == g}
                self._emit_marks()
                multi_drag = (part == "m" and len(self.msel) > 1)
            if multi_drag:
                # several marked clips dragged: keep selection and move all marked clips together
                sts = self._starts()
                vgroup = [(c, sts[idx]) for idx, c in enumerate(self.clips)
                          if not c.get("blank") and self.marked("v", c) and not self.locked("main")]
                group = [(a, a["start"]) for k, a in self.selection() if k == "a" and not self._obj_locked("a", a)]
            elif not ctrl and not src.get("grp"):
                self.clear_marks()
            if not ctrl:  # Ctrl + click marks it on release; the picked clip stays the one before
                self.csel = (kind, j)
                self.clip_selected.emit(kind, j)
            if locked:
                self.update()
                return
            tl_s0 = self._starts()[j] if kind == "v" else src.get("start", 0.0)
            tl_e0 = tl_s0 + Q_dur(src)
            self.cdrag = dict(kind=kind, i=j, part=part, x=pos.x(), y=pos.y(), moved=False, ins=None, cid=src.get("id"),
                              inp=src["in"], out=src["out"], start=src.get("start", 0.0), vt=src.get("vt"),
                              tl_s0=tl_s0, tl_e0=tl_e0,
                              ctrl_toggle=ctrl,  # Ctrl + click (no drag) = mark it; Ctrl + drag = no snapping
                              dup=bool(mods & Qt.AltModifier) and part == "m")  # Alt + drag = drag a copy
            cgroup = [(c, c["s"], c["e"]) for k, c in self.selection() if k == "c" and not self.locked("cap")] \
                if multi_drag else []
            if multi_drag and (len(vgroup or []) + len(group or []) > 1 or cgroup):
                if vgroup:
                    self.cdrag["vgroup"] = vgroup
                if group:
                    self.cdrag["group"] = group
                if cgroup:
                    self.cdrag["cgroup"] = cgroup
                self.cdrag["dup"] = False
        else:
            add = bool(mods & (Qt.ControlModifier | Qt.ShiftModifier))
            # an empty spot: drag a box to mark several items (CapCut); a plain click moves the playhead there
            if not add:
                if self._row(pos.y()) in ("v", "a", "s") or self._row(pos.y()).startswith("o"):
                    self.csel = ("", -1)
                    self.clip_selected.emit("", -1)
                self.clear_marks()
            self.band = [pos.x(), pos.y(), pos.x(), pos.y(), False]
            self.band_base = set(self.msel)
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self.mkdrag:
            md = self.mkdrag
            if not md["moved"]:
                if abs(pos.x() - md["x"]) < 3:
                    return
                md["moved"] = True
                self.markers_about.emit()
            m = self.markers[md["n"]]
            m["t"] = round(max(0.0, self.frame_t(self.snap_move(md["t0"] + (pos.x() - md["x"]) / self.pps,
                                                               float(m.get("d") or 0.0)))), 3)
            self._autoscroll(pos.x())
            self.update()
            return
        if self.adrag:
            self._audio_drag(pos, e.globalPosition())
            return
        if self.band:
            b = self.band
            b[2], b[3] = pos.x(), pos.y()
            if not b[4] and abs(b[2] - b[0]) + abs(b[3] - b[1]) >= 5:
                b[4] = True
            if b[4]:
                self._band_pick()
                self._autoscroll(pos.x())
                self.update()
            return
        if self.scrub:
            self.seek.emit(max(0.0, min(self.duration, self.snap_point(self.t_of(pos.x())))))
            self._autoscroll(pos.x())
            self.update()
            return
        if self.cdrag:
            self._clip_drag(pos)
            return
        if self.idrag:
            d = self.idrag
            dt = (pos.x() - d["x"]) / self.pps
            if not d["moved"]:
                if abs(pos.x() - d["x"]) < 3 and abs(pos.y() - d.get("y", pos.y())) < 3:
                    return
                d["moved"] = True
                self.items_about.emit()
            a, b, end = d["a"], d["b"], max(self.duration, d["b"])
            if d["part"] == "m":
                # Keep horizontal position exact during purely vertical drags (< 6px horizontal jitter)
                if abs(pos.x() - d["x"]) < 6:
                    a, b = d["a"], d["b"]
                else:
                    a = max(0.0, min(end - (b - a), self.snap_move(a + dt, b - a)))
                    b = a + (d["b"] - d["a"])

                ov_top = min(self.ov_y.values()) if self.ov_y else self.VID_Y
                if pos.y() >= self.SFX_Y:
                    d["invalid_drop"] = False
                    self.setCursor(Qt.ClosedHandCursor)
                    d["below_cap"] = False
                    d["insert_top"] = False
                    d["insert_vtrack"] = None
                    self.lanes.pop(id(d["it"]), None)
                    self.below_lanes.pop(id(d["it"]), None)
                    d["it"].pop("below_cap", None)
                    d["it"].pop("lane", None)
                    d["vtrack"] = -2
                    d["it"]["vtrack"] = -2
                    self.drop_hint = ("s", self.x_of(a), max(16.0, (b - a) * self.pps), "")
                elif pos.y() >= self.EXT_Y - 2:
                    d["invalid_drop"] = False
                    self.setCursor(Qt.ClosedHandCursor)
                    d["below_cap"] = False
                    d["insert_top"] = False
                    d["insert_vtrack"] = None
                    self.lanes.pop(id(d["it"]), None)
                    self.below_lanes.pop(id(d["it"]), None)
                    d["it"].pop("below_cap", None)
                    d["it"].pop("lane", None)
                    d["vtrack"] = -1
                    d["it"]["vtrack"] = -1
                    self.drop_hint = ("a", self.x_of(a), max(16.0, (b - a) * self.pps), "")
                elif pos.y() >= ov_top:
                    # Compatible visual video track: V1 (VID_Y), V2+ (ov_y[k]), OR between-track insertion ("n%d")
                    d["invalid_drop"] = False
                    self.setCursor(Qt.ClosedHandCursor)
                    d["below_cap"] = False
                    d["insert_top"] = False
                    d["insert_vtrack"] = None
                    self.lanes.pop(id(d["it"]), None)
                    self.below_lanes.pop(id(d["it"]), None)
                    d["it"].pop("below_cap", None)
                    d["it"].pop("lane", None)
                    # Check if hovering right on a seam between tracks (e.g. between V2 and V1 -> insert V3!)
                    seam_k = None
                    if self.ntracks >= 1:
                        if abs(pos.y() - self.VID_Y) <= 7.0:
                            seam_k = 1
                        else:
                            for kk in range(2, self.ntracks + 1):
                                if kk in self.ov_y and abs(pos.y() - (self.ov_y[kk] + self.row_h(kk))) <= 7.0:
                                    seam_k = kk
                                    break
                    if seam_k is not None:
                        d["insert_vtrack"] = seam_k
                        d["vtrack"] = seam_k
                        hint_key = "n%d" % seam_k
                    elif pos.y() >= self.VID_Y:
                        vt_tgt = 0
                        hint_key = "v"
                        d["vtrack"] = vt_tgt
                        d["it"]["vtrack"] = vt_tgt
                    else:
                        vt_tgt = min(self.ov_y, key=lambda kk: abs((self.ov_y[kk] + self.row_h(kk) * 0.5) - pos.y()))
                        hint_key = "o%d" % vt_tgt
                        d["vtrack"] = vt_tgt
                        d["it"]["vtrack"] = vt_tgt
                    new_n = (max(self.lanes.values()) + 1) if self.lanes else 0
                    new_nb = (max(self.below_lanes.values()) + 1) if self.below_lanes else 0
                    if new_n != self.nlanes or new_nb != self.nbelow_lanes:
                        self.nlanes, self.nbelow_lanes = new_n, new_nb
                        self.relayout()
                    self.drop_hint = (hint_key, self.x_of(a), max(16.0, (b - a) * self.pps), "")
                elif pos.y() >= self.CAP_Y + self.CAP_H * 0.5:
                    d["invalid_drop"] = False
                    self.setCursor(Qt.ClosedHandCursor)
                    d["vtrack"] = None
                    d["it"].pop("vtrack", None)
                    d["below_cap"] = True
                    d["insert_top"] = False
                    self.lanes.pop(id(d["it"]), None)
                    other_bl = max((ln for oid, ln in self.below_lanes.items() if oid != id(d["it"])), default=-1)
                    raw_bl = int((pos.y() - self.BELOW_ITEMS_Y) // (self.ITEM_H + 2))
                    target_bl = max(0, min(other_bl + 1, raw_bl))
                    d["lane"] = target_bl
                    d["it"]["below_cap"] = True
                    d["it"]["lane"] = target_bl
                    self.below_lanes[id(d["it"])] = target_bl
                    new_n = (max(self.lanes.values()) + 1) if self.lanes else 0
                    new_nb = max(other_bl, target_bl) + 1
                    if new_n != self.nlanes or new_nb != self.nbelow_lanes:
                        self.nlanes, self.nbelow_lanes = new_n, new_nb
                        self.relayout()
                    self.drop_hint = ("bl%d" % target_bl, self.x_of(a), max(16.0, (b - a) * self.pps), "")
                elif pos.y() < self.ITEMS_Y - 4 and self.nlanes > 0:
                    d["invalid_drop"] = False
                    self.setCursor(Qt.ClosedHandCursor)
                    d["vtrack"] = None
                    d["it"].pop("vtrack", None)
                    d["below_cap"] = False
                    d["it"].pop("below_cap", None)
                    self.below_lanes.pop(id(d["it"]), None)
                    d["insert_top"] = True
                    d["lane"] = 0
                    self.drop_hint = ("l0", self.x_of(a), max(16.0, (b - a) * self.pps), "↑ New Top Layer")
                else:
                    d["invalid_drop"] = False
                    self.setCursor(Qt.ClosedHandCursor)
                    d["vtrack"] = None
                    d["it"].pop("vtrack", None)
                    d["below_cap"] = False
                    d["it"].pop("below_cap", None)
                    self.below_lanes.pop(id(d["it"]), None)
                    d["insert_top"] = False
                    other_al = max((ln for oid, ln in self.lanes.items() if oid != id(d["it"])), default=-1)
                    raw_lane = int((pos.y() - self.ITEMS_Y) // (self.ITEM_H + 2))
                    target_lane = max(0, min(other_al + 1, raw_lane))
                    d["lane"] = target_lane
                    d["it"]["lane"] = target_lane
                    self.lanes[id(d["it"])] = target_lane
                    new_n = max(other_al, target_lane) + 1
                    new_nb = (max(self.below_lanes.values()) + 1) if self.below_lanes else 0
                    if new_n != self.nlanes or new_nb != self.nbelow_lanes:
                        self.nlanes, self.nbelow_lanes = new_n, new_nb
                        self.relayout()
                    self.drop_hint = ("l%d" % target_lane, self.x_of(a), max(16.0, (b - a) * self.pps), "")
            elif d["part"] == "l":
                a = max(0.0, min(b - 0.1, self.snap_move(a + dt, 0)))
            else:
                b = max(a + 0.1, min(end + 30, self.snap_move(b + dt, 0)))
            self.it_set(d["kind"], d["it"], a, b)
            self._autoscroll(pos.x())
            self.update()
            return
        if not self.drag:
            self._hover(pos)
            if self.mode == "blade":
                self.blade_x = pos.x() if pos.y() > self.RULER else None
                self.setCursor(self._razor() if pos.y() > self.RULER else Qt.SizeHorCursor)
                self.update()
                return
            if self.mode in ("left", "right"):
                self.setCursor(Qt.SplitHCursor if pos.y() > self.RULER else Qt.SizeHorCursor)
                return
            if self._marker_at(pos) is not None:
                self.setCursor(Qt.PointingHandCursor)
                return
            ah = self._hit_audio(pos)
            if ah is not None:
                self.setCursor(Qt.SizeVerCursor if ah["part"] == "vol" else Qt.SizeHorCursor)
                return
            k0, it0, part0 = self._hit_item(pos)
            if it0 is not None:
                self.setCursor(Qt.SizeHorCursor if part0 in ("l", "r") else Qt.OpenHandCursor)
                return
            if self._head_grab(pos):
                self.setCursor(Qt.SizeHorCursor)
                return
            i, part = self._hit(pos)
            nhov = None
            if i < 0:
                hk, hj, part = self._hit_clip(pos)
                if hj >= 0 and part in ("l", "r"):
                    nhov = (hk, hj, part)
            if nhov != getattr(self, "_hover_clip", None):
                self._hover_clip = nhov
                self.update()
            self.setCursor(Qt.SizeHorCursor if part in ("l", "r") else
                           (Qt.OpenHandCursor if part == "m" else Qt.ArrowCursor))
            return
        d = self.drag
        dt = (pos.x() - d["x"]) / self.pps
        if abs(dt) * self.pps < 3 and abs(pos.y() - d.get("y", pos.y())) < 3 and not d["moved"]:
            return
        if not d["moved"]:
            self.about_to_edit.emit()
            d["moved"] = True
        i = d["i"]
        c = self.caps[i]
        on_lane = c.get("lane") is not None or c.get("vtrack") is not None or (d.get("to_lane") is not None and d["to_lane"] >= 0) or (d.get("to_vtrack") is not None)
        prev_e = self.caps[i - 1]["e"] if i > 0 and self.caps[i - 1].get("lane") is None and not on_lane else 0.0
        next_s = self.caps[i + 1]["s"] if i + 1 < len(self.caps) and self.caps[i + 1].get("lane") is None and not on_lane else max(self.duration, d["e"]) + 30.0
        s, en = d["s"], d["e"]
        if d["part"] == "m":
            dt = self.snap_move(s + dt, en - s) - s
            dt = max(prev_e - s, min(next_s - en, dt))
            s, en = max(0.0, s + dt), max(0.1, en + dt)
            dragged_up_from_cap = (self.nlanes == 0 and (d.get("y", pos.y()) - pos.y()) >= 14)
            if pos.y() < self.CAP_Y - 2 or dragged_up_from_cap:
                insert_top = (pos.y() < self.ITEMS_Y - 4 and self.nlanes > 0)
                if insert_top:
                    target_lane = 0
                else:
                    raw_lane = int((pos.y() - self.ITEMS_Y) // (self.ITEM_H + 2))
                    target_lane = max(0, min(self.nlanes, raw_lane))
                d["insert_top"] = insert_top
                if (e.modifiers() & (Qt.AltModifier | Qt.ShiftModifier)) and d.get("word_idx", -1) >= 0 and len(c.get("words") or []) > 1:
                    d["extract_word"] = True
                    d["to_lane"] = target_lane
                    w = c["words"][d["word_idx"]]
                    wtxt = (w.get("t") or "").strip()
                    lbl = ("↑ Word: " if insert_top else "Word: ") + wtxt
                    self.drop_hint = ("l%d" % target_lane, self.x_of(w["s"]), max(24.0, (w["e"] - w["s"]) * self.pps), lbl)
                    self._autoscroll(pos.x())
                    self.update()
                    return
                d["extract_word"] = False
                d["to_vtrack"] = None
                d["below_cap"] = False
                c.pop("vtrack", None)
                c.pop("below_cap", None)
                d["to_lane"] = target_lane
                c["lane"] = target_lane
                self.lanes[id(c)] = target_lane
                if target_lane >= self.nlanes:
                    self.nlanes = target_lane + 1
                    self.relayout()
                self.drop_hint = ("l%d" % target_lane, self.x_of(s), max(24.0, (en - s) * self.pps),
                                  "↑ New Top Layer" if insert_top else "")
            elif self.CAP_Y - 2 <= pos.y() <= self.CAP_Y + self.CAP_H + 6:
                d["insert_top"] = False
                d["extract_word"] = False
                d["to_vtrack"] = None
                d["below_cap"] = False
                d["to_lane"] = -1
                c.pop("vtrack", None)
                c.pop("below_cap", None)
                c.pop("lane", None)
                self.drop_hint = ("c", self.x_of(s), max(24.0, (en - s) * self.pps), "") if (d.get("orig_lane") is not None or c.get("vtrack") is not None) else None
            else:
                d["insert_top"] = False
                d["extract_word"] = False
                vt_tgt = self._vtrack_at_y(pos.y())
                if vt_tgt is not None:
                    d["to_vtrack"] = vt_tgt
                    d["to_lane"] = None
                    d["below_cap"] = False
                    c["vtrack"] = vt_tgt
                    c.pop("below_cap", None)
                    c.pop("lane", None)
                    self.lanes.pop(id(c), None)
                    self.below_lanes.pop(id(c), None)
                    hkey = "s" if vt_tgt == -2 else ("a" if vt_tgt == -1 else ("v" if vt_tgt == 0 else "o%d" % vt_tgt))
                    self.drop_hint = (hkey, self.x_of(s), max(24.0, (en - s) * self.pps), "")
                else:
                    d["to_vtrack"] = None
                    c.pop("vtrack", None)
                    other_bl = max((ln for oid, ln in self.below_lanes.items() if oid != id(c)), default=-1)
                    raw_bl = int((pos.y() - self.BELOW_ITEMS_Y) // (self.ITEM_H + 2))
                    target_bl = max(0, min(other_bl + 1, raw_bl))
                    d["below_cap"] = True
                    d["to_lane"] = target_bl
                    c["below_cap"] = True
                    c["lane"] = target_bl
                    self.below_lanes[id(c)] = target_bl
                    if target_bl >= self.nbelow_lanes:
                        self.nbelow_lanes = target_bl + 1
                        self.relayout()
                    self.drop_hint = ("bl%d" % target_bl, self.x_of(s), max(24.0, (en - s) * self.pps), "")
        elif d["part"] == "l":
            s = max(prev_e, min(en - 0.1, s + dt))
        else:
            en = min(next_s, max(s + 0.1, en + dt))
        C.retime(c, s, en)
        self._autoscroll(pos.x())
        self.update()

    def _make_dup(self, d):
        """Alt + drag: a copy stays where the clip was, the clip itself is dragged away."""
        import copy as _cp
        from . import sequence as _Q
        lst = self.clips if d["kind"] == "v" else self.aclips
        cp = _cp.deepcopy(lst[d["i"]])
        cp["id"] = _Q.new_id()
        cp.pop("grp", None)
        lst.insert(d["i"], cp)
        d["i"] += 1
        if d["kind"] == "v" and not self.snap:  # magnet off: the clips after it keep their time
            n = d["i"] + 1
            if n < len(self.clips) and self.clips[n].get("blank"):
                b = self.clips[n]
                self._set_blank(b, max(0.0, (b["out"] - b["in"]) - Q_dur(cp)))
        self.csel = (d["kind"], d["i"])
        self.dup_made.emit()

    @staticmethod
    def _set_blank(b, length):
        b["in"], b["out"] = 0.0, max(0.0, length)
        b.setdefault("info", {})["duration"] = b["out"]

    def _trim_gap(self, d):
        """Magnet off, trimming a main-track clip: the gap next to that edge takes up the change (one is made)."""
        i = d["i"]
        if d["part"] == "r":
            if i + 1 >= len(self.clips):
                return  # the last clip: nothing after it to keep in place
            if not self.clips[i + 1].get("blank"):
                b = Q_blank(0.02)
                self._set_blank(b, 0.0)
                self.clips.insert(i + 1, b)
            d["gap"] = i + 1
        else:
            if i == 0 or not self.clips[i - 1].get("blank"):
                b = Q_blank(0.02)
                self._set_blank(b, 0.0)
                self.clips.insert(i, b)
                d["i"] = i = i + 1
            d["gap"] = i - 1
        g = self.clips[d["gap"]]
        d["gap0"] = g["out"] - g["in"]

    def _razor(self):
        """The blade cursor."""
        cur = getattr(self, "_razor_cur", None)
        if cur is None:
            from PySide6.QtGui import QCursor
            pm = QPixmap(26, 26)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor("#000000"), 3))
            p.drawLine(QPointF(13, 1), QPointF(13, 25))
            p.setPen(QPen(QColor("#ffffff"), 1.4))
            p.drawLine(QPointF(13, 1), QPointF(13, 25))
            f = p.font()
            f.setPixelSize(13)
            p.setFont(f)
            p.setPen(QColor("#ff5252"))
            p.drawText(QRectF(14, 0, 12, 14), Qt.AlignCenter, "✂")
            p.end()
            cur = self._razor_cur = QCursor(pm, 13, 13)
        return cur

    def select_side(self, t, side, add=False):
        """Select leftward ([) / rightward (]): every clip on the unlocked tracks that starts left of t /
        reaches right of t."""
        ids = set(self.msel) if add else set()
        sts = self._starts()
        spans = [("v", c, sts[i], sts[i] + Q_dur(c)) for i, c in enumerate(self.clips) if not c.get("blank")] + \
            [("a", a, a["start"], a["start"] + Q_dur(a)) for a in self.aclips] + \
            [("c", c, c["s"], c["e"]) for c in self.caps]
        for k, o, s, e in spans:
            if self._obj_locked(k, o):
                continue
            if (side == "left" and s < t - 1e-6) or (side == "right" and e > t + 1e-6):
                ids.add((k, id(o)))
        self.msel = ids
        self._emit_marks()
        self.update()

    def _hover(self, pos):
        """Preview axis: over a clip the player shows that frame (the playhead stays)."""
        if not self.preview_axis or self.cdrag or self.idrag or self.drag or self.band or self.scrub:
            return
        on = pos.y() > self.RULER and (self._hit(pos)[0] >= 0 or self._hit_clip(pos)[1] >= 0)
        if on:
            t = min(self.duration, self.t_of(pos.x()))
            if t != self.hover_t:
                self.hover_t = t
                self.hover_preview.emit(t)
                self.update()
        else:
            self._hover_off()

    def _hover_off(self):
        if self.hover_t is not None:
            self.hover_t = None
            self.hover_preview.emit(-1.0)
            self.update()

    def leaveEvent(self, e):
        self._hover_off()
        if getattr(self, "_hover_clip", None) is not None:
            self._hover_clip = None
            self.update()
        if self.blade_x is not None:
            self.blade_x = None
            self.update()

    def set_mode(self, mode):
        self.mode = mode if mode in ("select", "blade", "left", "right") else "select"
        self.blade_x = None
        self.setCursor(Qt.ArrowCursor)
        self.update()

    def _clip_drag(self, pos):
        self.snap_at = None
        self._autoscroll(pos.x())
        d = self.cdrag
        dx = pos.x() - d["x"]
        if not d["moved"] and abs(dx) < 4 and (d["part"] != "m" or abs(pos.y() - d.get("y", pos.y())) < 4):
            return  # a straight up / down drag moves it too (to a layer, or back into the main track)
        if not d["moved"]:
            self.clips_about.emit()
            d["moved"] = True
            if d.get("dup"):
                self._make_dup(d)
            if d["kind"] == "v" and d["part"] in ("l", "r") and not self.snap:
                self._trim_gap(d)  # magnet off: the other clips keep their places (a gap opens / closes)
        dt = dx / self.pps
        full = None
        if d["kind"] == "v":
            c = self.clips[d["i"]]
            sp = Q_speed(c)
            is_img = bool(c["info"].get("image"))
            full = 3600.0 if is_img else (c["info"].get("duration") or d["out"])
            g = d.get("gap")
            room = d["gap0"] * sp if g is not None else None
            if d["part"] == "l":
                lo = 0.0 if room is None else max(0.0, d["inp"] - room)
                t_edge = d["tl_s0"] + dt
                if not d.get("ctrl_toggle"):
                    t_edge = self.snap_point(t_edge)
                t_edge = self.frame_t(t_edge)
                src_dt = (t_edge - d["tl_s0"]) * sp
                c["in"] = round(max(lo, min(d["out"] - 0.1 * sp, d["inp"] + src_dt)), 4)
                if g is not None:
                    self._set_blank(self.clips[g], d["gap0"] + (c["in"] - d["inp"]) / sp)
            elif d["part"] == "r":
                hi = full if room is None else min(full, d["out"] + room)
                t_edge = d["tl_e0"] + dt
                if not d.get("ctrl_toggle"):
                    t_edge = self.snap_point(t_edge)
                t_edge = self.frame_t(t_edge)
                src_dt = (t_edge - d["tl_e0"]) * sp
                c["out"] = round(max(d["inp"] + 0.1 * sp, min(hi, d["out"] + src_dt)), 4)
                if g is not None:
                    self._set_blank(self.clips[g], d["gap0"] + (d["out"] - c["out"]) / sp)
            else:  # reorder: where would it go? (or up onto a video track: it leaves the main track)
                self.setCursor(Qt.ClosedHandCursor)
                d["mx"], d["my"] = pos.x(), pos.y()
                d.setdefault("grab", d["x"] - self.x_of(self._starts()[d["i"]]))
                if len(d.get("vgroup") or []) > 1:
                    sts = self._starts()
                    d.setdefault("v0", sts[d["i"]])
                    d.setdefault("orig_clips", list(self.clips))
                    d["to"], d["ins"], d["ins_i"] = None, None, None
                    self.drop_hint = None
                    if not self.snap:
                        gx = pos.x() - d["grab"]
                        t0m = max(0.0, self.snap_move(self.t_of(gx), Q_dur(c)))
                        min_s = min(s0 for _, s0 in d["vgroup"])
                        delta = max(t0m - d["v0"], -min_s,
                                    -min([s0 for _, s0 in d.get("group") or []] + [1e9]),
                                    -min([s0 for _, s0, _e in d.get("cgroup") or []] + [1e9]))
                        d["vdelta"] = delta
                        tmp = list(d["orig_clips"])
                        moved_ids = {id(vc) for vc, _ in d["vgroup"]}
                        for idx in range(len(tmp)):
                            if id(tmp[idx]) in moved_ids:
                                tmp[idx] = Q_blank(Q_dur(tmp[idx]))
                        for vc, s0 in d["vgroup"]:
                            Q_place(tmp, vc, max(0.0, s0 + delta))
                        self.clips[:] = tmp
                        for g, s0 in d.get("group") or []:
                            g["start"] = round(s0 + delta, 4)
                        for cp_, s0, e0 in d.get("cgroup") or []:
                            C.retime(cp_, s0 + delta, e0 + delta)
                        self.relayout()
                    else:
                        ins_i = len(self.clips)
                        for k, cc in enumerate(self.clips):
                            mid = self.x_of(sts[k] + Q_dur(cc) / 2)
                            if pos.x() < mid:
                                ins_i = k
                                break
                        d["ins_i"] = ins_i
                    self.update()
                    return
                row = self._row(pos.y())
                d["to"] = None
                self.drop_hint = None
                if row in ("c", "i", "") and pos.y() < self.VID_Y:
                    row = "o%d" % (self.ntracks + 1)
                if row.startswith("o"):
                    k = int(row[1:])
                    if k <= self.ntracks and self.locked("v%d" % k):
                        k = self.ntracks + 1
                    sts = self._starts()
                    gx = pos.x() - (d["x"] - self.x_of(sts[d["i"]]))  # keep the grab point under the mouse
                    t0 = max(0.0, self.snap_move(self.t_of(gx), Q_dur(c)))
                    how, k = self._layer_target(t0, t0 + Q_dur(c), k, pos.y())
                    d["to"], d["t0"], d["ins"], d["ins_i"] = ("o%d" if how == "on" else "n%d") % k, t0, None, None
                    self.drop_hint = (d["to"], self.x_of(t0), Q_dur(c) * self.pps, os.path.basename(c["src"]))
                    self.update()
                    return
                sts = self._starts()
                ins_i, ins_x = len(self.clips), self.x_of(sum(Q_dur(x) for x in self.clips))
                for k, cc in enumerate(self.clips):
                    mid = self.x_of(sts[k] + Q_dur(cc) / 2)
                    if pos.x() < mid:
                        ins_i, ins_x = k, self.x_of(sts[k])
                        break
                d["ins"], d["ins_i"] = None, ins_i  # the clips open a gap there (_disp_starts)
                if not self.snap:  # magnet off: it goes exactly where it is dropped (a gap before it if needed)
                    gx = pos.x() - d["grab"]
                    d["t0m"] = max(0.0, self.t_of(gx))
                    self.drop_hint = ("v", self.x_of(d["t0m"]), Q_dur(c) * self.pps, "")
        else:
            a = self.aclips[d["i"]]
            full = a["info"].get("duration") or d["out"]
            if d["part"] == "m" and d.get("group"):
                # several marked layers / sounds: all move by the same time, on their own tracks
                self.setCursor(Qt.ClosedHandCursor)
                ns = max(0.0, self.snap_move(d["start"] + dt, Q_dur(a), {id(g) for g, _ in d["group"]}))
                delta = max(ns - d["start"], -min(s0 for _, s0 in d["group"]),
                            -min([s0 for _, s0, _e in d.get("cgroup") or []] + [1e9]))
                for g, s0 in d["group"]:
                    g["start"] = round(s0 + delta, 4)
                for cp_, s0, e0 in d.get("cgroup") or []:  # grouped / marked captions go along
                    C.retime(cp_, s0 + delta, e0 + delta)
            elif d["part"] == "m":
                self.setCursor(Qt.ClosedHandCursor)
                a["start"] = max(0.0, self.snap_move(d["start"] + dt, Q_dur(a), a))
                if a.get("vt"):  # up / down to another video track (the empty top row = a new track)
                    row = self._row(pos.y())
                    d["to"], d["ins"], d["ins_i"] = None, None, None
                    if row in ("c", "i", "") and pos.y() < self.VID_Y:
                        # between two rows or above them: the nearest layer row (above all = a new top layer)
                        best = min(self.ov_y.items(), key=lambda kv: abs(kv[1] + self.row_h(kv[0]) / 2 - pos.y()),
                                   default=None)
                        row = "o%d" % (best[0] if best and pos.y() >= best[1] - 4 else self.ntracks + 1)
                    self.drop_hint = None
                    a0, a1 = a["start"], a["start"] + Q_dur(a)
                    if row.startswith("o") and not self.locked("v" + row[1:]):
                        how, k = self._layer_target(a0, a1, int(row[1:]), pos.y(), a)
                        if how == "on":
                            a["vt"] = k
                        else:  # above / under a busy clip: a new track there (shown by a green bar)
                            a["vt"] = d["vt"]
                            d["to"] = "n%d" % k
                            self.drop_hint = (d["to"], self.x_of(a0), Q_dur(a) * self.pps, "")
                    elif row == "v" and not self.locked("main"):
                        # over the main track: into it only at a cut (its clips have no gaps); anywhere else it
                        # stays at its time, on the lowest video track (under the other layers)
                        sts = self._starts()
                        cuts = list(sts) + [sum(Q_dur(x) for x in self.clips)]
                        tm = self.t_of(pos.x())  # the clip's start or the mouse at a cut
                        ci = min(range(len(cuts)), key=lambda n: min(abs(cuts[n] - a0), abs(cuts[n] - tm)))
                        free = not self.snap and not any(
                            not x.get("blank") and sts[n] < a1 - 0.02 and a0 < sts[n] + Q_dur(x) - 0.02
                            for n, x in enumerate(self.clips))
                        if free:  # magnet off: into the main track at its own time
                            d["to"], d["ins"], d["ins_i"], d["t0m"] = "v", None, None, a0
                            a["vt"] = d["vt"]
                            self.drop_hint = ("v", self.x_of(a0), Q_dur(a) * self.pps, "")
                        elif self.snap \
                                and min(abs(cuts[ci] - a0), abs(cuts[ci] - tm)) * self.pps <= 24:
                            d["to"], d["ins"], d["ins_i"] = "v", self.x_of(cuts[ci]), ci
                            a["vt"] = d["vt"]
                        else:
                            how, k = self._layer_target(a0, a1, 1, self.ov_y.get(1, 0) + 99, a)
                            if how == "on":
                                a["vt"] = k
                            else:
                                a["vt"] = d["vt"]
                                d["to"] = "n%d" % k
                                self.drop_hint = (d["to"], self.x_of(a0), Q_dur(a) * self.pps, "")
                    elif row == "s" and not self.locked("sfx"):
                        d["to"] = "s"
                        a["vt"] = 0
                        a["sfx"] = a.get("sfx") or "fx"
                        self.drop_hint = ("s", self.x_of(a0), Q_dur(a) * self.pps, "")
                    elif row == "a" and not self.locked("ext"):
                        d["to"] = "a"
                        a["vt"] = 0
                        a.pop("sfx", None)
                        self.drop_hint = ("a", self.x_of(a0), Q_dur(a) * self.pps, "")
                else:
                    row = self._row(pos.y())
                    d["to"], d["ins"], d["ins_i"] = None, None, None
                    a0 = a["start"]
                    a1 = a0 + Q_dur(a)
                    if row in ("c", "i", "") and pos.y() < self.VID_Y:
                        best = min(self.ov_y.items(), key=lambda kv: abs(kv[1] + self.row_h(kv[0]) / 2 - pos.y()),
                                   default=None)
                        row = "o%d" % (best[0] if best and pos.y() >= best[1] - 4 else self.ntracks + 1)
                    if row.startswith("o") and not self.locked("v" + row[1:]):
                        how, k = self._layer_target(a0, a1, int(row[1:]), pos.y(), a)
                        if how == "on":
                            a["vt"] = k
                            a.pop("sfx", None)
                            self.drop_hint = ("o%d" % k, self.x_of(a0), Q_dur(a) * self.pps, "")
                        else:
                            d["to"] = "n%d" % k
                            self.drop_hint = (d["to"], self.x_of(a0), Q_dur(a) * self.pps, "")
                    elif row == "v" and not self.locked("main"):
                        sts = self._starts()
                        cuts = list(sts) + [sum(Q_dur(x) for x in self.clips)]
                        tm = self.t_of(pos.x())
                        ci = min(range(len(cuts)), key=lambda n: min(abs(cuts[n] - a0), abs(cuts[n] - tm)))
                        free = not self.snap and not any(
                            not x.get("blank") and sts[n] < a1 - 0.02 and a0 < sts[n] + Q_dur(x) - 0.02
                            for n, x in enumerate(self.clips))
                        if free:
                            d["to"], d["ins"], d["ins_i"], d["t0m"] = "v", None, None, a0
                            self.drop_hint = ("v", self.x_of(a0), Q_dur(a) * self.pps, "")
                        elif self.snap and min(abs(cuts[ci] - a0), abs(cuts[ci] - tm)) * self.pps <= 24:
                            d["to"], d["ins"], d["ins_i"] = "v", self.x_of(cuts[ci]), ci
                            self.drop_hint = ("v", self.x_of(cuts[ci]), Q_dur(a) * self.pps, "")
                        else:
                            how, k = self._layer_target(a0, a1, 1, self.ov_y.get(1, 0) + 99, a)
                            if how == "on":
                                a["vt"] = k
                                a.pop("sfx", None)
                                self.drop_hint = ("o%d" % k, self.x_of(a0), Q_dur(a) * self.pps, "")
                            else:
                                d["to"] = "n%d" % k
                                self.drop_hint = (d["to"], self.x_of(a0), Q_dur(a) * self.pps, "")
                    elif row == "s" and not self.locked("sfx"):
                        a["sfx"] = a.get("sfx") or "fx"
                        self.drop_hint = ("s", self.x_of(a0), Q_dur(a) * self.pps, "")
                    elif row == "a" and not self.locked("ext"):
                        a.pop("sfx", None)
                        self.drop_hint = ("a", self.x_of(a0), Q_dur(a) * self.pps, "")
                    else:
                        self.drop_hint = None
            elif d["part"] == "l":
                sp = Q_speed(a)
                end_tl = d["start"] + (d["out"] - d["inp"]) / sp
                t_edge = d["start"] + dt
                if not d.get("ctrl_toggle"):
                    t_edge = self.snap_point(t_edge)
                t_edge = self.frame_t(t_edge)
                min_s = max(0.0, d["start"] - d["inp"] / sp)
                max_s = end_tl - 0.1
                new_s = max(min_s, min(max_s, t_edge))
                a["start"] = round(new_s, 4)
                a["in"] = round(max(0.0, d["inp"] + (new_s - d["start"]) * sp), 4)
            else:
                sp = Q_speed(a)
                is_img = bool(a["info"].get("image"))
                full_a = 3600.0 if is_img else (full or d["out"])
                end_tl = d["start"] + (d["out"] - d["inp"]) / sp
                t_edge = end_tl + dt
                if not d.get("ctrl_toggle"):
                    t_edge = self.snap_point(t_edge)
                t_edge = self.frame_t(t_edge)
                max_e = d["start"] + (full_a - d["inp"]) / sp
                new_e = max(d["start"] + 0.1, min(max_e, t_edge))
                a["out"] = round(min(full_a, max(d["inp"] + 0.1 * sp, d["inp"] + (new_e - d["start"]) * sp)), 4)
        self.update()

    def _autoscroll(self, x):
        """Dragging the playhead past the visible edge scrolls the timeline along."""
        sa = self.parent().parent() if self.parent() else None
        sb = sa.horizontalScrollBar() if sa is not None and hasattr(sa, "horizontalScrollBar") else None
        if sb is None:
            return
        vw = sa.viewport().width()
        if x > sb.value() + vw - 30:
            sb.setValue(int(sb.value() + 25))
        elif x < sb.value() + 30:
            sb.setValue(int(sb.value() - 25))

    def mouseReleaseEvent(self, e):
        if self.mkdrag:
            md, self.mkdrag = self.mkdrag, None
            if md["moved"]:
                self.markers_changed.emit()
            self.snap_at = None
            self.update()
            return
        if self.adrag:
            ad, self.adrag = self.adrag, None
            from PySide6.QtWidgets import QToolTip
            QToolTip.hideText()
            if ad["moved"]:
                self.clips_edited.emit()
            self.update()
            return
        if self.idrag:
            d, self.idrag = self.idrag, None
            self.drop_hint = None
            self.setCursor(Qt.ArrowCursor)
            if d["moved"]:
                if d.get("invalid_drop"):
                    # Restore original lane/vtrack/timing on incompatible drop
                    self.it_set(d["kind"], d["it"], d["a"], d["b"])
                    if d.get("orig_vtrack") is not None:
                        d["it"]["vtrack"] = d["orig_vtrack"]
                    else:
                        d["it"].pop("vtrack", None)
                    if d.get("orig_lane") is not None:
                        d["it"]["lane"] = d["orig_lane"]
                    else:
                        d["it"].pop("lane", None)
                    self._pack_items()
                    self.relayout()
                    self.update()
                    return
                if d.get("insert_vtrack") is not None:
                    ins_k = int(d["insert_vtrack"])
                    self._new_track_at(ins_k, skip=d["it"])
                    d["it"]["vtrack"] = ins_k
                    d["it"].pop("below_cap", None)
                    d["it"].pop("lane", None)
                elif d.get("vtrack") is not None:
                    d["it"]["vtrack"] = int(d["vtrack"])
                    d["it"].pop("below_cap", None)
                    d["it"].pop("lane", None)
                else:
                    d["it"].pop("vtrack", None)
                    if d.get("below_cap"):
                        d["it"]["below_cap"] = True
                    else:
                        d["it"].pop("below_cap", None)
                    if d.get("insert_top"):
                        self._shift_explicit_lanes_down(exclude_id=id(d["it"]), below_cap=bool(d.get("below_cap")))
                        d["it"]["lane"] = 0
                        self._pin_item_id = id(d["it"])
                    elif "lane" in d and d["lane"] is not None:
                        d["it"]["lane"] = int(d["lane"])
                        self._pin_item_id = id(d["it"])
                n, nb = self.nlanes, self.nbelow_lanes
                try:
                    self._pack_items()
                finally:
                    self._pin_item_id = None
                if n != self.nlanes or nb != self.nbelow_lanes:
                    self.relayout()
                self.items_edited.emit()
            self.update()
            return
        if self.scrub:
            self.scrub = False
            self.setCursor(Qt.ArrowCursor)
            self.update()
            return
        if self.band:
            b = self.band
            if b[4]:
                self._band_pick()
            else:  # just a click on an empty spot: the playhead goes there
                self.seek.emit(min(self.duration, self.t_of(b[0])))
            self.band = None
            self.update()
            return
        if self.cdrag:
            d = self.cdrag
            self.cdrag = None
            self.setCursor(Qt.OpenHandCursor)
            self.drop_hint = None
            self.snap_at = None
            self.last_move = None
            if not d["moved"] and d.get("ctrl_toggle"):  # Ctrl + click without a drag: mark it
                lst = self.clips if d["kind"] == "v" else self.aclips
                if 0 <= d["i"] < len(lst):
                    self._toggle_mark(d["kind"], lst[d["i"]])
                return
            if d["moved"] and d.get("group"):
                # marked layers moved together: one that now covers another clip on its track goes up a track
                mine = {id(g) for g, _ in d["group"]}
                for g, _ in sorted(d["group"], key=lambda x: -int(x[0].get("vt") or 0)):
                    if not g.get("vt"):
                        continue
                    g0, g1 = g["start"], g["start"] + Q_dur(g)
                    k = int(g["vt"])
                    while any(id(b) not in mine and b.get("vt") == k and b["start"] < g1 - 0.02 and
                              g0 < b["start"] + Q_dur(b) - 0.02 for b in self.aclips):
                        k += 1
                    g["vt"] = k
                self.clips_edited.emit()
                self.update()
                return
            if d["moved"] and d["kind"] == "v" and (d.get("to") or "")[:1] in ("o", "n"):
                if d["to"][0] == "n":
                    self._new_track_at(int(d["to"][1:]))
                # a main-track part goes up onto a video track at the time shown under the mouse
                sts = self._starts()
                c = self.clips.pop(d["i"])
                if not self.snap:
                    self.clips.insert(d["i"], Q_blank(Q_dur(c)))
                a = dict(c)
                a.pop("trans", None)
                a["start"], a["vt"] = float(d["t0"]), int(d["to"][1:])
                a.setdefault("vol", 1.0)
                k, a0, a1 = a["vt"], a["start"], a["start"] + Q_dur(a)
                while False and any(b.get("vt") == k and b["start"] < a1 - 0.02 and a0 < b["start"] + Q_dur(b) - 0.02
                          for b in self.aclips):
                    k += 1  # that track is busy there: the next free one
                a["vt"] = k
                self.aclips.append(a)
                self.last_move = {"from": sts[d["i"]], "to": a["start"], "dur": Q_dur(c)}
                self.csel = ("a", len(self.aclips) - 1)
                self.clip_selected.emit("a", len(self.aclips) - 1)
                self.clips_edited.emit()
                self.update()
                return
            if d["moved"] and d.get("to") == "v":
                # a video-track clip goes down into the main track, at the cut nearest the mouse
                a = self.aclips.pop(d["i"])
                c = dict(a)
                for k in ("start", "vt", "tf", "anim", "kf", "sfx"):
                    c.pop(k, None)
                c.setdefault("root", c.get("id"))
                if d.get("ins_i") is None:  # magnet off: at its own time
                    Q_place(self.clips, c, float(d["t0m"]))
                    k = self.clips.index(c)
                else:
                    k = d["ins_i"]
                    self.clips.insert(k, c)
                self.csel = ("v", k)
                self.clip_selected.emit("v", k)
                self.clips_edited.emit()
                self.update()
                return
            if d["moved"] and d["kind"] == "a" and (d.get("to") or "").startswith("n"):
                a = self.aclips[d["i"]]
                k = int(d["to"][1:])
                self._new_track_at(k, a)
                a["vt"] = k
                self.clips_edited.emit()
                self.update()
                return
            if d["moved"] and d["part"] == "m" and d["kind"] == "a" and 0 <= d["i"] < len(self.aclips) and self.aclips[d["i"]].get("vt"):
                a = self.aclips[d["i"]]
                a0, a1 = a["start"], a["start"] + Q_dur(a)

                def busy(k):
                    return any(b is not a and b.get("vt") == k and b["start"] < a1 - 0.02 and a0 < b["start"] + Q_dur(b) - 0.02
                               for b in self.aclips)
                k = int(a["vt"])
                while busy(k):
                    k += 1
                a["vt"] = k
            if d["moved"]:
                if d["part"] == "l":  # left edge trimmed: keyframes stay on their pictures
                    lst = self.clips if d["kind"] == "v" else self.aclips
                    if 0 <= d["i"] < len(lst) and lst[d["i"]].get("kf"):
                        from . import motion as _M
                        c = lst[d["i"]]
                        shift = (c["in"] - d["inp"]) / Q_speed(c)
                        if abs(shift) > 1e-4:
                            _M.clip_keys(c, shift, (d["out"] - d["inp"]) / Q_speed(c))
                if d["kind"] == "v" and d["part"] == "m" and len(d.get("vgroup") or []) > 1:
                    if not self.snap and d.get("vdelta") is not None:
                        from .sequence import tidy as _tidy
                        _tidy(self.clips, self.aclips, False)
                    elif d.get("ins_i") is not None:
                        moved_ids = {id(vc) for vc, _ in d["vgroup"]}
                        k = d["ins_i"] - sum(1 for n in range(min(d["ins_i"], len(self.clips)))
                                             if id(self.clips[n]) in moved_ids)
                        ordered = [x for x in self.clips if id(x) in moved_ids]
                        self.clips[:] = [x for x in self.clips if id(x) not in moved_ids]
                        for off, vc in enumerate(ordered):
                            self.clips.insert(k + off, vc)
                    if d.get("cid"):
                        k = next((n for n, x in enumerate(self.clips) if x.get("id") == d.get("cid")), -1)
                        if k >= 0:
                            self.csel = ("v", k)
                            self.clip_selected.emit("v", k)
                    self._emit_marks()
                elif d["kind"] == "v" and d["part"] == "m" and not self.snap and d.get("t0m") is not None \
                        and Q_place(self.clips, self.clips[d["i"]], float(d["t0m"])):
                    k = next(n for n, x in enumerate(self.clips) if x.get("id") == d.get("cid"))
                    self.csel = ("v", k)
                    self.clip_selected.emit("v", k)
                elif d["kind"] == "v" and d["part"] == "m" and d.get("ins_i") is not None:
                    i, k = d["i"], d["ins_i"]
                    if k not in (i, i + 1):
                        c = self.clips.pop(i)
                        k = k - 1 if k > i else k
                        self.clips.insert(k, c)
                        self.csel = ("v", k)
                        self.clip_selected.emit("v", k)
                self.clips_edited.emit()
            self.update()
            return
        if self.drag:
            d, self.drag = self.drag, None
            self.drop_hint = None
            if d.get("extract_word"):
                if d.get("insert_top"):
                    self._shift_explicit_lanes_down()
                self.word_extracted.emit(d["i"], d["word_idx"], 0 if d.get("insert_top") else max(0, int(d.get("to_lane") or 0)))
                self.update()
                return
            if d["moved"]:
                if 0 <= d["i"] < len(self.caps):
                    cap_obj = self.caps[d["i"]]
                    if d.get("to_vtrack") is not None:
                        cap_obj["vtrack"] = int(d["to_vtrack"])
                        cap_obj.pop("lane", None)
                        cap_obj.pop("below_cap", None)
                    elif d.get("to_lane") == -1:
                        cap_obj.pop("vtrack", None)
                        cap_obj.pop("below_cap", None)
                        cap_obj.pop("lane", None)
                    elif d.get("insert_top"):
                        cap_obj.pop("vtrack", None)
                        cap_obj.pop("below_cap", None)
                        self._shift_explicit_lanes_down(exclude_id=id(cap_obj))
                        cap_obj["lane"] = 0
                        self._pin_item_id = id(cap_obj)
                    elif d.get("to_lane") is not None and int(d["to_lane"]) >= 0:
                        cap_obj.pop("vtrack", None)
                        if d.get("below_cap"):
                            cap_obj["below_cap"] = True
                        else:
                            cap_obj.pop("below_cap", None)
                        cap_obj["lane"] = int(d["to_lane"])
                        self._pin_item_id = id(cap_obj)
                try:
                    self._pack_items()
                finally:
                    self._pin_item_id = None
                self.relayout()
                self.edited.emit()
            self.update()
            return

    def contextMenuEvent(self, e):
        pos = e.pos()
        from PySide6.QtCore import QPointF as _P
        pf = _P(pos)
        t = min(self.duration, self.t_of(pf.x()))
        mk = self._marker_at(pf)
        if mk is not None:
            self.mk_sel = mk
            self.update()
            self.context.emit("k", mk, t, e.globalPos())
            return
        ikind, it, _ = self._hit_item(pf) if pf.y() > self.RULER else (None, None, None)
        if it is not None:
            self.isel = (ikind, it)
            self.csel = ("", -1)
            self.sel = -1
            self.item_picked.emit(ikind, it["id"])
            self.update()
            self.context.emit("item_" + ikind, 0, t, e.globalPos())
            return
        i, _ = self._hit(pf)
        kind, j, _ = self._hit_clip(pf)
        obj = (self.caps[i] if i >= 0 else None) or (
            (self.clips[j] if kind == "v" else self.aclips[j]) if j >= 0 else None)
        if obj is not None and self.marked("c" if i >= 0 else kind, obj) and len(self.selection()) > 1:
            self.context.emit("m", len(self.selection()), t, e.globalPos())  # right click on the marked items
            return
        if obj is not None:
            self.clear_marks()
        if i >= 0:
            self.sel = i
            self.selected.emit(i)
            self.context.emit("c", i, t, e.globalPos())
            return
        if j >= 0:
            self.csel = (kind, j)
            self.clip_selected.emit(kind, j)
            self.update()
        self.context.emit(kind, j, t, e.globalPos())

    def mouseDoubleClickEvent(self, e):
        pos = e.position()
        n = self._marker_at(pos)
        if n is not None:
            self.marker_edit.emit(n)
            return
        i, _ = self._hit(pos)
        if i >= 0:
            self.edit_text.emit(i)
            return
        kind, j, _ = self._hit_clip(pos)
        if j >= 0:
            o = self.clips[j] if kind == "v" else self.aclips[j]
            if o.get("compound"):
                self.cdrag = None
                self.open_compound.emit(kind, j)

    def wheelEvent(self, e):
        """CapCut-style wheel: Ctrl+wheel zooms at cursor; Shift+wheel or horizontal wheel scrolls horizontally."""
        m = e.modifiers()
        dx = e.angleDelta().x()
        dy = e.angleDelta().y()
        if m & Qt.ControlModifier:
            delta = dy or dx
            if delta:
                self.zoom_at(self.pps * (1.15 if delta > 0 else 1 / 1.15), e.position().x())
            e.accept()
        elif (m & (Qt.ShiftModifier | Qt.AltModifier)) or (dx and not dy):
            sa = self._scroll_area()
            if sa is not None:
                sb = sa.horizontalScrollBar()
                sb.setValue(int(sb.value() - (dx or dy)))
            e.accept()
        else:
            e.ignore()

    # ------------------------------------------------------------------ drop files from Explorer / the media list
    AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma")

    def _drag_files(self, md):
        """The dragged files: [(path, kind "video" / "image" / "audio", seconds)], worked out once per drag.
        Nothing is probed here (FFprobe in the middle of a drag froze the window, and on slow disks Windows could
        drop the drag): a file probed before gives its real kind and length, any other one is guessed from its
        extension and probed in the background, so the drop itself finds it ready."""
        paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        key = tuple(paths)
        if getattr(self, "_dkey", None) != key:
            from . import media
            from . import sequence as Q
            out, todo = [], []
            for p in paths:
                ext = os.path.splitext(p)[1].lower()
                info = media.cached_probe(p)
                if info is None:
                    todo.append(p)
                    if Q.is_image(p):
                        out.append((p, "image", Q.IMAGE_LEN))
                    else:
                        out.append((p, "audio" if ext in self.AUDIO_EXT else "video", 5.0))
                    continue
                if info.get("image"):
                    out.append((p, "image", Q.IMAGE_LEN))
                    continue
                kind = "video" if info.get("has_video") else ("audio" if info.get("has_audio") or ext in self.AUDIO_EXT
                                                               else "video")
                out.append((p, kind, float(info.get("duration") or 0) or 5.0))
            if todo:
                threading.Thread(target=lambda ps=todo: media.probe_many(ps), daemon=True).start()
            self._dkey, self._dfiles = key, out
        return self._dfiles

    @staticmethod
    def _take_drop(e):
        """Accept a file drop as a copy. A source that does not offer copy gets link: never move, since with move
        Explorer deletes the user's file once the drop is done."""
        acts = e.possibleActions()
        if acts & Qt.CopyAction:
            e.setDropAction(Qt.CopyAction)
        elif acts & Qt.LinkAction:
            e.setDropAction(Qt.LinkAction)
        else:
            e.ignore()
            return False
        e.accept()
        return True

    def _drop_row(self, y, files):
        """Where the dragged files go: any row accepts any media type (respecting only track locks)."""
        row = self._row(y)
        visual = any(k != "audio" for _p, k, _d in files)
        lock = lambda key: "lock" in (self.flags.get(key) or ())
        if self.ntracks >= 1:
            if abs(y - self.VID_Y) <= 7.0:
                return "n1"
            for kk in range(2, self.ntracks + 1):
                if kk in self.ov_y and abs(y - (self.ov_y[kk] + self.row_h(kk))) <= 7.0:
                    return "n%d" % kk
        if row == "s" and not lock("sfx"):
            return "s"
        if row == "a" and not lock("ext"):
            return "a"
        if row == "v" and not lock("main"):
            return "v"
        new = "o%d" % (self.ntracks + 1)
        if row.startswith("o"):
            k = int(row[1:])
            return row if k > self.ntracks or not lock("v%d" % k) else new
        if not visual:
            return "a" if not lock("ext") else "s"
        if not self.clips:
            return "v"
        return new

    TRANS_MIME = "application/x-mrcaptions-transition"
    FX_MIME = "application/x-mrcaptions-effect"
    TEXT_MIME = "application/x-mrcaptions-text"
    STICKER_MIME = "application/x-mrcaptions-sticker"

    def _track_busy(self, vt, t0, t1, exclude=None):
        """True if universal track vt (0=V1, >=1=V2+, -1=A1, -2=SFX) has any overlapping object in [t0, t1]."""
        a0, a1 = float(t0) + 0.02, float(t1) - 0.02
        if a1 <= a0:
            return False
        vtk = int(vt)
        if vtk == 0:
            sts = self._starts()
            for idx, c in enumerate(self.clips):
                if c is exclude or c.get("blank"):
                    continue
                cs = float(sts[idx])
                ce = cs + Q_dur(c)
                if cs < a1 and a0 < ce:
                    return True
        elif vtk >= 1:
            for a in self.aclips:
                if a is exclude or a.get("off") or int(a.get("vt") or 0) != vtk:
                    continue
                if float(a["start"]) < a1 and a0 < float(a["start"]) + Q_dur(a):
                    return True
        elif vtk == -1:
            for a in self.aclips:
                if a is exclude or a.get("off") or a.get("vt") or a.get("sfx"):
                    continue
                if float(a["start"]) < a1 and a0 < float(a["start"]) + Q_dur(a):
                    return True
        elif vtk == -2:
            for a in self.aclips:
                if a is exclude or a.get("off") or not a.get("sfx"):
                    continue
                if float(a["start"]) < a1 and a0 < float(a["start"]) + Q_dur(a):
                    return True
        for kind, it in self.items():
            if it is exclude:
                continue
            iv = it.get("vtrack")
            if iv is None or int(iv) != vtk:
                continue
            s, e = self.it_span(kind, it)
            if float(s) < a1 and a0 < float(e):
                return True
        for c in self.caps:
            if c is exclude:
                continue
            cv = c.get("vtrack")
            if cv is None or int(cv) != vtk:
                continue
            if float(c["s"]) < a1 and a0 < float(c["e"]):
                return True
        return False

    def resolve_auto_layer(self, target_vt, t0, t1, exclude=None):
        """Shared intelligent track assignment for ALL media types:
        1. Reuse target_vt if free during [t0, t1].
        2. Otherwise find the first free existing universal track (1..ntracks) without overlap.
        3. Otherwise return ntracks + 1 to automatically create a new universal layer."""
        if target_vt is None:
            return None
        vtk = int(target_vt)
        if not self._track_busy(vtk, t0, t1, exclude):
            return vtk
        for k in range(1, self.ntracks + 1):
            if not self.locked("v%d" % k) and not self._track_busy(k, t0, t1, exclude):
                return k
        return self.ntracks + 1

    def _vtrack_at_y(self, y):
        """Return universal vtrack index at timeline Y (-2=SFX, -1=A1, 0=V1, >=1=V2+, None=FX/Cap lanes)."""
        if y >= self.SFX_Y:
            return -2
        if y >= self.EXT_Y - 2:
            return -1
        if y >= self.VID_Y:
            return 0
        if self.ov_y and y >= min(self.ov_y.values()):
            return min(self.ov_y, key=lambda kk: abs((self.ov_y[kk] + self.row_h(kk) * 0.5) - y))
        return None

    def _find_fx_target(self, pos, fid: str):
        from . import fx as FX
        meta = FX.get_meta(fid)
        dflt = meta["default_dur"] if meta else 3.0
        kind, idx, _ = self._hit_clip(pos)
        if kind == "v" and 0 <= idx < len(self.clips):
            sts = self._starts()
            c = self.clips[idx]
            return float(sts[idx]), max(0.1, Q_dur(c))
        if kind == "a" and 0 <= idx < len(self.aclips) and self.aclips[idx].get("vt"):
            a = self.aclips[idx]
            return float(a["start"]), max(0.1, Q_dur(a))
        t = max(0.0, self.t_of(pos.x()))
        if self.snap:
            t = self.snap_move(t, dflt)
        return t, dflt

    def _find_trans_target(self, pos):
        """Return (kind, idx, cut_x, vt_num) targeting V2+ overlay track when dropped there, else main V1."""
        row = self._row(pos.y())
        x = pos.x()
        if row.startswith("o"):
            vt_k = int(row[1:])
            ov_cands = []
            touch_cands = []
            for j, a in enumerate(self.aclips):
                if int(a.get("vt") or 0) != vt_k or a.get("off"):
                    continue
                ax = self.x_of(a["start"])
                ov_cands.append((j, ax))
                if any(b is not a and int(b.get("vt") or 0) == vt_k
                       and abs((float(b["start"]) + Q_dur(b)) - float(a["start"])) <= 0.15
                       for b in self.aclips):
                    touch_cands.append((j, ax))
            pool = touch_cands or ov_cands
            if pool:
                bj, bx = min(pool, key=lambda item: abs(item[1] - x))
                return "a", bj, bx, vt_k
        cut_i, cut_x = self._find_trans_cut(x)
        return "v", cut_i, cut_x, 0

    def _find_trans_cut(self, x):
        if not self.clips:
            return -1, x
        sts = self._starts()
        if len(self.clips) == 1:
            return 0, self.x_of(sts[0])
        cands = [(i, self.x_of(sts[i])) for i in range(1, len(self.clips)) if not self.clips[i].get("blank")]
        if not cands:
            return 0, self.x_of(sts[0])
        return min(cands, key=lambda item: abs(item[1] - x))

    @staticmethod
    def _virtual_files(md):
        """Files that are not on disk yet (dragged out of a zip, Outlook, a phone): Windows sends their names only."""
        return any("FileGroupDescriptor" in f for f in md.formats())

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(self.TRANS_MIME) or e.mimeData().hasFormat(self.FX_MIME) or e.mimeData().hasFormat(self.TEXT_MIME) or e.mimeData().hasFormat(self.STICKER_MIME) or e.mimeData().hasUrls() or self._virtual_files(e.mimeData()):
            self._dkey = None
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        pos = e.position()
        if e.mimeData().hasFormat(self.TEXT_MIME) or e.mimeData().hasFormat(self.STICKER_MIME):
            if not (self.clips or self.aclips) or pos.y() <= self.RULER:
                self.drop_hint = None
                self.update()
                e.ignore()
                return
            is_txt = e.mimeData().hasFormat(self.TEXT_MIME)
            t_d = max(0.0, self.t_of(pos.x()))
            if self.snapping:
                t_d = self.snap_move(t_d, 3.0)
            raw_vt = self._vtrack_at_y(pos.y())
            if raw_vt is not None:
                eff_vt = self.resolve_auto_layer(raw_vt, t_d, t_d + 3.0)
                lane_row = "s" if eff_vt == -2 else ("a" if eff_vt == -1 else ("v" if eff_vt == 0 else "o%d" % eff_vt))
            else:
                below = pos.y() >= self.CAP_Y + self.CAP_H * 0.5
                lane_row = "bl0" if below else "l0"
            lbl = "T Text" if is_txt else "★ Sticker"
            self.drop_hint = (lane_row, self.x_of(t_d), max(24.0, 3.0 * self.pps), lbl)
            self.update()
            e.setDropAction(Qt.CopyAction)
            e.accept()
            return
        if e.mimeData().hasFormat(self.FX_MIME):
            fid = bytes(e.mimeData().data(self.FX_MIME)).decode("utf-8", "replace")
            if not (self.clips or self.aclips) or pos.y() <= self.RULER:
                self.drop_hint = None
                self.update()
                e.ignore()
                return
            from . import fx as FX
            cfid = FX.resolve_id(fid)
            nm = FX.NAMES.get(cfid, fid)
            is_px_fx = cfid in FX.OPS.RENDERERS
            hk, hj, _part = self._hit_clip(pos)
            if is_px_fx and hj >= 0 and (hk == "v" or (hk == "a" and self.aclips[hj].get("vt"))):
                if hk == "v":
                    sts = self._starts()
                    c = self.clips[hj]
                    self.drop_hint = ("v", self.x_of(sts[hj]), max(20.0, Q_dur(c) * self.pps), "✦ Clip FX: " + nm)
                else:
                    a = self.aclips[hj]
                    self.drop_hint = ("o%d" % int(a["vt"]), self.x_of(a["start"]), max(20.0, Q_dur(a) * self.pps), "✦ Clip FX: " + nm)
            else:
                s_t, d_t = self._find_fx_target(pos, fid)
                raw_vt = self._vtrack_at_y(pos.y())
                if raw_vt is not None:
                    eff_vt = self.resolve_auto_layer(raw_vt, s_t, s_t + d_t)
                    lane_row = "s" if eff_vt == -2 else ("a" if eff_vt == -1 else ("v" if eff_vt == 0 else "o%d" % eff_vt))
                else:
                    below = pos.y() >= self.CAP_Y + self.CAP_H * 0.5
                    lane_row = "bl0" if below else "l0"
                self.drop_hint = (lane_row, self.x_of(s_t), max(18.0, d_t * self.pps), "✦ " + nm)
            self.update()
            e.setDropAction(Qt.CopyAction)
            e.accept()
            return
        if e.mimeData().hasFormat(self.TRANS_MIME):
            tid = bytes(e.mimeData().data(self.TRANS_MIME)).decode("utf-8", "replace")
            tkind, cut_i, cut_x, vt_k = self._find_trans_target(e.position())
            if cut_i < 0:
                self.drop_hint = None
                self.update()
                return
            from . import transitions as TR
            self.drop_hint = ("trans", cut_x, vt_k, TR.name(tid))
            self.update()
            e.setDropAction(Qt.CopyAction)
            e.accept()
            return
        if not e.mimeData().hasUrls():
            if self._virtual_files(e.mimeData()):
                self._take_drop(e)  # the drop says why it cannot go on
            return
        files = self._drag_files(e.mimeData())
        if not files:  # a web link or a file inside a zip: the drop says why it cannot go on
            self.drop_hint = None
            self.update()
            self._take_drop(e)
            return
        row = self._drop_row(e.position().y(), files)
        dur = sum(d for _p, _k, d in files) or 3.0
        if row == "v":
            sts = self._starts()
            x = self.x_of(sum(c["out"] - c["in"] for c in self.clips))
            for k, c in enumerate(self.clips):
                if e.position().x() < self.x_of(sts[k] + (c["out"] - c["in"]) / 2):
                    x = self.x_of(sts[k])
                    break
        else:
            x = max(self.x_of(0), e.position().x())
            if self.snapping:
                x = self.x_of(self.snap_move(self.t_of(x), dur))
            if row.startswith("o") and int(row[1:]) <= self.ntracks:  # that track is busy there: one track up
                t0, k = self.t_of(x), int(row[1:])
                if any(c.get("vt") == k and c["start"] < t0 + dur - 0.05 and t0 < c["start"] + (c["out"] - c["in"]) / float(c.get("speed") or 1.0) - 0.05
                       for c in self.aclips):
                    row = "o%d" % (self.ntracks + 1)
        name = os.path.basename(files[0][0]) + ("  +%d" % (len(files) - 1) if len(files) > 1 else "")
        self.drop_hint = (row, x, dur * self.pps, name)
        self.update()
        self._take_drop(e)

    def dragLeaveEvent(self, e):
        self.drop_hint = None
        self.update()

    def dropEvent(self, e):
        if e.mimeData().hasFormat(self.TEXT_MIME):
            pid = bytes(e.mimeData().data(self.TEXT_MIME)).decode("utf-8", "replace")
            pos = e.position()
            self.drop_hint = None
            self.update()
            if not pid or not (self.clips or self.aclips) or pos.y() <= self.RULER:
                return
            t_d = max(0.0, self.t_of(pos.x()))
            if self.snapping:
                t_d = self.snap_move(t_d, 3.0)
            raw_vt = self._vtrack_at_y(pos.y())
            vt_drop = self.resolve_auto_layer(raw_vt, t_d, t_d + 3.0) if raw_vt is not None else None
            self._last_drop_vtrack = vt_drop
            self._last_drop_below_cap = bool(vt_drop is None and pos.y() >= self.CAP_Y + self.CAP_H * 0.5)
            e.setDropAction(Qt.CopyAction)
            e.accept()
            self.text_dropped.emit(pid, t_d)
            return
        if e.mimeData().hasFormat(self.STICKER_MIME):
            sid = bytes(e.mimeData().data(self.STICKER_MIME)).decode("utf-8", "replace")
            pos = e.position()
            self.drop_hint = None
            self.update()
            if not sid or not (self.clips or self.aclips) or pos.y() <= self.RULER:
                return
            t_d = max(0.0, self.t_of(pos.x()))
            if self.snapping:
                t_d = self.snap_move(t_d, 3.0)
            raw_vt = self._vtrack_at_y(pos.y())
            vt_drop = self.resolve_auto_layer(raw_vt, t_d, t_d + 3.0) if raw_vt is not None else None
            self._last_drop_vtrack = vt_drop
            self._last_drop_below_cap = bool(vt_drop is None and pos.y() >= self.CAP_Y + self.CAP_H * 0.5)
            e.setDropAction(Qt.CopyAction)
            e.accept()
            self.sticker_dropped.emit(sid, t_d)
            return
        if e.mimeData().hasFormat(self.FX_MIME):
            fid = bytes(e.mimeData().data(self.FX_MIME)).decode("utf-8", "replace")
            pos = e.position()
            self.drop_hint = None
            self.update()
            if not fid or not (self.clips or self.aclips):
                return
            if pos.y() <= self.RULER:
                return
            # Check between-track seam first (e.g. between V2 and V1 -> create V3 lane!)
            if self.ntracks >= 1 and abs(pos.y() - self.VID_Y) <= 7.0:
                s_t, d_t = self._find_fx_target(pos, fid)
                self._new_track_at(1)
                self._last_fx_drop_vtrack = 1
                e.setDropAction(Qt.CopyAction)
                e.accept()
                self.fx_dropped.emit(fid, s_t, d_t)
                return
            from . import fx as FX
            is_px_fx = FX.resolve_id(fid) in FX.OPS.RENDERERS
            hk, hj, _part = self._hit_clip(pos)
            if is_px_fx and hj >= 0 and (hk == "v" or (hk == "a" and self.aclips[hj].get("vt"))):
                e.setDropAction(Qt.CopyAction)
                e.accept()
                self.fx_clip_dropped.emit(fid, hk, hj)
                return
            raw_vt = self._vtrack_at_y(pos.y())
            s_t, d_t = self._find_fx_target(pos, fid)
            self._last_fx_drop_vtrack = self.resolve_auto_layer(raw_vt, s_t, s_t + d_t) if raw_vt is not None else None
            e.setDropAction(Qt.CopyAction)
            e.accept()
            self.fx_dropped.emit(fid, s_t, d_t)
            return
        if e.mimeData().hasFormat(self.TRANS_MIME):
            tid = bytes(e.mimeData().data(self.TRANS_MIME)).decode("utf-8", "replace")
            tkind, cut_i, _, _ = self._find_trans_target(e.position())
            self.drop_hint = None
            self.update()
            if cut_i >= 0 and tid:
                e.setDropAction(Qt.CopyAction)
                e.accept()
                if tkind == "v":
                    self.trans_dropped.emit(cut_i, tid)
                self.trans_obj_dropped.emit(tkind, cut_i, tid)
            return
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        hint = self.drop_hint
        self.drop_hint = None
        self.update()
        if not paths:
            if e.mimeData().hasUrls() or self._virtual_files(e.mimeData()):
                self._take_drop(e)
                self.drop_refused.emit([u.toString() for u in e.mimeData().urls()][:3])
            return
        if not hint:
            files = self._drag_files(e.mimeData())
            hint = (self._drop_row(e.position().y(), files), e.position().x(), 0, "")
        row = hint[0]
        t = max(0.0, self.t_of(hint[1]))
        if not self._take_drop(e):
            return
        self.files_dropped.emit(paths, row, t)

    def sizeHint(self):
        return QSize(self.minimumWidth(), self.SFX_Y + self.SFX_H + 8)

    def minimumSizeHint(self):
        return QSize(self.minimumWidth(), self.SFX_Y + self.SFX_H + 8)


class MiniPlayer(QWidget):
    """A small preview player for the Media and B-roll tabs: picture, play / pause, a seek bar; loops."""

    def __init__(self, parent=None):
        super().__init__(parent)
        if hasattr(self, "setUpdateBehavior") and hasattr(_VideoViewBase, "NoPartialUpdate"):
            try:
                self.setUpdateBehavior(_VideoViewBase.NoPartialUpdate)
            except Exception:
                pass
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
        from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout
        self.frame = None
        self.msg = ""
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.8)
        self.player.setAudioOutput(self.audio)
        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        self.player.setLoops(QMediaPlayer.Infinite)
        self.sink.videoFrameChanged.connect(self._frame)
        self.screen = QWidget(self)
        self.screen.setMinimumHeight(150)
        self.screen.paintEvent = self._paint
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        v.addWidget(self.screen, 1)
        self.play_btn = QPushButton("▶")
        self.play_btn.setFixedWidth(36)
        self.play_btn.clicked.connect(self.toggle)
        self.bar = QSlider(Qt.Horizontal)
        self.bar.setRange(0, 1000)
        self.bar.sliderMoved.connect(lambda x: self.player.setPosition(int(self.player.duration() * x / 1000)))
        self.mute = QPushButton("🔊")
        self.mute.setFixedWidth(36)
        self.mute.clicked.connect(self._mute)
        self.time = QLabel("0:00")
        h = QHBoxLayout()
        h.setContentsMargins(0, 0, 0, 0)
        for w in (self.play_btn, self.bar, self.time, self.mute):
            h.addWidget(w)
        v.addLayout(h)
        self.player.positionChanged.connect(self._pos)
        self.player.playbackStateChanged.connect(
            lambda s: self.play_btn.setText("❚❚" if s == QMediaPlayer.PlayingState else "▶"))
        self.player.errorOccurred.connect(lambda *_: self.show_msg(self.player.errorString() or "Cannot play"))

    def _mute(self):
        m = not self.audio.isMuted()
        self.audio.setMuted(m)
        self.mute.setText("🔇" if m else "🔊")

    def _pos(self, ms):
        d = self.player.duration()
        if d > 0 and not self.bar.isSliderDown():
            self.bar.setValue(int(ms * 1000 / d))
        s = ms // 1000
        self.time.setText("%d:%02d" % (s // 60, s % 60))

    def _frame(self, fr):
        if fr.isValid():
            self.frame = fr.toImage()
            self.msg = ""
            self.screen.update()

    def _paint(self, ev):
        p = QPainter(self.screen)
        r = self.screen.rect()
        p.fillRect(r, QColor("#101010"))
        if self.frame is not None and not self.frame.isNull():
            k = min(r.width() / self.frame.width(), r.height() / self.frame.height())
            w, h = self.frame.width() * k, self.frame.height() * k
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawImage(QRectF((r.width() - w) / 2, (r.height() - h) / 2, w, h), self.frame)
        if self.msg:
            p.setPen(QColor("#bdbdbd"))
            p.drawText(r.adjusted(8, 8, -8, -8), Qt.AlignCenter | Qt.TextWordWrap, self.msg)
        p.end()

    def show_msg(self, text):
        self.msg = text
        self.screen.update()

    def play(self, source):
        """source: a local file or an https URL (streamed)."""
        from PySide6.QtCore import QUrl
        self.frame = None
        self.show_msg("…")
        self.player.setSource(QUrl.fromLocalFile(source) if os.path.isfile(source) else QUrl(source))
        self.player.play()

    def toggle(self):
        from PySide6.QtMultimedia import QMediaPlayer
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def stop(self):
        self.player.stop()


class TrackHeads(QWidget):
    """The column left of the timeline: track labels (V1, A1, T) + lock / hide / mute switches."""
    toggled = Signal(str, str)   # track key, "lock" / "hide" / "mute"
    resized = Signal()           # a track's height / waveform size changed
    W = 122
    WHAT = {"items": (), "cap": ("lock", "hide"), "main": ("lock", "hide", "mute", "solo"),
            "ext": ("lock", "mute", "solo"), "sfx": ("lock", "mute", "solo")}

    def __init__(self, tl, scroll, parent=None):
        super().__init__(parent)
        self.tl, self.scroll = tl, scroll
        tl.heads = self
        self.setFixedWidth(self.W)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)  # a file dropped on a track's name goes on that track (it went to Media only)
        self.hover = None
        scroll.verticalScrollBar().valueChanged.connect(lambda _v: self.update())
        self._tips = {"lock": "track_lock", "hide": "track_hide", "mute": "track_mute", "solo": "track_solo"}

    # ------------------------------------------------------------------ files dropped on a track's name
    def _drop_target(self, e):
        """(paths, row, time) for files dragged over a track's name: that track, at the playhead."""
        md = e.mimeData()
        paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []
        if not paths:
            return None
        tl = self.tl
        files = tl._drag_files(md)
        row = tl._drop_row(e.position().y() + self.scroll.verticalScrollBar().value(), files)
        return paths, files, row, max(0.0, float(getattr(tl, "t", 0.0) or 0.0))

    def dragEnterEvent(self, e):
        self.tl._dkey = None
        if e.mimeData().hasUrls() or self.tl._virtual_files(e.mimeData()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        tgt = self._drop_target(e)
        if tgt is None:
            self.tl.drop_hint = None
            self.tl.update()
            if e.mimeData().hasUrls() or self.tl._virtual_files(e.mimeData()):
                self.tl._take_drop(e)
            else:
                e.ignore()
            return
        paths, files, row, t = tgt
        dur = sum(d for _p, _k, d in files) or 3.0
        name = os.path.basename(paths[0]) + ("  +%d" % (len(paths) - 1) if len(paths) > 1 else "")
        self.tl.drop_hint = (row, self.tl.x_of(t), dur * self.tl.pps, name)
        self.tl.update()
        self.tl._take_drop(e)

    def dragLeaveEvent(self, e):
        self.tl.drop_hint = None
        self.tl.update()

    def dropEvent(self, e):
        self.tl.drop_hint = None
        self.tl.update()
        tgt = self._drop_target(e)
        if tgt is None:
            if e.mimeData().hasUrls() or self.tl._virtual_files(e.mimeData()):
                self.tl._take_drop(e)
                self.tl.drop_refused.emit([u.toString() for u in e.mimeData().urls()][:3])
            return
        paths, _files, row, t = tgt
        if self.tl._take_drop(e):
            self.tl.files_dropped.emit(paths, row, t)

    def _what(self, key):
        return self.WHAT.get(key, ("lock", "hide", "mute", "solo"))

    def _buttons(self):
        """(key, what, QRectF) of every switch on screen."""
        out = []
        if self.tl.duration <= 0 and not self.tl.clips and not self.tl.aclips:
            return out
        for key, y, h in self.tl.rows():
            ws = self._what(key)
            cy = y - self.scroll.verticalScrollBar().value() + min(h, 40) / 2 + 1
            for n, w in enumerate(ws):
                out.append((key, w, QRectF(34 + n * 22, cy - 11, 20, 22)))
        return out

    @staticmethod
    def _label(key):
        if key == "main":
            return "V1"
        if key.startswith("v") and key[1:].isdigit():
            return "V%d" % (int(key[1:]) + 1)
        if key == "cap":
            return "T"
        if key == "ext":
            return "A1"
        if key == "sfx":
            return "A2"
        return key.upper()[:3]

    def _on(self, key, what):
        return bool((self.tl.flags.get(key) or {}).get(what))

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(DS.TL_HEAD_BG))
        rg = QLinearGradient(0, 0, 0, self.tl.RULER)
        rg.setColorAt(0, QColor(DS.TL_RULER_TOP))
        rg.setColorAt(1, QColor(DS.TL_RULER_BOTTOM))
        p.fillRect(QRectF(0, 0, self.width(), self.tl.RULER), rg)
        p.setPen(QPen(QColor(DS.TL_LANE_LINE), 1))
        p.drawLine(0, self.tl.RULER - 1, self.width(), self.tl.RULER - 1)
        p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())
        # top-left layers icon matching reference
        from .tlicons import tl_icon
        tl_icon("layers", size=16).paint(p, 10, max(2, (self.tl.RULER - 16) // 2), 16, 16)
        p.setPen(QColor("#8d96a5"))
        f0 = p.font()
        f0.setPixelSize(10)
        f0.setBold(True)
        p.setFont(f0)
        p.drawText(QRectF(28, 0, 14, self.tl.RULER), Qt.AlignVCenter, "▾")
        sb = self.scroll.verticalScrollBar().value()
        for key, y, h in self.tl.rows():
            ry = y - sb
            p.setPen(QPen(QColor(DS.TL_LANE_LINE), 1))
            p.drawLine(QPointF(4, ry + h + 1), QPointF(self.width() - 4, ry + h + 1))
            if key != "items":
                lbl = (self.tl.flags.get(key) or {}).get("label") or self._label(key)
                kind = str(lbl or "")[:1].upper()
                stripe = {"T": "#2E7A45", "V": "#1F8A9C", "A": "#3FAF6E"}.get(kind, "#3A4654")
                p.fillRect(QRectF(0, ry + 3, 3, max(0.0, min(h, 60) - 6)), QColor(stripe))
                p.setPen(QColor(DS.ACCENT_CYAN))
                p.drawText(QRectF(8, ry, 24, min(h, 40)), Qt.AlignVCenter | Qt.AlignLeft, lbl)
        for key, what, r in self._buttons():
            if r.bottom() < 0 or r.top() > self.height():
                continue
            on = self._on(key, what)
            if self.hover == (key, what):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(DS.BG_HOVER))
                p.drawRoundedRect(r, 5, 5)
            col = QColor("#ff6b5a") if on else QColor("#9a9a9a")
            if on and what == "lock":
                col = QColor("#ffcc33")
            elif on and what == "solo":
                col = QColor("#12DCEB")
            self._icon(p, what, on, r.center(), col)
        p.end()

    def _icon(self, p, what, on, c, col):
        p.save()
        p.translate(c)
        pen = QPen(col, 1.6)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if what == "lock":
            p.drawRoundedRect(QRectF(-5.5, -1, 11, 8), 1.5, 1.5)
            path = QPainterPath()
            path.moveTo(-3.5, -1)
            path.lineTo(-3.5, -4)
            path.arcTo(QRectF(-3.5, -8, 7, 7), 180, -180)
            if on:
                path.lineTo(3.5, -1)
            p.drawPath(path)
        elif what == "hide":
            path = QPainterPath()
            path.moveTo(-7, 0)
            path.quadTo(0, -7, 7, 0)
            path.quadTo(0, 7, -7, 0)
            p.drawPath(path)
            p.drawEllipse(QPointF(0, 0), 2.2, 2.2)
            if on:
                p.drawLine(QPointF(-6, 6), QPointF(6, -6))
        elif what == "solo":
            f = p.font()
            f.setPixelSize(11)
            f.setBold(True)
            p.setFont(f)
            if on:
                p.setBrush(QColor(18, 220, 235, 35))
                p.drawRoundedRect(QRectF(-8, -8, 16, 16), 4, 4)
            p.drawText(QRectF(-8, -8, 16, 16), Qt.AlignCenter, "S")
        else:
            from PySide6.QtGui import QPolygonF
            p.drawPolygon(QPolygonF([QPointF(-6, -2.5), QPointF(-3, -2.5), QPointF(1, -6), QPointF(1, 6),
                                     QPointF(-3, 2.5), QPointF(-6, 2.5)]))
            if on:
                p.drawLine(QPointF(3.5, -3), QPointF(8, 3))
                p.drawLine(QPointF(8, -3), QPointF(3.5, 3))
            else:
                p.drawArc(QRectF(-1, -5, 8, 10), -50 * 16, 100 * 16)
        p.restore()

    def _at(self, pos):
        for key, what, r in self._buttons():
            if r.contains(pos):
                return key, what
        return None

    SIZES = {"cap": (24, 120, 36), "main": (28, 200, 50), "ext": (22, 160, 34), "sfx": (18, 80, 24)}

    def _limits(self, key):
        return self.SIZES.get(key, (28, 220, Timeline.OV_H))

    def _divider(self, pos):
        """The track whose bottom divider line is under the mouse (drag it to change that track's height)."""
        sb = self.scroll.verticalScrollBar().value()
        for key, y, h in self.tl.rows():
            if key == "items":
                continue
            if abs(pos.y() - (y - sb + h + 1)) <= 4:  # the line under the track
                return key, (self.tl.VID_H if key == "main" else h)  # main: its video part grows
        return None

    def _set_h(self, key, h):
        lo, hi, _ = self._limits(key)
        self.tl.flags.setdefault(key, {})["h"] = int(max(lo, min(hi, h)))
        self.tl.relayout()
        self.tl.update()
        self.update()

    def mouseMoveEvent(self, e):
        rs = getattr(self, "rs", None)
        if rs is not None:
            self._set_h(rs[0], rs[2] + (e.position().y() - rs[1]))
            return
        h = self._at(e.position())
        dv = None if h else self._divider(e.position())
        if dv:
            from .i18n import tr
            self.setCursor(Qt.SizeVerCursor)
            self.setToolTip(tr("track_height_tip"))
            if self.hover is not None:
                self.hover = None
                self.update()
            return
        if h != self.hover:
            self.hover = h
            from .i18n import tr
            self.setToolTip(tr(self._tips[h[1]]) if h else "")
            self.update()
        self.setCursor(Qt.PointingHandCursor if h else Qt.ArrowCursor)

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and e.position().y() < self.tl.RULER:
            from PySide6.QtWidgets import QMenu
            m = QMenu(self)
            m.addAction("Expand All Tracks", lambda: self._set_all_heights("expand"))
            m.addAction("Collapse All Tracks", lambda: self._set_all_heights("collapse"))
            m.addAction("Reset Track Heights", lambda: self._set_all_heights("reset"))
            m.exec(self.mapToGlobal(e.position().toPoint()))
            return
        if e.button() == Qt.RightButton:
            self._menu(e)
            return
        h = self._at(e.position())
        if h and e.button() == Qt.LeftButton:
            self.toggled.emit(*h)
            return
        dv = self._divider(e.position())
        if dv and e.button() == Qt.LeftButton:
            self.rs = (dv[0], e.position().y(), dv[1])

    def mouseReleaseEvent(self, e):
        if getattr(self, "rs", None) is not None:
            self.rs = None
            self.resized.emit()

    def _set_all_heights(self, mode):
        for key, _y, _h in self.tl.rows():
            if key == "items":
                continue
            if mode == "reset":
                (self.tl.flags.get(key) or {}).pop("h", None)
            elif mode == "expand":
                self.tl.flags.setdefault(key, {})["h"] = 72 if key == "main" else 52
            else:
                self.tl.flags.setdefault(key, {})["h"] = 30 if key == "main" else 24
        self.tl.relayout()
        self.tl.update()
        self.update()
        self.resized.emit()

    def _row_at(self, y):
        sb = self.scroll.verticalScrollBar().value()
        for key, ry, h in self.tl.rows():
            if ry - sb <= y <= ry - sb + h + 2:
                return key
        return None

    def _menu(self, e):
        """Right click on a track head: its height and (audio) its waveform size."""
        from PySide6.QtWidgets import QMenu
        from .i18n import tr
        key = self._row_at(e.position().y())
        if not key or key == "items":
            return
        m = QMenu(self)
        lo, hi, base = self._limits(key)
        acts = {}
        for name, k in (("track_small", 0.7), ("track_normal", 1.0), ("track_large", 1.6), ("track_xlarge", 2.4)):
            acts[m.addAction("↕  " + tr(name))] = ("h", int(base * k))
        if key in ("main", "ext", "sfx"):
            m.addSeparator()
            cur = self.tl.wave_k(key)
            for k in (1.0, 2.0, 3.0, 4.0):
                a = m.addAction("∿  %s %g×" % (tr("wave_size"), k))
                a.setCheckable(True)
                a.setChecked(abs(cur - k) < 0.01)
                acts[a] = ("wave", k)
        m.addSeparator()
        ren_act = m.addAction("✎  Rename Track...")
        acts[ren_act] = ("rename", key)
        del_act = None
        if (key.startswith("v") and key[1:].isdigit()) or key in ("ext", "sfx"):
            del_act = m.addAction("🗑  Delete Track")
            acts[del_act] = ("delete", key)
        a = m.exec(e.globalPosition().toPoint())
        if a in acts:
            what, v = acts[a]
            if what == "h":
                self._set_h(key, v)
            elif what == "rename":
                from PySide6.QtWidgets import QInputDialog
                cur_lbl = (self.tl.flags.get(key) or {}).get("label") or self._label(key)
                txt, ok = QInputDialog.getText(self, "Rename Track", "Track label (2-4 chars):", text=cur_lbl)
                if ok and txt.strip():
                    self.tl.flags.setdefault(key, {})["label"] = txt.strip()[:6]
                    self.update()
            elif what == "delete":
                if key.startswith("v") and key[1:].isdigit():
                    vt = int(key[1:])
                    self.tl.aclips[:] = [x for x in self.tl.aclips if int(x.get("vt") or 0) != vt]
                    for x in self.tl.aclips:
                        if int(x.get("vt") or 0) > vt:
                            x["vt"] = int(x["vt"]) - 1
                    self.tl.relayout()
                    self.tl.clips_edited.emit()
                elif key in ("ext", "sfx"):
                    want_sfx = key == "sfx"
                    self.tl.aclips[:] = [x for x in self.tl.aclips if x.get("vt") or (bool(x.get("sfx")) != want_sfx)]
                    self.tl.relayout()
                    self.tl.clips_edited.emit()
                self.update()
            else:
                self.tl.flags.setdefault(key, {})["wave"] = v
                self.tl.update()
            self.resized.emit()


class LiquidFishBar(QWidget):
    """Animated liquid-wave progress bar with swimming fishes and rising bubbles."""

    def __init__(self, parent=None):
        super().__init__(parent)
        if hasattr(self, "setUpdateBehavior") and hasattr(_VideoViewBase, "NoPartialUpdate"):
            try:
                self.setUpdateBehavior(_VideoViewBase.NoPartialUpdate)
            except Exception:
                pass
        self._min = 0
        self._max = 1000
        self._val = 0
        self._phase = 0.0
        self._running = False
        self._state = "idle"  # idle | running | completed | cancelled | error
        self._fishes = [
            {"x": 0.18, "y": 0.48, "vx": 0.0065, "size": 9.0, "color": "#FFB703", "fin": "#FB8500"},
            {"x": 0.55, "y": 0.68, "vx": -0.0052, "size": 7.5, "color": "#FF6B6B", "fin": "#EE5253"},
            {"x": 0.78, "y": 0.36, "vx": 0.0046, "size": 6.5, "color": "#38BDF8", "fin": "#0284C7"},
        ]
        self._bubbles = [
            {"x": 0.15, "y": 0.85, "vy": 0.018, "r": 2.2},
            {"x": 0.42, "y": 0.65, "vy": 0.024, "r": 1.6},
            {"x": 0.68, "y": 0.90, "vy": 0.015, "r": 2.6},
            {"x": 0.85, "y": 0.50, "vy": 0.021, "r": 1.8},
        ]
        self.setFixedHeight(48)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        from PySide6.QtCore import QTimer
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)

    def value(self):
        return self._val

    def state(self):
        return self._state

    def is_animating(self):
        return self._timer.isActive()

    def start_anim(self):
        self._state = "running"
        self._running = True
        if self.isVisible() and not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop_anim(self, state=None):
        self._running = False
        self._timer.stop()
        if state is not None:
            self._state = state
        self.update()

    def reset(self):
        self.stop_anim("idle")
        self._val = self._min
        self._phase = 0.0
        self.update()

    def setRange(self, lo, hi):
        self._min, self._max = int(lo), max(int(lo) + 1, int(hi))
        self.update()

    def setValue(self, v):
        self._val = max(self._min, min(self._max, int(v)))
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        if self._running and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def _tick(self):
        self._phase += 0.16
        for f in self._fishes:
            f["x"] += f["vx"]
            if f["x"] > 0.94:
                f["x"] = 0.94
                f["vx"] = -abs(f["vx"])
            elif f["x"] < 0.06:
                f["x"] = 0.06
                f["vx"] = abs(f["vx"])
        for b in self._bubbles:
            b["y"] -= b["vy"]
            if b["y"] < 0.12:
                b["y"] = 0.95
        self.update()

    def paintEvent(self, e):
        import math
        from PySide6.QtGui import QPainterPath, QLinearGradient
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = float(self.width()), float(self.height())
        rect = QRectF(1.5, 1.5, max(2.0, w - 3.0), max(2.0, h - 3.0))
        rad = rect.height() / 2.0

        # Slim pill-shaped dark glass bar
        tank = QPainterPath()
        tank.addRoundedRect(rect, rad, rad)
        p.fillPath(tank, QColor("#0d131a"))

        frac = (self._val - self._min) / float(self._max - self._min)
        frac = max(0.0, min(1.0, frac))
        fill_w = max(0.0, w * frac)

        if fill_w > 4.0:
            p.save()
            p.setClipPath(tank)

            # Back wave (electric cyan)
            back = QPainterPath()
            back.moveTo(0.0, h)
            back.lineTo(0.0, 6.0)
            steps = max(8, int(fill_w / 6))
            for i in range(steps + 1):
                x = fill_w * i / steps
                y = 6.0 + 2.8 * math.sin(x * 0.055 - self._phase * 0.9)
                back.lineTo(x, y)
            back.lineTo(fill_w + 4.0 * math.sin(self._phase), h)
            back.closeSubpath()
            p.fillPath(back, QColor(18, 220, 235, 125))

            # Front wave (cyan -> neon green gradient)
            front = QPainterPath()
            front.moveTo(0.0, h)
            front.lineTo(0.0, 8.5)
            for i in range(steps + 1):
                x = fill_w * i / steps
                y = 8.5 + 2.6 * math.sin(x * 0.065 + self._phase)
                front.lineTo(x, y)
            front.lineTo(fill_w, h)
            front.closeSubpath()
            g = QLinearGradient(0.0, 0.0, max(1.0, fill_w), h)
            g.setColorAt(0.0, QColor(18, 220, 235, 220))
            g.setColorAt(0.55, QColor(16, 185, 129, 225))
            g.setColorAt(1.0, QColor(63, 212, 37, 235))
            p.fillPath(front, g)

            # Clip fishes & bubbles inside the filled liquid
            p.setClipPath(front, Qt.IntersectClip)

            # Subtle rising bubbles
            p.setPen(QPen(QColor(255, 255, 255, 140), 0.9))
            p.setBrush(QColor(255, 255, 255, 55))
            for b in self._bubbles:
                bx = b["x"] * max(fill_w, 40.0)
                if bx < fill_w - 4:
                    by = b["y"] * h
                    p.drawEllipse(QPointF(bx, by), b["r"], b["r"])

            # 3 small animated fishes
            for idx, f in enumerate(self._fishes):
                fx = f["x"] * max(fill_w - 18.0, 24.0) + 9.0
                if fx > fill_w - 7.0:
                    continue
                fy = f["y"] * (h - 14.0) + 9.0 + 1.5 * math.sin(self._phase * 1.1 + idx * 2.0)
                s = f["size"]
                dir_x = 1.0 if f["vx"] >= 0 else -1.0
                wag = 2.0 * math.sin(self._phase * 2.2 + idx)

                tail = QPainterPath()
                tail.moveTo(fx - dir_x * s * 0.72, fy)
                tail.lineTo(fx - dir_x * s * 1.4, fy - s * 0.42 + wag * 0.5)
                tail.lineTo(fx - dir_x * s * 1.4, fy + s * 0.42 + wag * 0.5)
                tail.closeSubpath()
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(f["fin"]))
                p.drawPath(tail)

                p.setBrush(QColor(f["color"]))
                p.drawEllipse(QPointF(fx, fy), s * 0.88, s * 0.46)

                p.setBrush(QColor("#0b1118"))
                p.drawEllipse(QPointF(fx + dir_x * s * 0.40, fy - s * 0.08), 1.3, 1.3)

            p.restore()

        # Thin neon cyan/green pill border (red on error, muted grey on cancelled)
        if self._state == "error":
            p.setPen(QPen(QColor("#EF4444"), 1.6))
        elif self._state == "cancelled":
            p.setPen(QPen(QColor("#94A3B8"), 1.5))
        else:
            bg = QLinearGradient(0.0, 0.0, w, 0.0)
            bg.setColorAt(0.0, QColor("#12DCEB"))
            bg.setColorAt(1.0, QColor("#3BA166" if self._state == "completed" else "#3EA76A"))
            p.setPen(QPen(bg, 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(rect, rad, rad)

        # Centered percentage / status readout
        pct = int(round(frac * 100))
        if self._state == "completed":
            label = f"{pct}%  ·  Completed"
        elif self._state == "cancelled":
            label = f"{pct}%  ·  Cancelled"
        elif self._state == "error":
            label = "Export Failed"
        else:
            label = "%d%%" % pct
        font = p.font()
        font.setBold(True)
        font.setPointSize(11)
        p.setFont(font)
        p.setPen(QColor(0, 0, 0, 170))
        p.drawText(rect.translated(0, 1), Qt.AlignCenter, label)
        p.setPen(QColor("#ffffff"))
        p.drawText(rect, Qt.AlignCenter, label)
        p.end()


_CAT_PM = None


class CatPlayheadOverlay(QWidget):
    """Draggable animated cartoon kitten handle sitting directly on top of the cyan timecode bubble."""

    def __init__(self, host, tl, scroll, heads, row_widget):
        super().__init__(host)
        self.tl, self.scroll, self.heads, self.row_w = tl, scroll, heads, row_widget
        self.enabled = True
        self._phase = 0.0
        self._dragging = False
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_AcceptTouchEvents, True)
        self.setCursor(Qt.OpenHandCursor)
        self.setFixedSize(64, 24)
        self._load_asset()
        from PySide6.QtCore import QTimer
        self._timer = QTimer(self)
        self._timer.setInterval(80)  # ~12 fps: ultra-lightweight for low-end PCs
        self._timer.timeout.connect(self._tick)

    @staticmethod
    def _load_asset():
        global _CAT_PM
        if _CAT_PM is None:
            from .paths import ASSETS
            p = os.path.join(ASSETS, "cat_playhead.png")
            pm = QPixmap(p) if os.path.isfile(p) else QPixmap()
            _CAT_PM = pm.scaledToWidth(56, Qt.SmoothTransformation) if not pm.isNull() else pm
        return _CAT_PM

    def set_enabled(self, on):
        self.enabled = bool(on)
        if self.enabled:
            self.sync_pos()
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self.hide()

    def showEvent(self, e):
        super().showEvent(e)
        if self.enabled and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def sync_pos(self):
        if not self.enabled or _CAT_PM is None or _CAT_PM.isNull() or self.tl.duration <= 0:
            self.hide()
            return
        x_vp = self.tl.x_of(self.tl.t) - self.scroll.horizontalScrollBar().value()
        vw = self.scroll.viewport().width()
        if x_vp < -28 or x_vp > vw + 28:
            self.hide()
            return
        gx = int(round(self.row_w.x() + self.heads.width() + x_vp - self.width() / 2.0))
        # Position so the paws overlap the top edge of the cyan timecode bubble (row_w.y() + 2)
        gy = max(2, self.row_w.y() - 16)
        self.move(gx, gy)
        if not self.isVisible():
            self.show()
        self.raise_()

    def _seek_from_global(self, gpos):
        tl_x = self.tl.mapFromGlobal(gpos).x()
        t = max(0.0, min(self.tl.duration, self.tl.t_of(tl_x)))
        t = self.tl.snap_point(self.tl.frame_t(t))
        self.tl.seek.emit(t)
        sb = self.scroll.horizontalScrollBar()
        vw = self.scroll.viewport().width()
        xv = self.tl.x_of(t) - sb.value()
        if xv < 20:
            sb.setValue(max(0, sb.value() - 16))
        elif xv > vw - 20:
            sb.setValue(min(sb.maximum(), sb.value() + 16))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.enabled:
            self._dragging = True
            self.setCursor(Qt.ClosedHandCursor)
            self.grabMouse()
            self.tl.scrub = True
            self._seek_from_global(e.globalPosition())
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._dragging:
            self._seek_from_global(e.globalPosition())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._dragging and e.button() == Qt.LeftButton:
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor)
            self.releaseMouse()
            self.tl.scrub = False
            self._seek_from_global(e.globalPosition())
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def _tick(self):
        if not self.enabled or not self.isVisible():
            return
        self._phase += 0.25
        self.update()

    def paintEvent(self, e):
        pm = _CAT_PM
        if pm is None or pm.isNull() or not self.enabled:
            return
        import math
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        cx, cy = self.width() / 2.0, self.height() / 2.0 + 1.0
        dy = 0.0 if self._dragging else 0.9 * math.sin(self._phase)
        rot = 0.0 if self._dragging else 1.2 * math.sin(self._phase * 0.7)

        p.save()
        p.translate(cx, cy + dy)
        p.rotate(rot)
        p.drawPixmap(-pm.width() // 2, -pm.height() // 2, pm)
        p.restore()
        p.end()


class BlueOceanFishProgress(QWidget):
    """Slim 36px capsule animated fish progress bar for Auto Captions."""

    STATE_IDLE = "idle"
    STATE_PROCESSING = "processing"
    STATE_PAUSED = "paused"
    STATE_COMPLETED = "completed"
    STATE_FAILED = "failed"
    STATE_CANCELLED = "cancelled"

    def __init__(self, parent=None, fish_count=1):
        super().__init__(parent)
        self.setFixedHeight(36)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._fish_count = max(1, min(6, int(fish_count)))
        self._state = self.STATE_IDLE
        self._progress = 0.0
        self._disp = 0.0
        self._status = "Ready to generate captions"
        self._detail = ""
        self._phase = 0.0
        self._bubbles = [
            [0.10, 0.78, 1.8, 0.015],
            [0.24, 0.42, 2.3, 0.012],
            [0.39, 0.68, 1.5, 0.017],
            [0.54, 0.30, 2.1, 0.013],
            [0.68, 0.82, 1.7, 0.015],
            [0.82, 0.48, 2.2, 0.012],
        ]
        self._timer = QTimer(self)
        self._timer.setInterval(40)  # lightweight ~25fps for low-end PCs
        self._timer.timeout.connect(self._tick)

    def state(self):
        return self._state

    def progress(self):
        return self._progress

    def setValue(self, val):
        self.set_progress(float(val) / 1000.0)

    def _sync_tooltip(self):
        parts = [p for p in (self._status, self._detail) if p]
        self.setToolTip(" · ".join(parts) if parts else "")

    def set_progress(self, frac, status=None, detail=None):
        self._progress = max(0.0, min(1.0, float(frac)))
        if status is not None:
            self._status = str(status)
        if detail is not None:
            self._detail = str(detail)
        self._sync_tooltip()
        if self._state == self.STATE_IDLE and self._progress > 0.0:
            self.set_state(self.STATE_PROCESSING)
        else:
            if not self._timer.isActive():
                self._disp = self._progress
            self.update()

    def set_state(self, state, progress=None, status=None, detail=None):
        self._state = str(state)
        if progress is not None:
            self._progress = max(0.0, min(1.0, float(progress)))
            self._disp = self._progress
        if status is not None:
            self._status = str(status)
        if detail is not None:
            self._detail = str(detail)

        if self._state == self.STATE_PROCESSING and self.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

        if self._state == self.STATE_IDLE:
            if status is None:
                self._status = "Ready to generate captions"
            if detail is None:
                self._detail = ""
        elif self._state == self.STATE_COMPLETED:
            self._progress = 1.0
            self._disp = 1.0
        self._sync_tooltip()
        self.update()

    def _tick(self):
        if self._state != self.STATE_PROCESSING or not self.isVisible():
            self._timer.stop()
            return
        self._phase += 0.16
        diff = self._progress - self._disp
        if abs(diff) > 0.002:
            self._disp += diff * 0.25
        else:
            self._disp = self._progress
        for b in self._bubbles:
            b[1] -= b[3]
            if b[1] < 0.12:
                b[1] = 0.88
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        if self._state == self.STATE_PROCESSING and not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def closeEvent(self, e):
        self._timer.stop()
        super().closeEvent(e)

    def paintEvent(self, e):
        import math
        w, h = float(self.width()), float(self.height())
        if w < 24 or h < 18:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        rad = (h - 2.0) * 0.5
        outer_rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        outer_clip = QPainterPath()
        outer_clip.addRoundedRect(outer_rect, rad, rad)
        p.setClipPath(outer_clip)

        # 1. Dark charcoal unfilled capsule track
        track_bg = QLinearGradient(0, 0, 0, h)
        track_bg.setColorAt(0.0, QColor("#11161D"))
        track_bg.setColorAt(0.5, QColor("#161D26"))
        track_bg.setColorAt(1.0, QColor("#10151C"))
        p.fillRect(outer_rect, track_bg)

        # 2. Completed progress fill (cyan-to-neon-green gradient) + clipped fish & bubbles
        disp = self._progress if not self._timer.isActive() else self._disp
        disp = max(0.0, min(1.0, disp))
        fill_w = (w - 2.0) * disp
        if fill_w > 1.5:
            p.save()
            fill_rect = QRectF(1.0, 1.0, fill_w, h - 2.0)
            fill_path = QPainterPath()
            fill_path.addRoundedRect(fill_rect, min(rad, fill_w * 0.5), rad)
            p.setClipPath(outer_clip.intersected(fill_path))

            fg = QLinearGradient(1.0, 0, max(20.0, 1.0 + fill_w), 0)
            if self._state == self.STATE_FAILED:
                fg.setColorAt(0.0, QColor("#ea580c"))
                fg.setColorAt(1.0, QColor("#ef4444"))
            elif self._state in (self.STATE_PAUSED, self.STATE_CANCELLED):
                fg.setColorAt(0.0, QColor("#0ea5e9"))
                fg.setColorAt(1.0, QColor("#f59e0b"))
            elif self._state == self.STATE_COMPLETED:
                fg.setColorAt(0.0, QColor("#06b6d4"))
                fg.setColorAt(0.55, QColor("#3A9C71"))
                fg.setColorAt(1.0, QColor("#3A9C63"))
            else:
                fg.setColorAt(0.0, QColor("#0284c7"))
                fg.setColorAt(0.50, QColor("#14c8d8"))
                fg.setColorAt(1.0, QColor("#3A9C63"))
            p.fillRect(fill_rect, fg)

            # Subtle animated water shimmer wave strictly inside filled portion
            if self._state in (self.STATE_PROCESSING, self.STATE_COMPLETED):
                wave = QPainterPath(QPointF(1.0, h))
                step = max(8.0, fill_w / 18.0)
                x = 1.0
                while x <= 1.0 + fill_w + step:
                    yy = h * 0.56 + math.sin(x * 0.055 + self._phase * 1.1) * 2.0
                    wave.lineTo(x, yy)
                    x += step
                wave.lineTo(1.0 + fill_w, h)
                wave.closeSubpath()
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, 24))
                p.drawPath(wave)

            # Soft top gloss highlight inside filled capsule
            gloss = QLinearGradient(0, 1.0, 0, h * 0.48)
            gloss.setColorAt(0.0, QColor(255, 255, 255, 48))
            gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(QRectF(1.0, 1.0, fill_w, h * 0.46), gloss)

            # Rising bubbles strictly inside the filled portion
            if fill_w > 16.0:
                for bx_f, by_f, br, _sp in self._bubbles:
                    bx = 6.0 + bx_f * max(4.0, fill_w - 22.0) + math.sin(self._phase + bx_f * 7.0) * 1.1
                    by = 4.0 + by_f * (h - 8.0)
                    r_b = max(1.0, br * 0.62)
                    p.setPen(QPen(QColor(224, 247, 255, 165), 0.7))
                    p.setBrush(QColor(255, 255, 255, 48))
                    p.drawEllipse(QPointF(bx, by), r_b, r_b)

            # Animated blue-ocean fish swimming inside the filled portion (1 fish for Captions, 4-5 school for B-Roll)
            if fill_w >= 20.0:
                def _draw_one_fish(fx_pos, fy_pos, sc=1.0, ph_off=0.0):
                    bob = math.sin(self._phase * 1.5 + ph_off) * (1.4 * sc) if self._state == self.STATE_PROCESSING else 0.0
                    tail_wig = math.sin(self._phase * 2.8 + ph_off * 1.7) * (1.8 * sc) if self._state == self.STATE_PROCESSING else 0.0
                    fy = fy_pos + bob
                    fx = fx_pos

                    tail = QPainterPath(QPointF(fx - 5.2 * sc, fy))
                    tail.lineTo(fx - 10.2 * sc, fy - 3.4 * sc + tail_wig)
                    tail.lineTo(fx - 8.8 * sc, fy + tail_wig * 0.35)
                    tail.lineTo(fx - 10.2 * sc, fy + 3.4 * sc + tail_wig)
                    tail.closeSubpath()
                    p.setBrush(QColor("#0284c7"))
                    p.setPen(QPen(QColor("#e0f2fe"), 0.7))
                    p.drawPath(tail)

                    dorsal = QPainterPath(QPointF(fx - 1.4 * sc, fy - 3.3 * sc))
                    dorsal.quadTo(fx + 0.8 * sc, fy - 6.4 * sc, fx + 3.1 * sc, fy - 3.1 * sc)
                    dorsal.closeSubpath()
                    p.setBrush(QColor("#38bdf8"))
                    p.drawPath(dorsal)

                    body_grad = QLinearGradient(fx - 6.0 * sc, fy - 3.5 * sc, fx + 7.5 * sc, fy + 3.5 * sc)
                    body_grad.setColorAt(0.0, QColor("#0369a1"))
                    body_grad.setColorAt(0.55, QColor("#38bdf8"))
                    body_grad.setColorAt(1.0, QColor("#e0f2fe"))
                    p.setBrush(body_grad)
                    p.setPen(QPen(QColor("#f0f9ff"), 0.8))
                    p.drawEllipse(QPointF(fx + 0.4 * sc, fy), 6.6 * sc, 3.8 * sc)

                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor("#ffffff"))
                    p.drawEllipse(QPointF(fx + 4.0 * sc, fy - 0.8 * sc), 1.35 * sc, 1.35 * sc)
                    p.setBrush(QColor("#082f49"))
                    p.drawEllipse(QPointF(fx + 4.3 * sc, fy - 0.8 * sc), 0.7 * sc, 0.7 * sc)

                if self._fish_count <= 1:
                    _draw_one_fish(max(14.0, 1.0 + fill_w - 13.0), h * 0.5, 1.0, 0.0)
                else:
                    # Progressive school of up to 5 fish that appear and swim along the growing blue ocean bar
                    school = (
                        (13.0, 0.50, 0.96, 0.0),
                        (48.0, 0.34, 0.84, 1.3),
                        (86.0, 0.66, 0.80, 2.5),
                        (128.0, 0.38, 0.76, 3.8),
                        (172.0, 0.62, 0.72, 5.0),
                    )
                    for idx_f, (lag, y_frac, sc_f, ph_o) in enumerate(school[:self._fish_count]):
                        fx_f = 1.0 + fill_w - lag
                        if idx_f == 0:
                            fx_f = max(14.0, fx_f)
                            _draw_one_fish(fx_f, h * y_frac, sc_f, ph_o)
                        elif fx_f >= 16.0:
                            _draw_one_fish(fx_f, h * y_frac, sc_f, ph_o)

            p.restore()

        # 3. Single centered progress percentage / state text (no duplicate percentage anywhere)
        pct = int(round(self._progress * 100))
        if self._state == self.STATE_COMPLETED:
            center_txt = "✔  100%  Completed"
        elif self._state == self.STATE_CANCELLED:
            center_txt = f"Cancelled · {pct}%"
        elif self._state == self.STATE_FAILED:
            center_txt = "Failed"
        elif self._state == self.STATE_PAUSED:
            center_txt = f"Paused · {pct}%"
        elif self._fish_count > 1 and self._detail:
            center_txt = f"{pct}%  ·  {self._detail}"
        else:
            center_txt = f"{pct}%"

        f_pct = QFont(self.font())
        f_pct.setPixelSize(12)
        f_pct.setBold(True)
        p.setFont(f_pct)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(center_txt)
        pill_w = min(w - 20.0, tw + 18.0)
        pill_h = 20.0
        pill_rect = QRectF((w - pill_w) * 0.5, (h - pill_h) * 0.5, pill_w, pill_h)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(8, 13, 20, 115))
        p.drawRoundedRect(pill_rect, pill_h * 0.5, pill_h * 0.5)
        txt_rect = QRectF(8.0, 0.0, w - 16.0, h)
        p.setPen(QColor(0, 0, 0, 185))
        p.drawText(txt_rect.translated(0.0, 1.0), Qt.AlignCenter, center_txt)
        txt_col = {
            self.STATE_COMPLETED: QColor("#ffffff"),
            self.STATE_FAILED: QColor("#fecaca"),
            self.STATE_CANCELLED: QColor("#fde68a"),
            self.STATE_PAUSED: QColor("#fde68a"),
        }.get(self._state, QColor("#f8fafc"))
        p.setPen(txt_col)
        p.drawText(txt_rect, Qt.AlignCenter, center_txt)

        # 4. Outer rounded capsule border (subtle neon-green accent by default)
        p.setClipping(False)
        b_col = {
            self.STATE_COMPLETED: QColor("#3A9C63"),
            self.STATE_FAILED: QColor("#ef4444"),
            self.STATE_PAUSED: QColor("#f59e0b"),
            self.STATE_CANCELLED: QColor("#f59e0b"),
        }.get(self._state, QColor(0, 217, 74, 195) if self._state == self.STATE_PROCESSING else QColor(0, 217, 74, 110))
        p.setPen(QPen(b_col, 1.35))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(outer_rect, rad, rad)
        p.end()
