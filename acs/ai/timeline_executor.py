"""Executes validated EditingPlans atomically on MainWindow with Undo/Redo & cancellation."""
from .ai_session_history import AISessionHistory
from .command_schema import EditingPlan
from .operation_registry import OperationRegistry


class TimelineExecutor:
    """Runs validated EditingPlans against the active editor inside a single undoable transaction."""

    def __init__(self, registry: OperationRegistry = None, history: AISessionHistory = None):
        self.registry = registry or OperationRegistry()
        self.history = history or AISessionHistory()

    def execute_plan(self, win, plan: EditingPlan, cancel=None, on_step=None) -> dict:
        if win is None:
            return {"ok": False, "error": "No main window active.", "results": []}
        if not plan.operations:
            return {"ok": False, "error": "Editing plan contains no operations.", "results": []}

        undo_before = len(getattr(win, "undo_stack", []))
        win.push_undo()
        results = []
        applied = 0
        cancelled = False

        try:
            for idx, op in enumerate(plan.operations):
                if cancel is not None and cancel.is_set():
                    cancelled = True
                    break
                ok, msg = self.registry.execute_one(win, op)
                results.append({"step": idx + 1, "type": op.type, "ok": bool(ok), "message": msg})
                if ok:
                    applied += 1
                if on_step:
                    on_step(idx + 1, len(plan.operations), msg)

            if cancelled or applied == 0:
                # Roll back cleanly if cancelled mid-batch or zero operations succeeded
                win.undo()
                return {
                    "ok": False,
                    "cancelled": cancelled,
                    "error": "AI execution cancelled and rolled back." if cancelled else (results[0]["message"] if results else "No edits applied."),
                    "results": results,
                }

            if hasattr(win, "playing") and win.playing and hasattr(win, "pause"):
                try:
                    win.pause()
                except Exception:
                    pass
            win._seq_changed(keep_player=False)
            if hasattr(win, "caps_changed"):
                win.caps_changed(push=False)
            self.history.record_applied(plan.summary, applied, undo_before)
            return {
                "ok": True,
                "applied": applied,
                "total": len(plan.operations),
                "results": results,
                "summary": plan.summary,
            }
        except Exception as e:
            try:
                win.undo()
            except Exception:
                pass
            return {"ok": False, "error": str(e), "results": results}
