"""Local B-Roll SQLite library + automatic folder watcher/scanner.
- SQLite DB lives stably in USERDATA/broll_library.db, separate from user-selected storage.
- User storage folder structure: <root>/{User,Pixabay,Pexels,Thumbnails,Temp}.
- Automatically validates copied videos via FFprobe, waits until copy completes, hashes files to recognize renames/moves,
  generates cached JPEG thumbnails, marks removed files missing=1 without erasing DB history."""
import hashlib
import os
import sqlite3
import threading
import time

from . import media as M
from .paths import USERDATA, tool

VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")
MEDIA_EXTS = VIDEO_EXTS + IMAGE_EXTS
SUBFOLDERS = ("User", "Pixabay", "Pexels", "GoogleImages", "Images", "Thumbnails", "Temp")
SKIP_DIRS = {"thumbnails", "temp", ".git", "__pycache__"}

DB_PATH = os.path.join(USERDATA, "broll_library.db")
_DB_LOCK = threading.RLock()


def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("""
        CREATE TABLE IF NOT EXISTS assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE NOT NULL,
            filename TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'user',
            media_type TEXT NOT NULL DEFAULT 'video',
            remote_id TEXT DEFAULT '',
            source_url TEXT DEFAULT '',
            search_query TEXT DEFAULT '',
            license_info TEXT DEFAULT '',
            title TEXT DEFAULT '',
            tags TEXT DEFAULT '',
            by_author TEXT DEFAULT '',
            page_url TEXT DEFAULT '',
            duration REAL DEFAULT 0.0,
            width INTEGER DEFAULT 0,
            height INTEGER DEFAULT 0,
            fps REAL DEFAULT 30.0,
            orientation TEXT DEFAULT 'landscape',
            res_label TEXT DEFAULT 'SD',
            file_size INTEGER DEFAULT 0,
            mtime REAL DEFAULT 0.0,
            file_hash TEXT DEFAULT '',
            thumb_path TEXT DEFAULT '',
            favorite INTEGER DEFAULT 0,
            downloaded INTEGER DEFAULT 1,
            missing INTEGER DEFAULT 0,
            added_at REAL DEFAULT 0.0
        )
    """)
    cols = {r[1] for r in con.execute("PRAGMA table_info(assets)").fetchall()}
    for col, ddl in (
        ("media_type", "TEXT NOT NULL DEFAULT 'video'"),
        ("source_url", "TEXT DEFAULT ''"),
        ("search_query", "TEXT DEFAULT ''"),
        ("license_info", "TEXT DEFAULT ''"),
    ):
        if col not in cols:
            con.execute(f"ALTER TABLE assets ADD COLUMN {col} {ddl}")
    con.execute("CREATE INDEX IF NOT EXISTS idx_assets_hash ON assets(file_hash)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_assets_src ON assets(source, missing)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_assets_type ON assets(media_type, missing)")
    con.commit()
    return con


def check_storage_root(path):
    """Validate storage root without mutating settings. Returns (ok, reason, layout_dict)."""
    if not path or not str(path).strip():
        return False, "empty", {}
    root = os.path.abspath(str(path).strip())
    drive = os.path.splitdrive(root)[0]
    if drive and not os.path.exists(drive + os.sep):
        return False, "disconnected", {}
    if not os.path.isdir(root):
        return False, "not_found", {}
    # Verify writability via tiny probe file
    test_f = os.path.join(root, ".mrcaptions_write_test")
    try:
        with open(test_f, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(test_f)
    except OSError as e:
        return False, f"not_writable: {e}", {}
    return True, "ok", ensure_layout(root)


def ensure_layout(root):
    """Ensure User/, Pixabay/, Pexels/, Thumbnails/, Temp/ exist inside writable user B-roll root."""
    root = os.path.abspath(root)
    paths = {"root": root}
    for sub in SUBFOLDERS:
        p = os.path.join(root, sub)
        os.makedirs(p, exist_ok=True)
        paths[sub.lower()] = p
    return paths


def _res_label(w, h):
    short_side = min(int(w or 0), int(h or 0))
    long_side = max(int(w or 0), int(h or 0))
    if long_side >= 3800 or short_side >= 2100:
        return "4K"
    if long_side >= 1900 or short_side >= 1060:
        return "1080p"
    if long_side >= 1260 or short_side >= 700:
        return "720p"
    return "SD"


def _orientation(w, h):
    w, h = int(w or 0), int(h or 0)
    if h > w:
        return "portrait"
    if w > h:
        return "landscape"
    return "square"


def fast_file_hash(path):
    """Fast content signature: file size + SHA-256 of head (128KB), middle (128KB), tail (128KB)."""
    h = hashlib.sha256()
    sz = os.path.getsize(path)
    h.update(str(sz).encode("ascii"))
    chunk = 131072
    with open(path, "rb") as f:
        h.update(f.read(chunk))
        if sz > chunk * 2:
            f.seek(sz // 2)
            h.update(f.read(chunk))
        if sz > chunk:
            f.seek(max(0, sz - chunk))
            h.update(f.read(chunk))
    return h.hexdigest()[:32]


def is_copy_complete(path, wait_sec=0.35):
    """Wait briefly and verify size stops changing so incomplete Explorer copies are not scanned prematurely."""
    try:
        s1 = os.path.getsize(path)
        if s1 <= 0:
            return False
        time.sleep(wait_sec)
        s2 = os.path.getsize(path)
        if s1 != s2:
            return False
        # Verify file can be opened exclusively/shared for reading
        with open(path, "rb") as f:
            f.read(16)
        return True
    except OSError:
        return False


def _infer_source(root, path):
    rel = os.path.relpath(path, root).replace("\\", "/")
    top = rel.split("/", 1)[0].lower()
    fname = os.path.basename(path).lower()
    if top == "pexels" or fname.startswith("pexels_"):
        return "pexels"
    if top == "pixabay" or fname.startswith("pixabay_"):
        return "pixabay"
    if top == "googleimages" or fname.startswith("gimg_") or fname.startswith("google_images_"):
        return "google_images"
    return "user"


def _make_thumb(src, duration, out_jpg, is_image=False):
    if os.path.isfile(out_jpg) and os.path.getsize(out_jpg) > 512:
        return out_jpg
    os.makedirs(os.path.dirname(out_jpg), exist_ok=True)
    t = 0.0 if is_image else (min(max(0.1, duration * 0.2), 2.5) if duration > 0.3 else 0.0)
    try:
        cmd = [tool("ffmpeg"), "-nostdin", "-y", "-v", "error"]
        if not is_image:
            cmd += ["-ss", "%.2f" % t]
        cmd += ["-i", src, "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", out_jpg]
        r = M.run(cmd)
        if r.returncode == 0 and os.path.isfile(out_jpg) and os.path.getsize(out_jpg) > 256:
            return out_jpg
    except Exception:
        pass
    return src if is_image and os.path.isfile(src) else ""


def register_file(root, path, source=None, remote_id="", title="", tags="", by_author="", page_url="",
                  source_url="", search_query="", license_info="", media_type=None,
                  wait_stable=False, cancel=None):
    """Validate a video or image, hash it, create thumbnail, and upsert into SQLite."""
    if cancel is not None and cancel.is_set():
        return None
    if not os.path.isfile(path):
        return None
    ext = os.path.splitext(path)[1].lower()
    if ext not in MEDIA_EXTS or path.lower().endswith("_preview.mp4"):
        return None
    is_img = (media_type == "image") or (ext in IMAGE_EXTS)
    mtype = "image" if is_img else "video"
    if wait_stable and not is_copy_complete(path):
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None

    abs_p = os.path.abspath(path)
    thumbs_dir = os.path.join(os.path.abspath(root), "Thumbnails") if root else os.path.join(USERDATA, "thumbs")

    with _DB_LOCK:
        with _conn() as con:
            row = con.execute("SELECT * FROM assets WHERE path=?", (abs_p,)).fetchone()
            if row and not row["missing"] and abs(row["mtime"] - st.st_mtime) < 1e-3 and row["file_size"] == st.st_size:
                if row["thumb_path"] and os.path.isfile(row["thumb_path"]):
                    if source or tags or title or remote_id or source_url or search_query or license_info:
                        con.execute(
                            "UPDATE assets SET source=COALESCE(NULLIF(?,''),source), remote_id=COALESCE(NULLIF(?,''),remote_id), "
                            "title=COALESCE(NULLIF(?,''),title), tags=COALESCE(NULLIF(?,''),tags), "
                            "by_author=COALESCE(NULLIF(?,''),by_author), page_url=COALESCE(NULLIF(?,''),page_url), "
                            "source_url=COALESCE(NULLIF(?,''),source_url), search_query=COALESCE(NULLIF(?,''),search_query), "
                            "license_info=COALESCE(NULLIF(?,''),license_info), media_type=? WHERE id=?",
                            (source or "", remote_id or "", title or "", tags or "", by_author or "", page_url or "",
                             source_url or "", search_query or "", license_info or "", mtype, row["id"]),
                        )
                        con.commit()
                    return dict(con.execute("SELECT * FROM assets WHERE id=?", (row["id"],)).fetchone())

    # Validate media outside DB lock
    info = M.probe(abs_p)
    if not info.get("has_video") or (info.get("width") or 0) <= 0:
        return None
    if not is_img and (info.get("duration") or 0.0) <= 0.05:
        return None
    try:
        fhash = fast_file_hash(abs_p)
    except OSError:
        return None

    w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    dur = 0.0 if is_img else float(info.get("duration") or 0.0)
    fps = float(info.get("fps") or 30.0)
    src_kind = source or _infer_source(root, abs_p)
    fname = os.path.basename(abs_p)
    stem_title = title or os.path.splitext(fname)[0].replace("_", " ").replace("-", " ").strip()
    thumb_p = _make_thumb(abs_p, dur, os.path.join(thumbs_dir, fhash + ".jpg"), is_image=is_img)

    with _DB_LOCK:
        with _conn() as con:
            existing = con.execute("SELECT * FROM assets WHERE path=?", (abs_p,)).fetchone()
            if existing:
                con.execute("""
                    UPDATE assets SET filename=?, source=COALESCE(NULLIF(?,''),source), media_type=?,
                    remote_id=COALESCE(NULLIF(?,''),remote_id), source_url=COALESCE(NULLIF(?,''),source_url),
                    search_query=COALESCE(NULLIF(?,''),search_query), license_info=COALESCE(NULLIF(?,''),license_info),
                    title=COALESCE(NULLIF(?,''),title), tags=COALESCE(NULLIF(?,''),tags),
                    by_author=COALESCE(NULLIF(?,''),by_author), page_url=COALESCE(NULLIF(?,''),page_url),
                    duration=?, width=?, height=?, fps=?, orientation=?, res_label=?,
                    file_size=?, mtime=?, file_hash=?, thumb_path=?, missing=0, downloaded=1
                    WHERE id=?
                """, (fname, src_kind, mtype, remote_id, source_url, search_query, license_info,
                      stem_title, tags, by_author, page_url,
                      dur, w, h, fps, _orientation(w, h), _res_label(w, h),
                      st.st_size, st.st_mtime, fhash, thumb_p, existing["id"]))
                rid = existing["id"]
            else:
                cands = con.execute("SELECT * FROM assets WHERE file_hash=? AND path!=?", (fhash, abs_p)).fetchall()
                moved = next((r for r in cands if r["missing"] or not os.path.isfile(r["path"])), None)
                if moved:
                    con.execute("""
                        UPDATE assets SET path=?, filename=?, mtime=?, file_size=?, thumb_path=?, media_type=?, missing=0
                        WHERE id=?
                    """, (abs_p, fname, st.st_mtime, st.st_size, thumb_p or moved["thumb_path"], mtype, moved["id"]))
                    rid = moved["id"]
                else:
                    con.execute("""
                        INSERT INTO assets (path, filename, source, media_type, remote_id, source_url, search_query, license_info,
                                            title, tags, by_author, page_url, duration, width, height, fps, orientation, res_label,
                                            file_size, mtime, file_hash, thumb_path, favorite, downloaded, missing, added_at)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,1,0,?)
                    """, (abs_p, fname, src_kind, mtype, remote_id, source_url, search_query, license_info,
                          stem_title, tags, by_author, page_url, dur, w, h, fps, _orientation(w, h), _res_label(w, h),
                          st.st_size, st.st_mtime, fhash, thumb_p, time.time()))
                    rid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
            con.commit()
            return dict(con.execute("SELECT * FROM assets WHERE id=?", (rid,)).fetchone())


def find_existing_by_source(source="", remote_id="", source_url=""):
    """Check if an online video or image was already downloaded & validated in the library."""
    with _DB_LOCK:
        with _conn() as con:
            if source and remote_id:
                r = con.execute(
                    "SELECT * FROM assets WHERE missing=0 AND source=? AND remote_id=? LIMIT 1",
                    (source, str(remote_id)),
                ).fetchone()
                if r and os.path.isfile(r["path"]):
                    return dict(r)
            if source_url:
                r = con.execute(
                    "SELECT * FROM assets WHERE missing=0 AND source_url=? LIMIT 1",
                    (source_url,),
                ).fetchone()
                if r and os.path.isfile(r["path"]):
                    return dict(r)
    return None


def scan_library(root, wait_stable=False, cancel=None, on_progress=None):
    """Recursively scan `root`, validate & register new/changed videos, and mark deleted files as missing=1."""
    ok, reason, _ = check_storage_root(root)
    if not ok:
        return {"ok": False, "reason": reason, "added_or_updated": 0, "missing": 0}
    root = os.path.abspath(root)
    found = []
    for cur_dir, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS]
        for fn in files:
            ext = os.path.splitext(fn)[1].lower()
            if ext in MEDIA_EXTS and not fn.lower().endswith("_preview.mp4"):
                found.append(os.path.join(cur_dir, fn))

    found_set = {os.path.abspath(p) for p in found}
    cnt = 0
    tot = max(1, len(found))
    for idx, fp in enumerate(found):
        if cancel is not None and cancel.is_set():
            break
        if register_file(root, fp, wait_stable=wait_stable, cancel=cancel):
            cnt += 1
        if on_progress:
            on_progress((idx + 1) / tot, os.path.basename(fp))

    # Reconcile deleted files inside root without removing DB history
    root_prefix = root.rstrip("\\/") + os.sep
    marked_missing = 0
    with _DB_LOCK:
        with _conn() as con:
            rows = con.execute("SELECT id, path FROM assets WHERE missing=0").fetchall()
            for r in rows:
                p = os.path.abspath(r["path"])
                if p.startswith(root_prefix) and p not in found_set and not os.path.isfile(p):
                    con.execute("UPDATE assets SET missing=1 WHERE id=?", (r["id"],))
                    marked_missing += 1
            con.commit()
    return {"ok": True, "reason": "ok", "scanned": len(found), "added_or_updated": cnt, "missing": marked_missing}


def query_assets(category="all", search="", orientation="", resolution="", dur_bucket="", tag="",
                 media_type="", include_missing=False):
    """Query unified deduplicated asset rows across User, Pixabay, Pexels, Google Images, Favorites, Recent."""
    where = [] if include_missing else ["missing=0"]
    params = []
    cat = (category or "all").lower()
    if cat == "user":
        where.append("source='user'")
    elif cat == "pixabay":
        where.append("source='pixabay'")
    elif cat == "pexels":
        where.append("source='pexels'")
    elif cat == "google_images":
        where.append("source='google_images'")
    elif cat == "images":
        where.append("media_type='image'")
    elif cat == "favorites":
        where.append("favorite=1")
    elif cat == "downloaded":
        where.append("source IN ('pixabay','pexels','google_images') AND downloaded=1")
    if media_type in ("video", "image"):
        where.append("media_type=?")
        params.append(media_type)
    if orientation in ("landscape", "portrait", "square"):
        where.append("orientation=?")
        params.append(orientation)
    if resolution in ("4K", "1080p", "720p", "SD"):
        where.append("res_label=?")
        params.append(resolution)
    if dur_bucket == "short":
        where.append("(media_type='image' OR duration <= 5.5)")
    elif dur_bucket == "medium":
        where.append("duration > 5.5 AND duration <= 15.5")
    elif dur_bucket == "long":
        where.append("duration > 15.5")
    if tag and tag.strip():
        where.append("LOWER(tags) LIKE ?")
        params.append("%" + tag.strip().lower() + "%")
    if search and search.strip():
        q = "%" + search.strip().lower() + "%"
        where.append("(LOWER(filename) LIKE ? OR LOWER(title) LIKE ? OR LOWER(tags) LIKE ? OR LOWER(by_author) LIKE ? OR LOWER(search_query) LIKE ?)")
        params.extend([q, q, q, q, q])

    clause = ("WHERE " + " AND ".join(where)) if where else ""
    order = "added_at DESC, id DESC" if cat in ("recent", "all", "downloaded", "user", "images", "google_images") else "added_at DESC"
    sql = f"SELECT * FROM assets {clause} ORDER BY {order}"
    with _DB_LOCK:
        with _conn() as con:
            return [dict(r) for r in con.execute(sql, params).fetchall()]


def category_counts():
    """Return real non-missing SQLite asset counts per B-Roll sidebar category."""
    keys = ("all", "user", "pixabay", "pexels", "images", "google_images", "favorites", "recent", "downloaded")
    out = {k: 0 for k in keys}
    with _DB_LOCK:
        with _conn() as con:
            row = con.execute("""
                SELECT
                    COUNT(*) AS c_all,
                    SUM(CASE WHEN source='user' THEN 1 ELSE 0 END) AS c_user,
                    SUM(CASE WHEN source='pixabay' THEN 1 ELSE 0 END) AS c_pixabay,
                    SUM(CASE WHEN source='pexels' THEN 1 ELSE 0 END) AS c_pexels,
                    SUM(CASE WHEN media_type='image' THEN 1 ELSE 0 END) AS c_images,
                    SUM(CASE WHEN source='google_images' THEN 1 ELSE 0 END) AS c_google,
                    SUM(CASE WHEN favorite=1 THEN 1 ELSE 0 END) AS c_fav,
                    SUM(CASE WHEN source IN ('pixabay','pexels','google_images') AND downloaded=1 THEN 1 ELSE 0 END) AS c_dl
                FROM assets WHERE missing=0
            """).fetchone()
            if row:
                out["all"] = int(row["c_all"] or 0)
                out["recent"] = out["all"]
                out["user"] = int(row["c_user"] or 0)
                out["pixabay"] = int(row["c_pixabay"] or 0)
                out["pexels"] = int(row["c_pexels"] or 0)
                out["images"] = int(row["c_images"] or 0)
                out["google_images"] = int(row["c_google"] or 0)
                out["favorites"] = int(row["c_fav"] or 0)
                out["downloaded"] = int(row["c_dl"] or 0)
    return out


def set_favorite(asset_id_or_path, fav):
    val = 1 if fav else 0
    with _DB_LOCK:
        with _conn() as con:
            if isinstance(asset_id_or_path, int):
                con.execute("UPDATE assets SET favorite=? WHERE id=?", (val, asset_id_or_path))
            else:
                con.execute("UPDATE assets SET favorite=? WHERE path=?", (val, os.path.abspath(str(asset_id_or_path))))
            con.commit()


def set_tags(asset_id_or_path, tags):
    t = ", ".join(x.strip() for x in (tags or "").split(",") if x.strip())
    with _DB_LOCK:
        with _conn() as con:
            if isinstance(asset_id_or_path, int):
                con.execute("UPDATE assets SET tags=? WHERE id=?", (t, asset_id_or_path))
            else:
                con.execute("UPDATE assets SET tags=? WHERE path=?", (t, os.path.abspath(str(asset_id_or_path))))
            con.commit()
    return t


def search_local_best(keywords, orientation="", media_type="video", exclude_paths=None, category="all"):
    """Score local assets (User + downloaded stock videos/images) against visual keywords.
    `category` limits the rows as query_assets does ("user" = only the user's own B-roll)."""
    rows = query_assets(category, orientation=orientation, media_type=media_type)
    if not rows and orientation:
        rows = query_assets(category, orientation="", media_type=media_type)
    excl = {os.path.abspath(p) for p in (exclude_paths or ())}
    kws = [k.lower().strip() for k in keywords if k and len(k.strip()) >= 2]
    best, best_sc = None, 0
    for r in rows:
        if os.path.abspath(r["path"]) in excl or not os.path.isfile(r["path"]):
            continue
        hay = " ".join([r.get("filename", ""), r.get("title", ""), r.get("tags", ""), r.get("search_query", "")]).lower()
        sc = 0
        for w in kws:
            if w in hay:
                sc += 3 if r.get("source") == "user" else 2  # prefer MY B-ROLL cleanly on tie
        if r.get("favorite"):
            sc += 1
        if sc > best_sc:
            best_sc = sc
            best = r
    return best, best_sc
