"""Suggestions and the Brain that collects and ranks them.

An analyzer is a function `analyze(project, ctx) -> [Suggestion, ...]`:
    project  plain dict: {"clips": [...], "audio": [...], "caps": [...], "duration": float, "path": str}
             (the same dicts the editor saves; analyzers must not change them)
    ctx      {"settings": dict, "store": BrainStore, "online": bool, "cancel": callable or None,
              "deep": bool}  (deep: slow checks that read the media files with FFmpeg may run)

The Brain never applies anything. The UI shows the list; when the user presses a suggestion's button the UI applies
it through the editor's undo, then calls `brain.decide(s, "kept")`. Skip -> "skipped", Undo afterwards -> "undone",
user edits the result -> "changed". That is all the learning there is to wire up.
"""
import itertools
import traceback
from dataclasses import dataclass, field

from .store import BrainStore

_ids = itertools.count(1)

# kind -> how much it matters before learning (0..1). Kinds the user keeps rise, kinds they skip sink.
BASE_WEIGHT = {
    "silence": 0.8, "retake": 0.85, "broll": 0.6, "caption_fix": 0.75, "caption_split": 0.55,
    "hook": 0.5, "retention": 0.7, "audio_mix": 0.6, "loudness": 0.55, "habit": 0.9, "copyright": 0.95,
    "roman_urdu": 0.4, "export_fix": 1.0,
}


@dataclass
class Suggestion:
    kind: str                      # one of BASE_WEIGHT's keys (or a new one)
    title: str                     # short, plain words: "3 silences found (2.4 s in total)"
    detail: str = ""               # one line: where and why
    action: str = "Fix"            # button label: what pressing it does, in plain words: "Remove first try"
    skip: str = "Skip"             # label of the "no" button: "Keep both", "Leave it"
    at: float = None               # timeline seconds to jump to, if any
    span: tuple = None             # (start, end) on the timeline to mark, if any
    data: dict = field(default_factory=dict)   # what the UI needs to apply it
    level: str = "info"            # "info" (green) or "warn" (amber)
    weight: float = None           # overrides BASE_WEIGHT for this one
    id: str = ""
    score: float = 0.0

    def __post_init__(self):
        if not self.id:
            self.id = "s%d" % next(_ids)


class Brain:
    def __init__(self, store=None, analyzers=None):
        self.store = store or BrainStore()
        self.analyzers = dict(analyzers or {})
        self.errors = []
        self.hidden = {}   # kind -> count hidden by learning (shown as "you usually skip these")

    def register(self, name, fn):
        self.analyzers[name] = fn

    def analyze(self, project, settings=None, online=False, cancel=None, only=None, deep=False):
        """Run analyzers and return suggestions, best first. An analyzer that breaks is skipped (and remembered in
        `errors`), so one bad analyzer never hides the others."""
        ctx = {"settings": settings or {}, "store": self.store, "online": bool(online), "cancel": cancel,
               "deep": bool(deep)}
        out, self.errors, self.hidden = [], [], {}
        for name, fn in self.analyzers.items():
            if only and name not in only:
                continue
            if cancel and cancel():
                break
            try:
                out.extend(s for s in (fn(project, ctx) or []) if isinstance(s, Suggestion))
            except Exception:
                self.errors.append((name, traceback.format_exc(limit=3)))
        ranked = []
        for s in out:
            if not self.store.wants(s.kind):
                self.hidden[s.kind] = self.hidden.get(s.kind, 0) + 1
                continue
            w = s.weight if s.weight is not None else BASE_WEIGHT.get(s.kind, 0.5)
            boost = 0.25 if s.level == "warn" else 0.0
            s.score = round(w * (0.5 + self.store.confidence(s.kind)) + boost, 4)
            ranked.append(s)
        ranked.sort(key=lambda s: (-s.score, s.at if s.at is not None else 1e9))
        return ranked

    def decide(self, suggestion, outcome):
        """The user kept / skipped / undid / changed a suggestion. This is how the brain learns."""
        kind = suggestion.kind if isinstance(suggestion, Suggestion) else str(suggestion)
        self.store.record(kind, outcome)
