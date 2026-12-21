"""What the brain has learned, kept in one small JSON file on this PC.

Nothing here leaves the PC. The only thing that ever may (and only when the user turns on "Share anonymous counts")
is `anonymous_counts()`: how often each kind of suggestion was kept or skipped, with no names, text or video.

Learning is slow on purpose, so one odd click never changes how the brain behaves:
  * a suggestion kind is only hidden after the user has turned it down many times in a row (see `wants`);
  * a habit ("1.2x speed on talking clips") is only offered after it was seen `HABIT_MIN` times;
  * an undo counts as a stronger "no" than a skip.
"""
import json
import os
import threading
import time

try:
    from ..paths import USERDATA
except Exception:  # tests may import the file on its own
    USERDATA = os.path.join(os.path.expanduser("~"), ".mrcaptions")

BRAIN_DIR = os.path.join(USERDATA, "brain")
STORE_FILE = os.path.join(BRAIN_DIR, "brain.json")

OUTCOMES = ("kept", "skipped", "undone", "changed")
HABIT_MIN = 3            # times an edit must repeat before the brain offers it everywhere
HIDE_AFTER = 8           # decisions on one kind before the brain may stop showing it
HIDE_BELOW = 0.2         # ... and only if the user kept fewer than this share
MAX_LESSONS = 200
MAX_WORDS = 2000
VERSION = 1


def _empty():
    return {"version": VERSION, "learning": True, "choices": {}, "habits": {}, "words": {}, "lessons": [],
            "created": time.time()}


class BrainStore:
    """Thread-safe, crash-safe (write to temp then replace) memory of the user's choices."""

    def __init__(self, path=STORE_FILE):
        self.path = path
        self._lock = threading.RLock()
        self.data = _empty()
        self.shared = {}   # kind -> keep rate of all users (shared.py), the starting point before own choices
        self._load()

    # ------------------------------------------------------------------ file
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                d = json.load(fh)
            if isinstance(d, dict):
                base = _empty()
                base.update({k: v for k, v in d.items() if k in base})
                self.data = base
        except (OSError, ValueError):
            pass

    def save(self):
        with self._lock:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(self.data, fh, ensure_ascii=False, indent=1)
                os.replace(tmp, self.path)
                return True
            except OSError:
                return False  # a full disk must never break editing

    # ------------------------------------------------------------------ on / off
    @property
    def learning(self):
        return bool(self.data.get("learning", True))

    def set_learning(self, on):
        with self._lock:
            self.data["learning"] = bool(on)
            self.save()

    def forget_all(self):
        """The "Forget everything" button: wipe the file and start fresh (learning stays as the user set it)."""
        with self._lock:
            keep = self.learning
            self.data = _empty()
            self.data["learning"] = keep
            try:
                os.remove(self.path)
            except OSError:
                pass
            self.save()

    # ------------------------------------------------------------------ choices on suggestions
    def record(self, kind, outcome):
        """User reacted to a suggestion of `kind`: kept / skipped / undone / changed."""
        if outcome not in OUTCOMES or not self.learning:
            return
        with self._lock:
            c = self.data["choices"].setdefault(kind, {o: 0 for o in OUTCOMES})
            c[outcome] = int(c.get(outcome, 0)) + 1
            # a short memory of the latest answers, so the brain notices when the user changes their mind
            recent = c.setdefault("recent", [])
            recent.append(outcome)
            del recent[:-12]
            self.save()

    def confidence(self, kind):
        """0..1, how likely the user wants this kind of suggestion. Starts at what all users do (or 0.5) and moves
        slowly with this user's own choices."""
        c = self.data["choices"].get(kind) or {}
        yes = c.get("kept", 0) + 0.5 * c.get("changed", 0)
        no = c.get("skipped", 0) + 2.0 * c.get("undone", 0)
        if kind in self.shared:
            w = 6.0  # the shared rate counts like 6 of the user's own decisions
            return (yes + w * self.shared[kind]) / (yes + no + w)
        return (yes + 2.0) / (yes + no + 4.0)

    def decisions(self, kind):
        c = self.data["choices"].get(kind) or {}
        return sum(int(c.get(o, 0)) for o in OUTCOMES)

    def wants(self, kind):
        """False only when the user has clearly and recently said no to this kind many times."""
        c = self.data["choices"].get(kind) or {}
        if self.decisions(kind) < HIDE_AFTER:
            return True
        recent = c.get("recent", [])[-HIDE_AFTER:]
        if any(o in ("kept", "changed") for o in recent):
            return True
        return self.confidence(kind) >= HIDE_BELOW

    # ------------------------------------------------------------------ habits (repeat-my-edit)
    @staticmethod
    def _habit_key(name, value):
        return "%s=%s" % (name, json.dumps(value, sort_keys=True, ensure_ascii=False))

    def note_habit(self, name, value):
        """The user did edit `name` with `value` (e.g. speed=1.2) once more. Returns how often it was seen."""
        if not self.learning:
            return 0
        with self._lock:
            h = self.data["habits"].setdefault(self._habit_key(name, value),
                                                {"name": name, "value": value, "count": 0, "remember": False})
            h["count"] = int(h.get("count", 0)) + 1
            h["last"] = time.time()
            self.save()
            return h["count"]

    def habit(self, name, value):
        return self.data["habits"].get(self._habit_key(name, value))

    def habit_ready(self, name, value):
        h = self.habit(name, value)
        return bool(h) and (h.get("remember") or int(h.get("count", 0)) >= HABIT_MIN)

    def remember_habit(self, name, value, on=True):
        """The "Remember it" switch: offer this edit on new projects too."""
        with self._lock:
            h = self.data["habits"].setdefault(self._habit_key(name, value),
                                                {"name": name, "value": value, "count": HABIT_MIN})
            h["remember"] = bool(on)
            self.save()

    def remembered_habits(self):
        return [h for h in self.data["habits"].values() if h.get("remember")]

    # ------------------------------------------------------------------ caption dictionary
    def learn_word(self, wrong, right):
        """The user corrected a caption word (a name, a spelling). Next time the brain fixes it by itself
        in its caption suggestion."""
        wrong, right = (wrong or "").strip(), (right or "").strip()
        if not wrong or not right or wrong == right or not self.learning:
            return
        with self._lock:
            w = self.data["words"]
            ent = w.get(wrong.lower())
            if ent and ent.get("right") == right:
                ent["count"] = int(ent.get("count", 1)) + 1
            else:
                w[wrong.lower()] = {"right": right, "count": 1}
            if len(w) > MAX_WORDS:  # drop the least used
                for k, _ in sorted(w.items(), key=lambda kv: kv[1].get("count", 1))[:len(w) - MAX_WORDS]:
                    w.pop(k, None)
            self.save()

    def forget_word(self, wrong):
        with self._lock:
            self.data["words"].pop((wrong or "").strip().lower(), None)
            self.save()

    def word_fix(self, word):
        """Learned spelling for `word`, keeping punctuation around it; None if nothing learned."""
        core = word.strip(".,!?;:\"'()[]{}۔،؟")
        ent = self.data["words"].get(core.lower())
        if not core or not ent:
            return None
        return word.replace(core, ent["right"], 1)

    # ------------------------------------------------------------------ lessons (viewer drop-off)
    def add_lesson(self, lesson):
        """A rule learned from the user's own published videos, e.g.
        {"rule": "intro_max", "value": 8.0, "drop": 0.35, "source": "youtube", "video": "<id>"}."""
        if not self.learning:
            return
        with self._lock:
            lessons = self.data["lessons"]
            lessons.append(dict(lesson, at=time.time()))
            del lessons[:-MAX_LESSONS]
            self.save()

    def lessons(self, rule=None):
        ls = self.data.get("lessons", [])
        return [x for x in ls if rule is None or x.get("rule") == rule]

    # ------------------------------------------------------------------ for the settings dialog
    def summary(self):
        choices = sum(self.decisions(k) for k in self.data["choices"])
        return {"choices": choices,
                "habits": len([h for h in self.data["habits"].values()
                               if h.get("remember") or h.get("count", 0) >= HABIT_MIN]),
                "words": len(self.data["words"]),
                "lessons": len(self.data["lessons"])}

    def anonymous_counts(self):
        """The ONLY data that may be shared, and only with the user's permission: per-kind counts."""
        return {k: {o: int(v.get(o, 0)) for o in OUTCOMES} for k, v in self.data["choices"].items()}
