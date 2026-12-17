"""Projects (CapCut-like): every edit lives in projects/<id>/ next to the exe and is saved by itself while you work.
project.json = the whole edit (clips, audio track, captions, style, undo); thumb.jpg = the card picture.
Saving is crash-safe: written to a temp file, flushed to disk, then swapped in (os.replace is atomic), and the
previous version is kept as project.bak.json - a power cut mid-save never loses the project."""
import json
import os
import shutil
import subprocess
import time

from . import paths as _paths

_OPEN_PIDS = set()


def projects_root():
    return _paths.PROJECTS


def trash_root():
    return os.path.join(projects_root(), ".trash")


def _dir(pid):
    return os.path.join(projects_root(), pid)


def _trash_dir(tid):
    return os.path.join(trash_root(), tid)


def mark_open(pid):
    if pid:
        _OPEN_PIDS.add(str(pid))


def mark_closed(pid=None):
    if pid:
        _OPEN_PIDS.discard(str(pid))
    else:
        _OPEN_PIDS.clear()


def is_open(pid):
    return bool(pid) and str(pid) in _OPEN_PIDS


def new_id():
    return time.strftime("p%Y%m%d_%H%M%S") + "_%03d" % (int(time.time() * 1000) % 1000)


def save(pid, state):
    d = _dir(pid)
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, "project.json")
    tmp = f + ".tmp"
    data = json.dumps(state, ensure_ascii=False)
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    if os.path.isfile(f):
        try:
            shutil.copyfile(f, os.path.join(d, "project.bak.json"))
        except OSError:
            pass
    os.replace(tmp, f)


def _load_from_dir(d, pid):
    for name in ("project.json", "project.bak.json"):  # a damaged file falls back to the copy before it
        try:
            with open(os.path.join(d, name), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            continue
    raise RuntimeError("Project not found: " + pid)


def load(pid):
    return _load_from_dir(_dir(pid), pid)


def thumb_path(pid):
    return os.path.join(_dir(pid), "thumb.jpg")


_IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
_AUD_EXTS = {".wav", ".mp3", ".aac", ".flac", ".ogg", ".m4a", ".wma", ".opus"}


def _first_visual_src(st):
    """Find the first existing video or image path from main clips, overlay tracks, or project media."""
    for c in st.get("clips") or []:
        if c.get("blank"):
            continue
        src = (c.get("src") or "").strip()
        if src and os.path.isfile(src):
            ext = os.path.splitext(src)[1].lower()
            info = c.get("info") or {}
            if info.get("has_video") or info.get("image") or ext not in _AUD_EXTS:
                return src, (ext in _IMG_EXTS or bool(info.get("image")))
    for a in sorted((st.get("aclips") or []), key=lambda x: int(x.get("vt") or 0)):
        if int(a.get("vt") or 0) < 1:
            continue
        src = (a.get("src") or "").strip()
        if src and os.path.isfile(src):
            ext = os.path.splitext(src)[1].lower()
            info = a.get("info") or {}
            return src, (ext in _IMG_EXTS or bool(info.get("image")))
    m = (st.get("media") or "").strip()
    if m and os.path.isfile(m):
        ext = os.path.splitext(m)[1].lower()
        if ext not in _AUD_EXTS:
            return m, (ext in _IMG_EXTS)
    return None, False


def ensure_thumb(pid, st=None):
    """Generate thumb.jpg from the project's first video/image clip if missing. Returns path or None."""
    tp = thumb_path(pid)
    if os.path.isfile(tp) and os.path.getsize(tp) > 0:
        return tp
    try:
        st = st if st is not None else load(pid)
    except Exception:
        return None
    src, is_img = _first_visual_src(st)
    if not src:
        return None
    os.makedirs(os.path.dirname(tp), exist_ok=True)
    tmp = tp + ".tmp.jpg"
    ff = _paths.tool("ffmpeg")
    if not ff:
        return None
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    vf = "scale=480:270:force_original_aspect_ratio=increase,crop=480:270"
    attempts = [[]] if is_img else [["-ss", "0.5"], ["-ss", "0"]]
    for ss in attempts:
        try:
            cmd = [ff, "-y", "-v", "error", *ss, "-i", src, "-vframes", "1", "-vf", vf, "-q:v", "3", tmp]
            subprocess.run(cmd, timeout=10, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
            if os.path.isfile(tmp) and os.path.getsize(tmp) > 0:
                os.replace(tmp, tp)
                return tp
        except Exception:
            pass
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass
    return None


def _calc_duration(st):
    clips = st.get("clips") or []
    dur = sum(max(0.0, (c["out"] - c["in"]) / float(c.get("speed") or 1.0)) for c in clips)
    for a in st.get("aclips") or []:
        dur = max(dur, float(a.get("start", 0.0)) + max(0.0, (a["out"] - a["in"]) / float(a.get("speed") or 1.0)))
    return dur


def listing():
    """Newest first: [{"id", "name", "mtime", "duration", "thumb", "clips", "caps"}]."""
    _migrate_old_autosave()
    out = []
    root = projects_root()
    if not os.path.isdir(root):
        return out
    for pid in os.listdir(root):
        if pid.startswith("."):
            continue
        pdir = os.path.join(root, pid)
        if not os.path.isdir(pdir):
            continue
        f = os.path.join(pdir, "project.json")
        if not os.path.isfile(f) and not os.path.isfile(os.path.join(pdir, "project.bak.json")):
            continue
        try:
            st = load(pid)
        except Exception:
            continue
        clips = st.get("clips") or []
        mtime = os.path.getmtime(f) if os.path.isfile(f) else os.path.getmtime(os.path.join(pdir, "project.bak.json"))
        out.append({
            "id": pid,
            "name": st.get("_name") or pid,
            "mtime": mtime,
            "duration": _calc_duration(st),
            "thumb": thumb_path(pid) if os.path.isfile(thumb_path(pid)) else None,
            "clips": len(clips) + len(st.get("aclips") or []),
            "caps": len(st.get("caps") or []),
            "dir": pdir,
        })
    out.sort(key=lambda x: -x["mtime"])
    return out


def rename(pid, name):
    st = load(pid)
    st["_name"] = name
    save(pid, st)


def move_to_trash(pid):
    """Soft-delete: move managed project directory into projects/.trash/<tid>/ preserving all files & metadata."""
    if not pid or is_open(pid):
        raise RuntimeError("Cannot delete a project while it is open. Close the project first.")
    src = _dir(pid)
    if not os.path.isdir(src):
        raise RuntimeError("Project directory not found: " + pid)
    try:
        st = load(pid)
    except Exception:
        st = {"_pid": pid, "_name": pid}
    tr = trash_root()
    os.makedirs(tr, exist_ok=True)
    tid = pid
    if os.path.exists(_trash_dir(tid)):
        tid = "%s_t%d" % (pid, int(time.time() * 1000) % 1000000)
    dst = _trash_dir(tid)
    meta = {
        "trash_id": tid,
        "orig_pid": pid,
        "name": st.get("_name") or pid,
        "orig_dir": os.path.abspath(src),
        "deleted_at": time.time(),
        "duration": _calc_duration(st),
        "clips": len(st.get("clips") or []) + len(st.get("aclips") or []),
        "caps": len(st.get("caps") or []),
    }
    shutil.move(src, dst)
    mfile = os.path.join(dst, "trash_meta.json")
    tmp = mfile + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False)
        fh.flush()
    os.replace(tmp, mfile)
    return meta


def delete(pid):
    """Default safe project deletion moves the project into Trash (soft-delete)."""
    return move_to_trash(pid)


def trash_listing():
    """Newest deleted first: [{"trash_id", "orig_pid", "name", "orig_dir", "deleted_at", "duration", "thumb", ...}]."""
    out = []
    tr = trash_root()
    if not os.path.isdir(tr):
        return out
    for tid in os.listdir(tr):
        tdir = _trash_dir(tid)
        if not os.path.isdir(tdir):
            continue
        meta = {}
        mf = os.path.join(tdir, "trash_meta.json")
        if os.path.isfile(mf):
            try:
                with open(mf, encoding="utf-8") as fh:
                    meta = json.load(fh)
            except (OSError, ValueError):
                meta = {}
        try:
            st = _load_from_dir(tdir, tid)
        except Exception:
            st = {}
        orig_pid = meta.get("orig_pid") or st.get("_pid") or tid
        name = meta.get("name") or st.get("_name") or orig_pid
        thumb = os.path.join(tdir, "thumb.jpg")
        out.append({
            "trash_id": tid,
            "orig_pid": orig_pid,
            "name": name,
            "orig_dir": meta.get("orig_dir") or os.path.abspath(_dir(orig_pid)),
            "deleted_at": float(meta.get("deleted_at") or os.path.getmtime(tdir)),
            "duration": float(meta.get("duration") if meta.get("duration") is not None else _calc_duration(st)),
            "clips": int(meta.get("clips") if meta.get("clips") is not None else (len(st.get("clips") or []) + len(st.get("aclips") or []))),
            "caps": int(meta.get("caps") if meta.get("caps") is not None else len(st.get("caps") or [])),
            "thumb": thumb if os.path.isfile(thumb) else None,
        })
    out.sort(key=lambda x: -x["deleted_at"])
    return out


def restore_conflict(trash_id):
    """Return None if original project slot is free & valid, else dict with suggested unique pid/name."""
    tdir = _trash_dir(trash_id)
    if not os.path.isdir(tdir):
        raise RuntimeError("Trashed project not found: " + trash_id)
    meta = next((x for x in trash_listing() if x["trash_id"] == trash_id), {})
    orig_pid = meta.get("orig_pid") or trash_id
    orig_dir = meta.get("orig_dir") or _dir(orig_pid)
    active_pids = {p["id"] for p in listing()}
    parent_ok = os.path.isdir(os.path.dirname(orig_dir)) or os.path.normcase(os.path.dirname(orig_dir)) == os.path.normcase(os.path.abspath(projects_root()))
    occupied = (orig_pid in active_pids) or os.path.exists(_dir(orig_pid)) or os.path.exists(orig_dir) or (not parent_ok)
    if not occupied:
        return None
    cand_pid = new_id()
    while cand_pid in active_pids or os.path.exists(_dir(cand_pid)):
        cand_pid = cand_pid + "_r"
    base_name = meta.get("name") or orig_pid
    return {"occupied": True, "orig_pid": orig_pid, "orig_dir": orig_dir,
            "suggested_pid": cand_pid, "suggested_name": base_name + " (Restored)"}


def restore(trash_id, target_pid=None, target_name=None, overwrite=False):
    """Restore trashed project cleanly back into PROJECTS without duplicating IDs or overwriting other projects."""
    tdir = _trash_dir(trash_id)
    if not os.path.isdir(tdir):
        raise RuntimeError("Trashed project not found: " + trash_id)
    meta = next((x for x in trash_listing() if x["trash_id"] == trash_id), {})
    orig_pid = meta.get("orig_pid") or trash_id
    final_pid = (target_pid or orig_pid).strip()
    if not final_pid:
        final_pid = new_id()
    dst = _dir(final_pid)
    active_pids = {p["id"] for p in listing()}
    if (final_pid in active_pids or os.path.exists(dst)) and not overwrite:
        raise FileExistsError(f"Destination already occupied: {dst}")
    os.makedirs(projects_root(), exist_ok=True)
    if os.path.exists(dst) and overwrite:
        if is_open(final_pid):
            raise RuntimeError("Cannot overwrite a currently open project.")
        shutil.rmtree(dst)
    shutil.move(tdir, dst)
    mf = os.path.join(dst, "trash_meta.json")
    if os.path.isfile(mf):
        try:
            os.remove(mf)
        except OSError:
            pass
    try:
        st = _load_from_dir(dst, final_pid)
        st["_pid"] = final_pid
        if target_name and target_name.strip():
            st["_name"] = target_name.strip()
        save(final_pid, st)
    except Exception:
        pass
    return {"ok": True, "pid": final_pid, "name": target_name or meta.get("name") or final_pid, "dir": dst}


def delete_permanently(trash_id):
    """Permanently delete ONLY the specified trashed project folder under .trash/ (never external media)."""
    if not trash_id or os.path.sep in trash_id or "/" in trash_id or ".." in trash_id:
        raise ValueError("Invalid trash ID")
    tdir = os.path.abspath(_trash_dir(trash_id))
    tr_abs = os.path.abspath(trash_root())
    if os.path.dirname(tdir) != tr_abs or not os.path.isdir(tdir):
        raise RuntimeError("Trashed project not found: " + trash_id)
    shutil.rmtree(tdir)
    return True


def empty_trash():
    """Permanently remove all projects inside Trash without touching active projects."""
    tr = trash_root()
    if not os.path.isdir(tr):
        return 0
    removed = 0
    for tid in list(os.listdir(tr)):
        tdir = os.path.join(tr, tid)
        if os.path.isdir(tdir):
            shutil.rmtree(tdir, ignore_errors=False)
            removed += 1
        elif os.path.isfile(tdir):
            os.remove(tdir)
    return removed


def duplicate(pid):
    st = load(pid)
    nid = new_id()
    st["_pid"] = nid
    st["_name"] = (st.get("_name") or pid) + " (2)"
    save(nid, st)
    if os.path.isfile(thumb_path(pid)):
        shutil.copyfile(thumb_path(pid), thumb_path(nid))
    return nid


def _migrate_old_autosave():
    """v1.0 kept one autosave in temp/: it becomes a project once."""
    old = os.path.join(_paths.TEMP, "autosave.acsproj")
    if not os.path.isfile(old):
        return
    try:
        with open(old, encoding="utf-8") as fh:
            st = json.load(fh)
        if st.get("media") or st.get("clips"):
            st.setdefault("_name", os.path.splitext(os.path.basename(st.get("media") or "Project"))[0])
            save(new_id(), st)
        os.remove(old)
    except Exception:
        pass
