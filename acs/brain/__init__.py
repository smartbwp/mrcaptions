"""MrCaptions AI Brain: a small, self-learning helper inside the editor.

It looks at the project, suggests fixes (silences, repeated takes, B-roll, captions, viewer drop-off, music
copyright risk, repeated edits) and learns from what the user keeps, skips, undoes or changes. It NEVER changes the
edit on its own: every suggestion is applied only when the user presses its button, through the editor's normal undo.

Parts:
    store     what the brain has learned (one small JSON file on this PC; "Forget everything" deletes it)
    net       online / PC-only switch and a queue for work that waits for the internet
    suggest   the Suggestion type and the Brain that runs analyzers and ranks what they find
    selffix   export / crash doctor: plain-language cause, safe automatic fixes, opt-in bug report
"""
from .store import BrainStore  # noqa: F401
from .suggest import Brain, Suggestion  # noqa: F401

__all__ = ["BrainStore", "Brain", "Suggestion"]
