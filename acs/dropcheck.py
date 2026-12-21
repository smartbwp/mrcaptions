"""Why files dragged in from Explorer may never reach MrCaptions.

Windows does not let a program that runs as administrator take drag-and-drop from Explorer (which runs as the
normal user): the drag shows a "not allowed" cursor and the drop never arrives, so nothing in the app can see it
fail. The app tells the user once per run when it was started that way."""
import os


def is_elevated():
    """True when this process runs as administrator on Windows (False elsewhere or when it cannot tell)."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False
