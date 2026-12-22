"""Sign in to YouTube (Google's official sign-in for desktop apps) so the Brain can learn where the user's own
viewers stop watching.

How the sign-in works (OAuth 2.0 for installed apps, with PKCE and a loopback address, as Google documents it):
  1. MrCaptions opens a tiny web server on this PC only (127.0.0.1, a free port) and opens the user's browser on
     Google's own sign-in page. MrCaptions never sees the Google password.
  2. The user picks their channel's Google account and allows "See YouTube Analytics reports" and "View your
     YouTube account" (read only: MrCaptions can't upload, change or delete anything).
  3. Google sends the browser back to 127.0.0.1 with a one-time code; MrCaptions trades it for a token.
  4. The long-lived token is kept in the Brain's folder on this PC, locked to the Windows user (Windows DPAPI).
     Sign out deletes it and tells Google to cancel it.

What it needs from the developer (never from the user): a Google Cloud project with the YouTube Data API v3 and the
YouTube Analytics API turned on, an OAuth consent screen, and an OAuth client of type "Desktop app". Its client ID
(and the client secret Google issues with desktop clients, which Google says is not a real secret for installed apps)
reach the app at build time (acs/_yt_client.py, made by the build from repository secrets, never committed), or for
testing from the settings / the MRC_YT_CLIENT_ID and MRC_YT_CLIENT_SECRET environment variables. Without them the
YouTube switch stays off with "Coming later".

Nothing here needs Qt: tests/youtube_auth_test.py runs the whole flow against a fake Google on this PC.
"""
import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import socketserver
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .store import BRAIN_DIR

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
DATA_API = "https://www.googleapis.com/youtube/v3"
SCOPES = ("https://www.googleapis.com/auth/yt-analytics.readonly",
          "https://www.googleapis.com/auth/youtube.readonly")
TOKEN_FILE = os.path.join(BRAIN_DIR, "youtube_token.json")
LEARN_EVERY = 24 * 3600       # look at the channel at most once a day
MAX_VIDEOS = 10               # the newest videos are the ones that say most about the next one


class SignInError(Exception):
    """Plain words for the user, e.g. "You closed the sign-in page." """


# ---------------------------------------------------------------------------- the app's Google client
def client(settings=None):
    """(client_id, client_secret) or (None, None). Order: build file, settings, environment."""
    cid = sec = None
    try:
        from .. import _yt_client as B   # written by the Windows build from repository secrets
        cid, sec = getattr(B, "CLIENT_ID", None), getattr(B, "CLIENT_SECRET", None)
    except Exception:
        pass
    s = settings or {}
    cid = s.get("brain_youtube_client_id") or cid or os.environ.get("MRC_YT_CLIENT_ID")
    sec = s.get("brain_youtube_client_secret") or sec or os.environ.get("MRC_YT_CLIENT_SECRET")
    cid = (cid or "").strip() or None
    return cid, ((sec or "").strip() or None)


def available(settings=None):
    """Can this build sign in to YouTube at all?"""
    return client(settings)[0] is not None


# ---------------------------------------------------------------------------- PKCE (RFC 7636)
def _b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def new_verifier():
    return _b64url(secrets.token_bytes(48))   # 64 characters from the allowed set


def challenge(verifier):
    return _b64url(hashlib.sha256(verifier.encode("ascii")).digest())


def auth_url(client_id, redirect_uri, state, code_challenge, login_hint=None):
    q = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": " ".join(SCOPES),
         "state": state, "code_challenge": code_challenge, "code_challenge_method": "S256",
         "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"}
    if login_hint:
        q["login_hint"] = login_hint
    return AUTH_URL + "?" + urllib.parse.urlencode(q)


# ---------------------------------------------------------------------------- the loopback answer
_DONE_PAGE = (b"<!doctype html><meta charset='utf-8'><title>MrCaptions</title><body style='font-family:Segoe UI,"
              b"Arial;background:#1B1D20;color:#F0F2F5;text-align:center;padding-top:80px'><h2>%s</h2>"
              b"<p>You can close this tab and go back to MrCaptions.</p></body>")


class _Catcher(socketserver.TCPServer):
    allow_reuse_address = False

    def __init__(self, state):
        self.state = state
        self.result = None          # {"code": ...} or {"error": ...}
        self.got = threading.Event()
        super().__init__(("127.0.0.1", 0), _Handler)


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):   # no console output
        pass

    def do_GET(self):
        srv = self.server
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        one = {k: v[0] for k, v in q.items() if v}
        if "code" not in one and "error" not in one:
            self.send_response(404)
            self.end_headers()
            return
        if one.get("state") != srv.state:
            # not our sign-in (another tab, an old link): ignore it and keep waiting
            self.send_response(400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(_DONE_PAGE % b"This sign-in link is not the one MrCaptions opened.")
            return
        ok = "code" in one
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(_DONE_PAGE % (b"Signed in. MrCaptions can now learn from your channel." if ok
                                       else b"Sign-in cancelled."))
        if srv.result is None:
            srv.result = {"code": one["code"]} if ok else {"error": one.get("error", "access_denied")}
            srv.got.set()


def _post(url, fields, opener, timeout=20):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode("ascii"), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded",
                                          "User-Agent": "MrCaptions"})
    try:
        with opener(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:
            body = {}
        raise SignInError(_google_words(body.get("error"), body.get("error_description"))) from e


def _google_words(err, desc=""):
    return {"invalid_grant": "The sign-in ran out or was cancelled. Please sign in again.",
            "access_denied": "You didn't allow MrCaptions to read your channel's numbers.",
            "invalid_client": "This MrCaptions build can't sign in to YouTube (its Google client is not set up).",
            "unauthorized_client": "This MrCaptions build can't sign in to YouTube (its Google client is not "
                                   "set up)."}.get(err or "", "Google said: %s" % (desc or err or "unknown error"))


def sign_in(settings=None, open_browser=None, timeout=300, opener=urllib.request.urlopen, cancel=None,
            store_path=TOKEN_FILE):
    """The whole sign-in. Blocks until the user finishes in the browser (or `timeout` s, or cancel() is true).
    open_browser(url) shows Google's page (default: the system browser). Returns the saved token dict."""
    cid, sec = client(settings)
    if not cid:
        raise SignInError("This MrCaptions build can't sign in to YouTube yet.")
    state = secrets.token_urlsafe(24)
    verifier = new_verifier()
    srv = _Catcher(state)
    port = srv.server_address[1]
    redirect = "http://127.0.0.1:%d" % port
    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    th.start()
    try:
        url = auth_url(cid, redirect, state, challenge(verifier))
        if open_browser is None:
            import webbrowser
            open_browser = webbrowser.open
        open_browser(url)
        t_end = time.time() + timeout
        while not srv.got.wait(0.25):
            if time.time() > t_end:
                raise SignInError("The sign-in took too long. Please try again.")
            if cancel is not None and cancel():
                raise SignInError("Sign-in cancelled.")
        res = srv.result
    finally:
        srv.shutdown()
        srv.server_close()
    if "error" in res:
        raise SignInError(_google_words(res["error"]))
    fields = {"code": res["code"], "client_id": cid, "redirect_uri": redirect, "grant_type": "authorization_code",
              "code_verifier": verifier}
    if sec:
        fields["client_secret"] = sec
    tok = _post(TOKEN_URL, fields, opener)
    if not tok.get("access_token"):
        raise SignInError("Google did not give MrCaptions access. Please try again.")
    granted = set((tok.get("scope") or " ".join(SCOPES)).split())
    if SCOPES[0] not in granted:
        raise SignInError("MrCaptions needs \"See YouTube Analytics reports\" ticked to learn from your channel.")
    tok["expires_at"] = time.time() + float(tok.get("expires_in") or 3600) - 60
    save_token(tok, store_path)
    return tok


# ---------------------------------------------------------------------------- the saved token
def _protect(raw):
    """Lock bytes to this Windows user (DPAPI). Elsewhere (tests, Linux) the file is only readable by the user."""
    if os.name != "nt":
        return "plain:" + base64.b64encode(raw).decode("ascii")
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in, blob_out = BLOB(len(raw), buf), BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(blob_in), "MrCaptions YouTube", None, None, None,
                                                  0x1, ctypes.byref(blob_out)):   # CRYPTPROTECT_UI_FORBIDDEN
        raise OSError("CryptProtectData failed")
    try:
        data = ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)
    return "dpapi:" + base64.b64encode(data).decode("ascii")


def _unprotect(text):
    kind, _, b64 = (text or "").partition(":")
    raw = base64.b64decode(b64)
    if kind == "plain":
        return raw
    if kind != "dpapi" or os.name != "nt":
        raise ValueError("unknown token format")
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob_in, blob_out = BLOB(len(raw), buf), BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0x1,
                                                    ctypes.byref(blob_out)):
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def save_token(tok, path=TOKEN_FILE):
    keep = {k: tok[k] for k in ("access_token", "refresh_token", "expires_at", "scope", "channel") if k in tok}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"v": 1, "data": _protect(json.dumps(keep).encode("utf-8"))}, fh)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def load_token(path=TOKEN_FILE):
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return json.loads(_unprotect(d["data"]).decode("utf-8"))
    except Exception:
        return None


def signed_in(path=TOKEN_FILE):
    t = load_token(path)
    return bool(t and t.get("refresh_token"))


def access_token(settings=None, path=TOKEN_FILE, opener=urllib.request.urlopen):
    """A working access token (refreshed when it ran out), or raises SignInError (then the user signs in again)."""
    tok = load_token(path)
    if not tok:
        raise SignInError("Not signed in to YouTube.")
    if tok.get("access_token") and float(tok.get("expires_at") or 0) > time.time():
        return tok["access_token"]
    if not tok.get("refresh_token"):
        raise SignInError("Please sign in to YouTube again.")
    cid, sec = client(settings)
    if not cid:
        raise SignInError("This MrCaptions build can't sign in to YouTube yet.")
    fields = {"client_id": cid, "grant_type": "refresh_token", "refresh_token": tok["refresh_token"]}
    if sec:
        fields["client_secret"] = sec
    try:
        new = _post(TOKEN_URL, fields, opener)
    except SignInError:
        sign_out(path=path, revoke=False)   # Google cancelled it (signed out elsewhere, password changed ...)
        raise SignInError("YouTube signed MrCaptions out. Please sign in again.")
    tok["access_token"] = new["access_token"]
    tok["expires_at"] = time.time() + float(new.get("expires_in") or 3600) - 60
    save_token(tok, path)
    return tok["access_token"]


def sign_out(path=TOKEN_FILE, revoke=True, opener=urllib.request.urlopen):
    """Forget the token on this PC and (by default) ask Google to cancel it."""
    tok = load_token(path)
    try:
        os.remove(path)
    except OSError:
        pass
    if revoke and tok and (tok.get("refresh_token") or tok.get("access_token")):
        try:
            _post(REVOKE_URL, {"token": tok.get("refresh_token") or tok["access_token"]}, opener, timeout=10)
        except Exception:
            pass   # offline or already cancelled: the token is gone from this PC either way
    return True


# ---------------------------------------------------------------------------- learning from the channel
def _get(url, token, opener, timeout=20):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "User-Agent": "MrCaptions"})
    with opener(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def iso_seconds(text):
    """YouTube's ISO 8601 length ("PT1H2M3S") in seconds."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", text or "")
    if not m:
        return 0.0
    d, h, mi, s = (float(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def recent_videos(token, n=MAX_VIDEOS, opener=urllib.request.urlopen):
    """[(video id, seconds, title)] of the channel's newest uploads."""
    ch = _get(DATA_API + "/channels?part=contentDetails,snippet&mine=true", token, opener)
    items = ch.get("items") or []
    if not items:
        return []
    uploads = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    pl = _get(DATA_API + "/playlistItems?" + urllib.parse.urlencode(
        {"part": "contentDetails", "playlistId": uploads, "maxResults": max(1, min(50, n))}), token, opener)
    ids = [it["contentDetails"]["videoId"] for it in pl.get("items") or [] if it.get("contentDetails")]
    if not ids:
        return []
    vs = _get(DATA_API + "/videos?" + urllib.parse.urlencode({"part": "contentDetails,snippet", "id": ",".join(ids)}),
              token, opener)
    out = []
    for v in vs.get("items") or []:
        out.append((v["id"], iso_seconds(v["contentDetails"].get("duration")), v.get("snippet", {}).get("title", "")))
    return out


def learn(store, settings=None, opener=urllib.request.urlopen, force=False, now=None, token_path=TOKEN_FILE):
    """Read the retention of the newest videos not learned yet and keep the lessons in the Brain.
    Returns (videos read, lessons added). Runs at most once a day unless force."""
    from . import youtube as YT
    now = now or time.time()
    last = float((settings or {}).get("brain_youtube_last") or 0)
    if not force and now - last < LEARN_EVERY:
        return 0, 0
    tok = access_token(settings, path=token_path, opener=opener)
    seen = {ls.get("video") for ls in store.lessons() if ls.get("source") == "youtube"}
    n_vid = n_les = 0
    for vid, secs, _title in recent_videos(tok, opener=opener):
        if vid in seen or secs < 15:
            continue
        try:
            curve = YT.fetch_curve(tok, vid, opener=opener)
        except Exception:
            continue
        lessons = YT.lessons_from_curve(secs, curve, vid)
        n_vid += 1
        if not lessons:
            # remember that this video was read (a start that holds well teaches "intro is fine")
            lessons = [{"rule": "read", "source": "youtube", "video": vid}]
        for ls in lessons:
            store.add_lesson(ls)
            n_les += ls.get("rule") != "read"
    if settings is not None:
        settings["brain_youtube_last"] = now
    return n_vid, n_les
