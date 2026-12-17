"""Centralized 10-tier Priority Background Task Scheduler integrated with ResourceBudgetManager."""
from dataclasses import dataclass, field
import heapq
import threading
import time
import uuid

from .resource_budget import BUDGET

# Explicit Phase 6 priorities (lower number = higher priority)
P_GUI = 1
P_PLAYBACK = 2
P_EDIT = 3
P_PREVIEW_RENDER = 4
P_EXPORT = 5
P_AUDIO = 6
P_PROXY = 7
P_THUMBNAIL = 8
P_INDEXING = 9
P_AI_OPTIONAL = 10


@dataclass(order=True)
class ScheduledTask:
    priority: int
    seq: int
    task_id: str = field(compare=False)
    name: str = field(compare=False)
    subsystem: str = field(compare=False)
    fn: object = field(compare=False, repr=False)
    dedupe_key: str = field(compare=False, default="")
    est_mb: float = field(compare=False, default=32.0)
    on_done: object = field(compare=False, default=None, repr=False)
    on_error: object = field(compare=False, default=None, repr=False)
    on_progress: object = field(compare=False, default=None, repr=False)
    cancel: threading.Event = field(compare=False, default_factory=threading.Event)
    state: str = field(compare=False, default="queued")
    progress: float = field(compare=False, default=0.0)


class BackgroundTaskScheduler:
    """Resource-aware cooperative priority queue with deduplication and pause threshold."""

    def __init__(self, budget=BUDGET, max_queue: int = 128):
        self.budget = budget
        self.max_queue = max_queue
        self._lock = threading.RLock()
        self._cv = threading.Condition(self._lock)
        self._pq = []
        self._dedupe_active = set()
        self._running = {}   # task_id -> ScheduledTask
        self._seq = 0
        self._paused_above_priority = 99  # e.g. set to P_PLAYBACK or P_EXPORT to pause background jobs >= threshold
        self._stop = False
        self._workers = []
        self._started = False

    def start(self, worker_threads: int = 4):
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop = False
            for i in range(max(1, worker_threads)):
                t = threading.Thread(target=self._loop, name=f"ACS-Sched-{i}", daemon=True)
                t.start()
                self._workers.append(t)

    def shutdown(self):
        with self._lock:
            self._stop = True
            self._started = False
            self._workers.clear()
            for _p, _s, tk in self._pq:
                tk.cancel.set()
            for tk in self._running.values():
                tk.cancel.set()
            self._cv.notify_all()

    def pause_low_priority(self, min_priority_to_pause: int = P_PROXY):
        """Suspend starting any queued tasks with priority >= `min_priority_to_pause`."""
        with self._lock:
            self._paused_above_priority = int(min_priority_to_pause)
            self._cv.notify_all()

    def resume_all(self):
        with self._lock:
            self._paused_above_priority = 99
            self._cv.notify_all()

    def submit(self, name: str, fn, priority: int = P_THUMBNAIL, subsystem: str = "bg",
               dedupe_key: str = "", est_mb: float = 32.0, on_done=None, on_error=None, on_progress=None) -> str:
        with self._lock:
            if not self._started:
                self.start(4)
            if dedupe_key and dedupe_key in self._dedupe_active:
                return ""
            if len(self._pq) >= self.max_queue and priority >= P_PROXY:
                return ""
            self._seq += 1
            tid = uuid.uuid4().hex[:10]
            task = ScheduledTask(
                priority=int(priority), seq=self._seq, task_id=tid, name=name, subsystem=subsystem,
                fn=fn, dedupe_key=dedupe_key, est_mb=float(est_mb),
                on_done=on_done, on_error=on_error, on_progress=on_progress,
            )
            if dedupe_key:
                self._dedupe_active.add(dedupe_key)
            heapq.heappush(self._pq, (task.priority, task.seq, task))
            self._cv.notify()
            return tid

    def cancel_task(self, task_id: str):
        with self._lock:
            for _p, _s, tk in self._pq:
                if tk.task_id == task_id:
                    tk.cancel.set()
                    tk.state = "cancelled"
            if task_id in self._running:
                self._running[task_id].cancel.set()

    def cancel_low_priority(self, min_priority: int = P_PROXY):
        with self._lock:
            for _p, _s, tk in self._pq:
                if tk.priority >= min_priority:
                    tk.cancel.set()
            for tk in self._running.values():
                if tk.priority >= min_priority:
                    tk.cancel.set()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "queued": len(self._pq),
                "running": [{"id": tk.task_id, "name": tk.name, "priority": tk.priority, "subsystem": tk.subsystem}
                            for tk in self._running.values()],
                "paused_threshold": self._paused_above_priority,
            }

    def _loop(self):
        while True:
            task = None
            with self._lock:
                while not self._stop:
                    if not self._pq:
                        self._cv.wait(timeout=0.5)
                        continue
                    # Drop cancelled jobs, then start the most urgent job that fits the budget. A long job that
                    # waits (e.g. a proxy) no longer blocks quick ones behind it (filmstrip frames, waveforms).
                    while self._pq and self._pq[0][2].cancel.is_set():
                        _p, _s, dead = heapq.heappop(self._pq)
                        if dead.dedupe_key:
                            self._dedupe_active.discard(dead.dedupe_key)
                    if not self._pq:
                        continue
                    picked = None
                    for entry in sorted(self._pq)[:24]:
                        prio, _seq, cand = entry
                        if cand.cancel.is_set() or prio >= self._paused_above_priority:
                            continue
                        allow_crit = prio <= P_EXPORT
                        ok, _why = self.budget.request_budget(cand.subsystem, worker_slots=1, est_mb=cand.est_mb,
                                                              allow_under_critical=allow_crit)
                        if ok:
                            picked = entry
                            break
                    if picked is None:
                        self._cv.wait(timeout=0.35)
                        continue
                    self._pq.remove(picked)
                    heapq.heapify(self._pq)
                    cand = picked[2]
                    cand.state = "running"
                    self._running[cand.task_id] = cand
                    task = cand
                    break
                if self._stop and task is None:
                    return

            try:
                res = task.fn(task.cancel)
                task.state = "cancelled" if task.cancel.is_set() else "done"
                if task.on_done and not task.cancel.is_set():
                    task.on_done(res)
            except Exception as e:
                task.state = "failed"
                if task.on_error:
                    try:
                        task.on_error(str(e))
                    except Exception:
                        pass
            finally:
                self.budget.release_budget(task.subsystem, worker_slots=1, est_mb=task.est_mb)
                with self._lock:
                    self._running.pop(task.task_id, None)
                    if task.dedupe_key:
                        self._dedupe_active.discard(task.dedupe_key)
                    self._cv.notify_all()


SCHEDULER = BackgroundTaskScheduler()
