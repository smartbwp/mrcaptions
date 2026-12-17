"""Session history tracker allowing exact 1-click Undo of AI-applied edits."""
import time


class AISessionHistory:
    """Tracks applied AI editing transactions paired with MainWindow undo depth."""

    def __init__(self):
        self._applied = []  # [{"id", "summary", "op_count", "undo_depth_before", "ts"}]

    def record_applied(self, summary: str, op_count: int, undo_depth_before: int):
        self._applied.append({
            "id": f"ai_{len(self._applied) + 1}",
            "summary": summary,
            "op_count": int(op_count),
            "undo_depth_before": int(undo_depth_before),
            "ts": time.time(),
        })

    def can_undo(self, win) -> bool:
        return bool(self._applied and win is not None and getattr(win, "undo_stack", None))

    def undo_last(self, win):
        if not self.can_undo(win):
            return None
        entry = self._applied.pop()
        win.undo()
        return entry

    def entries(self):
        return list(self._applied)
