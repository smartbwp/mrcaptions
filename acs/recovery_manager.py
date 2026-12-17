"""Atomic Project Safety, Incremental Recovery Journal, Backup Rotation & Crash Recovery."""
import json
import os
import shutil
import threading
import time

from . import projects
from .paths import USERDATA

REC_DIR = os.path.join(USERDATA, "recovery")
LOCK_FILE = os.path.join(REC_DIR, "session.lock")
CP_DIR = os.path.join(REC_DIR, "checkpoints")
BK_DIR = os.path.join(REC_DIR, "backups")


class RecoveryManager:
    """Crash-safe atomic checkpointing, journal logging, backup rotation, and unclean-exit recovery."""

    def __init__(self, rec_dir: str = REC_DIR):
        self.rec_dir = rec_dir
        self.lock_file = os.path.join(rec_dir, "session.lock")
        self.cp_dir = os.path.join(rec_dir, "checkpoints")
        self.bk_dir = os.path.join(rec_dir, "backups")
        self._lock = threading.RLock()
        self.last_saved_at = 0.0
        self.last_status = "Ready"

    def _ensure_dirs(self):
        os.makedirs(self.cp_dir, exist_ok=True)
        os.makedirs(self.bk_dir, exist_ok=True)

    def mark_session_started(self, project_id: str = "", project_name: str = ""):
        with self._lock:
            self._ensure_dirs()
            tmp = self.lock_file + ".tmp"
            data = {
                "os_pid": os.getpid(),
                "project_id": project_id or "",
                "project_name": project_name or "Untitled",
                "started_at": time.time(),
            }
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.lock_file)

    def mark_session_clean(self):
        with self._lock:
            if os.path.isfile(self.lock_file):
                try:
                    os.remove(self.lock_file)
                except OSError:
                    pass

    @staticmethod
    def validate_state(state) -> bool:
        if not isinstance(state, dict):
            return False
        return any(k in state for k in ("clips", "aclips", "caps", "_name"))

    def validate_checkpoint_file(self, path: str):
        if not path or not os.path.isfile(path):
            return None
        try:
            with open(path, encoding="utf-8") as fh:
                st = json.load(fh)
            return st if self.validate_state(st) else None
        except Exception:
            return None

    def save_checkpoint(self, project_id: str, state: dict, tag: str = "auto", rotate_keep: int = 5) -> bool:
        if not self.validate_state(state):
            return False
        pid = (project_id or "active").replace("/", "_").replace("\\", "_")
        with self._lock:
            self._ensure_dirs()
            cp_path = os.path.join(self.cp_dir, f"cp_{pid}.json")
            tmp = cp_path + ".tmp"
            payload = {
                "project_id": pid,
                "tag": tag,
                "saved_at": time.time(),
                "state": state,
            }
            raw = json.dumps(payload, ensure_ascii=False)
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
            # Keep previous valid checkpoint in backup rotation before replacing
            if os.path.isfile(cp_path):
                stamp = time.strftime("%Y%m%d_%H%M%S")
                bk_p = os.path.join(self.bk_dir, f"bk_{pid}_{stamp}.json")
                try:
                    shutil.copy2(cp_path, bk_p)
                except OSError:
                    pass
                self._prune_backups(pid, rotate_keep)
            os.replace(tmp, cp_path)
            self.last_saved_at = time.time()
            self.last_status = f"Checkpoint saved ({tag})"
            self.mark_session_started(pid, state.get("_name") or pid)
            return True

    def _prune_backups(self, pid: str, keep: int):
        prefix = f"bk_{pid}_"
        try:
            files = sorted(
                (f for f in os.listdir(self.bk_dir) if f.startswith(prefix) and f.endswith(".json")),
                reverse=True,
            )
            for old_f in files[max(1, keep):]:
                try:
                    os.remove(os.path.join(self.bk_dir, old_f))
                except OSError:
                    pass
        except OSError:
            pass

    def append_journal(self, project_id: str, op_name: str, summary: str = ""):
        pid = (project_id or "active").replace("/", "_").replace("\\", "_")
        with self._lock:
            self._ensure_dirs()
            jp = os.path.join(self.cp_dir, f"journal_{pid}.jsonl")
            entry = {"ts": round(time.time(), 2), "op": op_name, "summary": (summary or "")[:160]}
            try:
                with open(jp, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            except OSError:
                pass

    def detect_unclean_shutdown(self):
        """Return validated recovery candidate dict if previous session did not exit cleanly, else None."""
        if not os.path.isfile(self.lock_file):
            return None
        lock_info = {}
        try:
            with open(self.lock_file, encoding="utf-8") as fh:
                lock_info = json.load(fh)
        except Exception:
            lock_info = {}

        # Pick newest valid checkpoint matching lock project_id or any valid checkpoint
        cand_files = []
        pid = (lock_info.get("project_id") or "").replace("/", "_").replace("\\", "_")
        if pid:
            p = os.path.join(self.cp_dir, f"cp_{pid}.json")
            if os.path.isfile(p):
                cand_files.append(p)
        if os.path.isdir(self.cp_dir):
            others = [os.path.join(self.cp_dir, f) for f in os.listdir(self.cp_dir)
                      if f.startswith("cp_") and f.endswith(".json")]
            others.sort(key=os.path.getmtime, reverse=True)
            for o in others:
                if o not in cand_files:
                    cand_files.append(o)

        for cp in cand_files:
            try:
                with open(cp, encoding="utf-8") as fh:
                    doc = json.load(fh)
                st = doc.get("state")
                if not self.validate_state(st):
                    continue
                jp = os.path.join(self.cp_dir, f"journal_{doc.get('project_id', 'active')}.jsonl")
                j_lines = []
                if os.path.isfile(jp):
                    with open(jp, encoding="utf-8", errors="replace") as jfh:
                        j_lines = [json.loads(ln) for ln in jfh.read().splitlines()[-8:] if ln.strip()]
                return {
                    "project_id": doc.get("project_id") or "",
                    "project_name": st.get("_name") or lock_info.get("project_name") or "Recovered Project",
                    "saved_at": float(doc.get("saved_at") or os.path.getmtime(cp)),
                    "tag": doc.get("tag") or "auto",
                    "clips_count": len(st.get("clips") or []),
                    "caps_count": len(st.get("caps") or []),
                    "state": st,
                    "checkpoint_path": cp,
                    "journal": j_lines,
                }
            except Exception:
                continue
        return None


RECOVERY = RecoveryManager()
