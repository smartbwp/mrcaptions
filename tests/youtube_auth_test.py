"""YouTube sign-in for the audience coach (acs/brain/youtube_auth.py), against a fake Google on this PC.

No Google account, client or internet is used: the browser is played by a function that "signs in" and calls the
app's loopback address, and Google's token and API answers come from a fake opener. Checks: Google's sign-in URL
(PKCE S256, read-only scopes, loopback redirect), a wrong state is ignored, the code is traded with the verifier,
the token is saved locked (never in plain text), refreshed when it runs out, signed out (and cancelled at Google),
a cancelled or refused sign-in, and learning lessons from the newest videos (once a day, no repeats).

    python tests/youtube_auth_test.py
"""
import base64
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

os.environ.setdefault("MRC_NO_TELEMETRY", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from acs.brain import youtube_auth as YA  # noqa: E402
from acs.brain import youtube as YT  # noqa: E402
from acs.brain.store import BrainStore  # noqa: E402

WORK = tempfile.mkdtemp(prefix="mrc_yt_")
TOK = os.path.join(WORK, "youtube_token.json")
SETTINGS = {"brain_youtube_client_id": "test-client.apps.googleusercontent.com",
            "brain_youtube_client_secret": "test-secret"}
ok = True
LOOP = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 127.0.0.1 never goes through a proxy


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + (("  " + str(info)) if info != "" else ""), flush=True)
    ok = ok and bool(cond)


class FakeGoogle:
    """Answers like Google's token, revoke, YouTube Data and YouTube Analytics endpoints."""

    def __init__(self):
        self.calls = []
        self.refresh_ok = True
        self.n = 0

    def __call__(self, req, timeout=None):
        url = req.full_url
        body = urllib.parse.parse_qs(req.data.decode("ascii")) if req.data else {}
        body = {k: v[0] for k, v in body.items()}
        self.calls.append((url.split("?")[0], body, dict(req.header_items())))
        if url == YA.TOKEN_URL and body.get("grant_type") == "authorization_code":
            self.last_code = body
            return self._json({"access_token": "AT1", "refresh_token": "RT-secret-123", "expires_in": 3599,
                               "scope": " ".join(YA.SCOPES), "token_type": "Bearer"})
        if url == YA.TOKEN_URL and body.get("grant_type") == "refresh_token":
            if not self.refresh_ok:
                raise urllib.error.HTTPError(url, 400, "Bad", {}, io.BytesIO(b'{"error": "invalid_grant"}'))
            self.n += 1
            return self._json({"access_token": "AT%d" % (self.n + 1), "expires_in": 3599})
        if url.startswith(YA.REVOKE_URL):
            return self._json({})
        auth = dict(req.header_items()).get("Authorization", "")
        if not auth.startswith("Bearer AT"):
            raise urllib.error.HTTPError(url, 401, "No", {}, io.BytesIO(b"{}"))
        if "/channels?" in url:
            return self._json({"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UUabc"}},
                                          "snippet": {"title": "Test channel"}}]})
        if "/playlistItems?" in url:
            return self._json({"items": [{"contentDetails": {"videoId": v}} for v in ("vidA", "vidB", "vidC")]})
        if "/videos?" in url:
            return self._json({"items": [{"id": "vidA", "contentDetails": {"duration": "PT2M"}, "snippet": {}},
                                         {"id": "vidB", "contentDetails": {"duration": "PT10M5S"}, "snippet": {}},
                                         {"id": "vidC", "contentDetails": {"duration": "PT9S"}, "snippet": {}}]})
        if url.startswith(YT.API):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            check("analytics asks for this channel's own video", q.get("ids") == ["channel==MINE"]
                  and q.get("filters", [""])[0].startswith("video=="))
            # a big early cliff: 1.0 -> 0.55 by 10% of the video, then a steady fall
            rows = [[r / 100.0, (1.0 - 4.5 * r / 100.0) if r <= 10 else (0.55 - 0.002 * (r - 10))]
                    for r in range(0, 101)]
            return self._json({"rows": rows})
        raise AssertionError("unexpected call " + url)

    @staticmethod
    def _json(d):
        class R(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return R(json.dumps(d).encode("utf-8"))


def browser(google_says="code", wrong_state_first=True, seen=None):
    """Plays the user's browser: checks Google's page address, then Google sends it back to 127.0.0.1."""
    def open_url(url):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}
        if seen is not None:
            seen.update(q, _url=url)

        def go():
            time.sleep(0.3)
            red = q["redirect_uri"]
            if wrong_state_first:
                try:
                    LOOP.open(red + "/?code=EVIL&state=not-it", timeout=5).read()
                except urllib.error.HTTPError:
                    pass
            arg = {"code": "CODE-42", "state": q["state"]} if google_says == "code" else \
                {"error": google_says, "state": q["state"]}
            LOOP.open(red + "/?" + urllib.parse.urlencode(arg), timeout=5).read()
        threading.Thread(target=go, daemon=True).start()
        return True
    return open_url


print("== without a client", flush=True)
# only the settings give a client here, even on a PC with a built-in one (acs/_yt_client.py) or the env variables
YA.client = lambda settings=None: ((settings or {}).get("brain_youtube_client_id"),
                                   (settings or {}).get("brain_youtube_client_secret"))
check("a build without a Google client can't sign in", not YA.available({}))
try:
    YA.sign_in({}, open_browser=lambda u: True, store_path=TOK)
    check("sign_in without a client is refused", False)
except YA.SignInError as e:
    check("sign_in without a client is refused", "can't sign in" in str(e), e)
check("the YouTube switch stays off", not YT.enabled({"brain_youtube": True}))

print("== PKCE and Google's page", flush=True)
v = YA.new_verifier()
check("verifier is 43-128 allowed characters", 43 <= len(v) <= 128
      and all(c.isalnum() or c in "-._~" for c in v), len(v))
want = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
check("challenge is BASE64URL(SHA256(verifier)) without padding", YA.challenge(v) == want)

print("== sign in", flush=True)
g = FakeGoogle()
seen = {}
tok = YA.sign_in(SETTINGS, open_browser=browser(seen=seen), timeout=20, opener=g, store_path=TOK)
check("opens Google's own sign-in page", seen["_url"].startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
check("asks only for read-only YouTube scopes", set(seen["scope"].split()) == set(YA.SCOPES)
      and all(s.endswith("readonly") for s in seen["scope"].split()))
check("PKCE S256, offline access", seen["code_challenge_method"] == "S256" and seen["access_type"] == "offline"
      and len(seen["code_challenge"]) == 43)
check("comes back to this PC only (127.0.0.1)", seen["redirect_uri"].startswith("http://127.0.0.1:"))
check("the state is long and random", len(seen["state"]) >= 24)
check("a wrong state was ignored, the right code traded", g.last_code.get("code") == "CODE-42")
check("the code is traded with the verifier that matches the challenge",
      YA.challenge(g.last_code.get("code_verifier", "")) == seen["code_challenge"])
check("same redirect address in the trade", g.last_code.get("redirect_uri") == seen["redirect_uri"])
check("signed in", YA.signed_in(TOK) and tok["access_token"] == "AT1")
raw = open(TOK, encoding="utf-8").read()
check("the token file never holds the token in plain text", "RT-secret-123" not in raw and "AT1" not in raw)
check("on Windows the token is locked to the user (DPAPI)", os.name != "nt" or '"dpapi:' in raw, raw[:30])

print("== use and refresh", flush=True)
check("a fresh token is used as it is", YA.access_token(SETTINGS, path=TOK, opener=g) == "AT1")
t = YA.load_token(TOK)
t["expires_at"] = time.time() - 5
YA.save_token(t, TOK)
check("a token that ran out is refreshed", YA.access_token(SETTINGS, path=TOK, opener=g) == "AT2")
check("the refreshed token is kept", YA.access_token(SETTINGS, path=TOK, opener=g) == "AT2")

print("== learn from the channel", flush=True)
store = BrainStore(os.path.join(WORK, "brain.json"))
st = dict(SETTINGS)
nv, nl = YA.learn(store, st, opener=g, token_path=TOK)
check("reads the newest videos (a 9 s one is skipped)", nv == 2, (nv, nl))
intro = store.lessons("intro_max")
lens = {"vidA": 120.0, "vidB": 605.0}
check("learns where viewers leave the start (6-9% in, where the cliff is)", len(intro) == 2
      and all(0.06 <= x["value"] / lens[x["video"]] <= 0.09 for x in intro), [x.get("value") for x in intro])
check("remembers when it last looked", st.get("brain_youtube_last", 0) > 0)
check("not again the same day", YA.learn(store, st, opener=g, token_path=TOK) == (0, 0))
nv2, _ = YA.learn(store, st, opener=g, token_path=TOK, force=True)
check("a video already learned is not read twice", nv2 == 0 and len(store.lessons("intro_max")) == 2)
check("YouTube lengths: PT1H2M3S", YA.iso_seconds("PT1H2M3S") == 3723 and YA.iso_seconds("P1DT1S") == 86401)

print("== Google cancelled the sign-in elsewhere", flush=True)
t = YA.load_token(TOK)
t["expires_at"] = 0
YA.save_token(t, TOK)
g.refresh_ok = False
try:
    YA.access_token(SETTINGS, path=TOK, opener=g)
    check("a refused refresh asks to sign in again", False)
except YA.SignInError as e:
    check("a refused refresh asks to sign in again", "sign in again" in str(e).lower(), e)
check("... and forgets the dead token", not YA.signed_in(TOK))

print("== sign out", flush=True)
g = FakeGoogle()
YA.sign_in(SETTINGS, open_browser=browser(wrong_state_first=False), timeout=20, opener=g, store_path=TOK)
YA.sign_out(path=TOK, opener=g)
check("sign out deletes the token", not os.path.exists(TOK) and not YA.signed_in(TOK))
check("... and cancels it at Google", any(c[0] == YA.REVOKE_URL and c[1].get("token") == "RT-secret-123"
                                          for c in g.calls))

print("== refused, cancelled, too slow", flush=True)
try:
    YA.sign_in(SETTINGS, open_browser=browser("access_denied", False), timeout=20, opener=FakeGoogle(),
               store_path=TOK)
    check("the user said no on Google's page", False)
except YA.SignInError as e:
    check("the user said no on Google's page", "didn't allow" in str(e), e)
flag = {"stop": False}
threading.Timer(0.5, lambda: flag.update(stop=True)).start()
try:
    YA.sign_in(SETTINGS, open_browser=lambda u: True, timeout=20, opener=FakeGoogle(), store_path=TOK,
               cancel=lambda: flag["stop"])
    check("Cancel stops the wait", False)
except YA.SignInError as e:
    check("Cancel stops the wait", "cancelled" in str(e).lower(), e)
try:
    YA.sign_in(SETTINGS, open_browser=lambda u: True, timeout=1, opener=FakeGoogle(), store_path=TOK)
    check("a sign-in left open ends by itself", False)
except YA.SignInError as e:
    check("a sign-in left open ends by itself", "too long" in str(e), e)
check("nothing saved after a failed sign-in", not os.path.exists(TOK))

shutil.rmtree(WORK, ignore_errors=True)
print("ALL OK" if ok else "SOME FAILED", flush=True)
sys.exit(0 if ok else 1)
