"""AI Brain features: topic-aware B-roll searches, repeat-my-edit, retakes, captions that follow pauses, retention
coach, Reel finder, music / copyright checks, sound finder, shared learning. No internet, no Qt.

    python tests/brain_features_test.py
"""
import copy
import io
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import PySide6  # noqa: F401
except ImportError:  # auto_broll's worker thread class needs Qt; the search logic tested here does not
    import types
    _qc = types.ModuleType("PySide6.QtCore")
    _qc.QThread = object
    _qc.Signal = lambda *a, **k: None
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtCore"] = _qc
from acs import auto_broll as AB  # noqa: E402
from acs.brain import analyzers as AN, finder as FD, habits as H, shared as SH, topic as T, youtube as YT  # noqa: E402
from acs.brain.store import BrainStore, HABIT_MIN  # noqa: E402
from acs.paths import tool  # noqa: E402

WORK = tempfile.mkdtemp(prefix="brain_feat_test_")
FAILS = []


def check(name, ok, info=""):
    print(("OK   " if ok else "FAIL ") + name + (("  " + str(info)) if info and not ok else ""))
    if not ok:
        FAILS.append(name)


def cap(text, s, step=0.4, gap=0.05):
    ws, t = [], s
    for w in text.split():
        ws.append({"t": w, "s": round(t, 3), "e": round(t + step - gap, 3)})
        t += step
    return {"s": ws[0]["s"], "e": ws[-1]["e"], "words": ws}


def store(name):
    return BrainStore(os.path.join(WORK, name + ".json"))


# ---------------------------------------------------------------- topic
river = [cap("Aaj hum dariya ke kinare chalenge", 0), cap("Dariya ka pani bohat saaf hai", 3),
         cap("Is bank par log machli pakarte hain", 6), cap("Dariya ke paas pahar bhi hain", 9),
         cap("dosto aaj hum baat karenge", 12)]
top = T.core_topic(river)
check("core topic found from the whole video", top["words"] and top["words"][0] == "river", top)
check("category found", top["category"] in ("travel", "nature"), top)
qs, kws = T.queries_for("Is bank par log machli pakarte hain", top)
check("vague sentence searched with the video's subject", any("river" in q for q in qs[:2]), qs)
qs2, _ = T.queries_for("dosto aaj hum baat karenge", top)
check("glue-only sentence shows the subject", qs2 and qs2[0] == "river", qs2)
qs3, _ = T.queries_for("dosto aaj hum baat karenge", top, fill_vague=False)
check("auto B-roll keeps skipping glue-only lines", qs3 == [])
q_old, _ = AB.build_search_queries("Is bank par log machli pakarte hain")
q_new, _ = AB.build_search_queries("Is bank par log machli pakarte hain", top)
check("auto B-roll uses the topic when given", q_old != q_new and any("river" in q for q in q_new), (q_old, q_new))
check("no topic, same searches as before", AB.build_search_queries("Lahore ki sardi")[0]
      == AB.build_search_queries("Lahore ki sardi", None)[0])
check("topic match score", T.topic_match(top, "river bank fishing") >= 1)
check("empty transcript", T.core_topic([])["words"] == [])

# ---------------------------------------------------------------- habits
st = store("habits")
clips = [{"id": "c%d" % i, "src": "v.mp4", "in": 0.0, "out": 5.0, "vol": 1.0} for i in range(6)]
caps = [cap("hello there friends", 1.0), cap("one more line here", 11.0)]
for i in range(HABIT_MIN):
    before = copy.deepcopy(clips[i])
    clips[i]["speed"] = 1.2
    seen = H.observe(st, before, clips[i])
check("edit observed", seen and seen[-1][0] == "speed" and seen[-1][2] == HABIT_MIN, seen)
check("unchanged clip observes nothing", H.observe(st, clips[4], copy.deepcopy(clips[4])) == [])
check("going back to default is not a habit", H.changes({"speed": 1.5}, {"speed": 1.0}) == [])
proj = {"clips": clips, "caps": caps}
sg = H.suggestions(proj, {"store": st})
check("habit offered for the other clips", len(sg) == 1 and sg[0].data["clip_ids"] == ["c3", "c4", "c5"], sg)
check("habit box says what and how many", "1.2x speed" in sg[0].detail and "3 clips" in sg[0].title, sg[0].__dict__)
spans = H.clip_spans(clips)
check("talking clips = clips under captions", set(sg[0].data["talking_ids"]) <= {"c3", "c4", "c5"})
new = H.apply(clips, sg[0].data["fields"], sg[0].data["clip_ids"])
check("apply sets only the chosen clips", [c.get("speed") for c in new] == [1.2] * 6 and clips[5].get("speed") is None)
check("nothing more to offer after apply", H.suggestions({"clips": new, "caps": caps}, {"store": st}) == [])
st2 = store("habits_new")
st2.remember_habit("vol", 0.8)
fresh = [{"id": "n%d" % i, "src": "v.mp4", "in": 0.0, "out": 3.0, "vol": 1.0} for i in range(3)]
check("remembered habit offered on a new project", len(H.suggestions({"clips": fresh}, {"store": st2})) == 1)
st3 = store("habits_learned")
for _i in range(3):
    H.observe(st3, {"zoom": None}, {"zoom": "in"})
for _i in range(4):
    H.observe(st3, {"adj": None}, {"adj": {"b": 15}})
sg3 = H.suggestions({"clips": [{"id": "n1", "in": 0, "out": 10}]}, {"store": st3, "settings": {}})
check("edit made 3 times is offered on a new video, colour too", len(sg3) == 1 and
      ("zoom", "in") in sg3[0].data["fields"] and ("adj", {"b": 15}) in sg3[0].data["fields"], [s.__dict__ for s in sg3])

# ---------------------------------------------------------------- retakes
rt = [cap("Assalam o alaikum dosto aaj main aapko bataunga", 0), cap("um wait", 4),
      cap("Assalam o alaikum dosto aaj main aapko bataunga ke kaise", 6), cap("MrCaptions bohat aasan hai", 11)]
found = AN.find_retakes(rt)
check("retake found, earlier take cut", len(found) == 1 and found[0][0] == 0 and found[0][2] == 6, found)
check("different lines are not retakes", AN.find_retakes([cap("one two three four", 0), cap("five six seven eight", 3)]) == [])

# ---------------------------------------------------------------- captions
st = store("caps")
st.learn_word("mrcaption", "MrCaptions")
fixed, n = AN.fix_with_dictionary([cap("ye mrcaption hai", 0)], st)
check("learned word fixed in captions", n == 1 and fixed[0]["words"][1]["t"] == "MrCaptions")
long_cap = {"s": 0.0, "e": 4.0, "words": [
    {"t": "Aaj", "s": 0.0, "e": 0.3}, {"t": "hum", "s": 0.35, "e": 0.6}, {"t": "baat", "s": 0.65, "e": 0.9},
    {"t": "karenge", "s": 1.6, "e": 2.0}, {"t": "MrCaptions", "s": 2.05, "e": 2.6}, {"t": "ki.", "s": 2.65, "e": 2.9},
    {"t": "Chalo", "s": 3.0, "e": 3.3}, {"t": "shuru", "s": 3.35, "e": 3.7}]}
sp = AN.breathing_split([long_cap])
check("captions split at the pause and the full stop", [len(c["words"]) for c in sp] == [3, 3, 2],
      [[w["t"] for w in c["words"]] for c in sp])
check("no words lost", sum(len(c["words"]) for c in sp) == 8)
em = AN.emphasis(sp)
check("one word highlighted per line", all(sum(1 for w in c["words"] if w.get("hl")) == 1 for c in em))
em2 = AN.emphasis([long_cap], energy={(1.6, 2.0): 9.0})
check("loudest word wins when energy is known", [w["t"] for w in em2[0]["words"] if w.get("hl")] == ["karenge"])
sug = AN.captions({"caps": [cap("ye mrcaption hai", 0)]}, {"store": st})
check("caption fix suggested", any(s.kind == "caption_fix" for s in sug))
urdu = [cap("یہ ویڈیو بہت اچھی ہے", 0)]
st.record("roman_urdu", "kept")
st.record("roman_urdu", "kept")
sug = AN.captions({"caps": urdu}, {"store": st})
check("Roman Urdu offered after the user chose it before", any(s.kind == "roman_urdu" for s in sug))

# ---------------------------------------------------------------- retention coach
st = store("ret")
one_long = {"clips": [{"id": "a", "src": "v.mp4", "in": 0.0, "out": 40.0}], "audio": [], "caps": []}
sug = AN.retention(one_long, {"store": st})
check("long intro with nothing changing is flagged", any(s.data.get("rule") == "intro_max" for s in sug), sug)
check("long same shot flagged", any(s.data.get("rule") == "long_still" for s in sug))
covered = {"clips": [{"id": "a", "src": "v.mp4", "in": 0.0, "out": 40.0}], "caps": [],
           "audio": [{"vt": 1, "start": float(t), "in": 0.0, "out": 4.0} for t in range(4, 40, 9)]}
sug = AN.retention(covered, {"store": st})
check("B-roll every few seconds: no warning", not sug, [s.title for s in sug])
curve = [(i / 100.0, 1.0 - (0.35 if i >= 6 else i * 0.05)) for i in range(0, 31)] + \
        [(i / 100.0, 0.65) for i in range(31, 60)] + [(0.60, 0.65), (0.61, 0.58)] + \
        [(i / 100.0, 0.58) for i in range(62, 101)]
ls = YT.lessons_from_curve(120.0, curve, "vid1")
intro = [x for x in ls if x["rule"] == "intro_max"]
drops = [x for x in ls if x["rule"] == "drop_at"]
check("intro lesson learned from the user's own video", intro and 4 <= intro[0]["value"] <= 9, ls)
check("later steep drop learned", drops and abs(drops[0]["t"] - 72.0) < 2, drops)
for x in ls:
    st.add_lesson(x)
check("learned intro limit used", AN.intro_limit(st) == intro[0]["value"])
sug = AN.retention({"clips": [{"id": "a", "src": "v.mp4", "in": 0, "out": 100.0}], "audio": [], "caps": []},
                   {"store": st})
check("lesson shown in words", any("last videos" in s.detail for s in sug) and any(s.data.get("rule") == "drop_at"
                                                                                       for s in sug))
check("youtube part off without a client id", not YT.enabled({"brain_youtube": True}))

# ---------------------------------------------------------------- hook
words = "is ka sab se bara secret kya hai? paisa free mein milta hai! zabardast trick dekho".split()
hcaps = []
t = 0.0
for i in range(30):
    line = "aaj hum normal baat karenge yahan" if i not in (10, 11, 12, 13) else " ".join(words[:6])
    hcaps.append(cap(line, t))
    t += 3.0
h = AN.best_hook(hcaps)
check("Reel part found, 30-60 s, near the strong lines", h and 30 <= h[1] - h[0] <= 60 and h[0] <= 30 <= h[1], h)
check("short video has no Reel", AN.best_hook(hcaps[:5]) is None)

# ---------------------------------------------------------------- audio + copyright
check("song file looks like music", AN.looks_like_music({"src": "C:/x/my_song.mp3", "in": 0, "out": 30}))
check("voice-over does not", not AN.looks_like_music({"src": "C:/x/voice.wav", "in": 0, "out": 8}))
sug = AN.audio({"audio": [{"id": "m", "src": "bgm.mp3", "in": 0, "out": 60, "start": 0}]}, {"store": store("a")})
check("music not ducked gets a suggestion", sug and sug[0].data["aclip_id"] == "m")
check("label tag = high risk", AN.copyright_risk("D:/music/x.mp3", {"publisher": "t-series"})[0] == "high")
check("artist+title = maybe", AN.copyright_risk("D:/music/x.mp3", {"artist": "a", "title": "b"})[0] == "maybe")
check("built-in sound is safe", AN.copyright_risk("C:/app/assets/sfx/whoosh.wav", {"publisher": "sony"})[0] == "")
check("downloaded-song name = maybe", AN.copyright_risk("D:/x/Song (Official Audio).mp3", {})[0] == "maybe")
mp3 = os.path.join(WORK, "tagged.mp3")
subprocess.run([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=330:d=1",
                "-metadata", "artist=Someone", "-metadata", "title=Hit Song", "-metadata", "publisher=Zee Music",
                mp3], check=True)
check("tags read from a real file", AN.read_tags(mp3).get("publisher") == "zee music", AN.read_tags(mp3))
sug = AN.copyright({"audio": [{"id": "m", "src": mp3, "in": 0, "out": 1, "start": 0}]}, {"deep": True})
check("copyright warning on a labelled song", sug and sug[0].level == "warn")

# ---------------------------------------------------------------- silences (real audio)
wav = os.path.join(WORK, "talk.wav")
subprocess.run([tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "lavfi",
                "-i", "sine=f=300:d=2,apad=pad_dur=1.5[a];sine=f=300:d=2[b];[a][b]concat=n=2:v=0:a=1",
                wav], check=True)
from acs import media  # noqa: E402
info = media.probe(wav)
sproj = {"clips": [{"id": "w", "src": wav, "in": 0.0, "out": float(info["duration"]), "vol": 1.0, "info": info}]}
sug = AN.silences(sproj, {"deep": True, "settings": {}})
check("silence found on the main track", sug and abs(sug[0].data["ranges"][0][0] - 2.0) < 0.4, sug and sug[0].data)
check("silence check waits for deep scan", AN.silences(sproj, {"deep": False, "settings": {}}) == [])

# ---------------------------------------------------------------- finder
check("Roman Urdu sound words to English", FD.english_query("darwaza khatakna") == "door knock",
      FD.english_query("darwaza khatakna"))
check("Urdu script sound words", "door" in FD.english_query("دروازہ دستک"))
sfxdir = os.path.join(WORK, "mysfx")
os.makedirs(sfxdir)
for f in ("Door Knock wooden.wav", "rain loop.mp3", "notes.txt"):
    open(os.path.join(sfxdir, f), "w").close()
res = FD.search_local("darwaza khatakna", [sfxdir])
check("own sound found from an Urdu search", res and res[0]["name"] == "Door Knock wooden" and res[0]["licence"] == "Yours",
      res)
res, looked, errs = FD.search("barish", "sound", [sfxdir], online=False)
check("offline search looks only on the PC", looked[0] == "My PC" and "Freesound" not in looked and
      any(r["name"] == "rain loop" for r in res), (res, looked))


class _Resp:
    def __init__(self, js, code=200):
        self.js, self.status_code = js, code

    def json(self):
        return self.js


OV = {"results": [
    {"id": "a1", "title": "Door knock 3x", "url": "https://cdn.example/knock.mp3", "license": "cc0",
     "creator": "sam", "duration": 2300, "filetype": "mp3", "foreign_landing_url": "https://freesound.org/s/1/"},
    {"id": "a2", "title": "Knock (no ads)", "url": "https://cdn.example/k2.mp3", "license": "by-nc", "duration": 2000},
    {"id": "a3", "title": "Long knocking", "url": "https://cdn.example/k3.mp3", "license": "by", "duration": 600000},
    {"id": "a4", "title": "Wood knock", "url": "https://cdn.example/k4.wav", "license": "by", "license_version": "4.0",
     "duration": 1500, "filetype": "wav"}]}
ov = FD.search_openverse_audio("door knock", get=lambda url, **k: _Resp(OV))
check("Openverse sounds: no NC licence, nothing over 60 s", [r["id"] for r in ov] == ["a1", "a4"], ov)
check("licence in plain words", ov[0]["licence"].startswith("Free to use") and "credit" in ov[1]["licence"], ov)
CM = {"query": {"pages": {"5": {"pageid": 5, "index": 1, "title": "File:Door knock.ogg", "imageinfo": [{
    "url": "https://upload.wikimedia.org/x/Door_knock.ogg", "descriptionurl": "https://commons.wikimedia.org/x",
    "extmetadata": {"LicenseShortName": {"value": "CC BY-SA 4.0"}, "Artist": {"value": "<a>Ann</a>"}}}]},
    "6": {"pageid": 6, "index": 2, "title": "File:Knock.jpg", "imageinfo": [{"url": "https://upload.wikimedia.org/k.jpg"}]}}}}
cm = FD.search_commons_audio("door knock", get=lambda url, **k: _Resp(CM))
try:
    FD.search_commons_audio("door knock", get=lambda url, **k: _Resp({"error": {"info": "Search is currently too busy"}}))
    busy = ""
except RuntimeError as e:
    busy = str(e)
check("Commons 'too busy' is reported, not shown as nothing found", "too busy" in busy, busy)
_seen = {}
FD.search_openverse_audio("x", get=lambda url, **k: _seen.update(k["params"]) or _Resp({"results": []}))
check("Openverse asked for at most 20 (more needs a key)", _seen.get("page_size", 99) <= 20, _seen)
check("Commons sounds: audio files only, maker kept", len(cm) == 1 and cm[0]["by"] == "Ann" and
      "CC BY-SA" in cm[0]["licence"], cm)
got_live = []
FD.search_openverse_audio, _ov = (lambda q, **k: got_live.append(q) or ov), FD.search_openverse_audio
FD.search_commons_audio, _cm = (lambda q, **k: cm), FD.search_commons_audio
try:
    res, looked, errs = FD.search("darwaze pe dastak", "sound", [], online=True)
finally:
    FD.search_openverse_audio, FD.search_commons_audio = _ov, _cm
check("online sound search needs no key and uses the English words", "Openverse" in looked and
      got_live == ["door knock"] and any(r["source"] == "openverse_audio" for r in res), (looked, got_live))


class _Body:
    def __init__(self, b):
        self.b = b

    def read(self):
        return self.b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


sdir = tempfile.mkdtemp()
p = FD.download_sound(ov[0], folder=sdir, opener=lambda req, timeout: _Body(b"ID3fake"))
check("downloaded sound saved with its credit", os.path.isfile(p) and p.endswith(".mp3") and
      "Door knock 3x" in open(os.path.join(sdir, "CREDITS.txt"), encoding="utf-8").read(), p)
check("other words to try", "door knock" in FD.other_words("darwaza khatakna"))
idea = FD.ideas([cap("koi darwaze pe hai", 8.0)])
check("sound idea from captions", idea and idea[0][1] == "door knock" and abs(idea[0][0] - 8.4) < 0.01, idea)

# ---------------------------------------------------------------- shared learning
agg = SH.aggregate([{"kind": "broll", "outcome": "kept", "count": 30}, {"kind": "broll", "outcome": "skipped",
                                                                        "count": 10},
                    {"kind": "bad", "outcome": "evil"}, {"kind": "silence", "outcome": "undone", "count": 25}], 5)
check("aggregate counts", agg["kinds"]["broll"]["n"] == 40 and agg["kinds"]["broll"]["keep_rate"] == 0.75 and
      "bad" not in agg["kinds"], agg)
check("aggregate valid", SH.valid(agg))
check("bad shared file rejected", not SH.valid({"version": 1, "kinds": {"x": {"keep_rate": 5}}}) and
      not SH.valid({"version": "1", "kinds": {}}))


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


spath = os.path.join(WORK, "shared.json")
got = SH.update(spath, force=True, opener=lambda req, timeout: FakeResp(json.dumps(agg).encode()))
check("shared file downloaded", got and got["version"] == 5 and os.path.isfile(spath))
older = dict(agg, version=3)
got = SH.update(spath, force=True, opener=lambda req, timeout: FakeResp(json.dumps(older).encode()))
check("older shared file ignored", got["version"] == 5)
got = SH.update(spath, force=True, opener=lambda req, timeout: (_ for _ in ()).throw(OSError("offline")))
check("offline keeps the last file", got and got["version"] == 5)
st = store("shared")
SH.install(st, got)
check("shared rate is the starting point", abs(st.confidence("broll") - 0.75) < 1e-9 and
      st.confidence("silence") < 0.2, (st.confidence("broll"), st.confidence("silence")))
for _ in range(20):
    st.record("broll", "skipped")
check("own choices win over time", st.confidence("broll") < 0.25, st.confidence("broll"))
check("nothing sent with sharing off", SH.report("broll", "kept", {}) is False)

# ---------------------------------------------------------------- brain chat
from acs.brain import chat as CH  # noqa: E402
a = CH.local_answer("darwaze ki awaz dhoondo")
check("chat: sound ask handled on the PC", a and a["intent"] == "find_sound" and a["english"] == "door knock", a)
a = CH.local_answer("B-roll laga do", {"caps": river})
check("chat: B-roll ask uses the video topic", a["intent"] == "broll" and "river" in a["say"], a)
check("chat: Urdu silence ask", CH.local_answer("خاموشی کاٹ دو")["intent"] == "silence")
check("chat: other questions go to the AI", CH.local_answer("is video ka title kya rakhun?") is None)
st = store("chat")
for _ in range(3):
    st.note_habit("speed", 1.2)
    st.record("silence", "kept")
note = CH.context_note(st, {"caps": river})
check("chat: AI gets topic and habits", "river" in note and "speed=1.2" in note and "silence" in note, note)

# ---------------------------------------------------------------- whole brain on a project
br = AN.default_brain(store("all"))
pj = {"clips": [{"id": "a", "src": "v.mp4", "in": 0.0, "out": 60.0}], "audio": [], "caps": rt + hcaps[:0]}
before = copy.deepcopy(pj)
out = br.analyze(pj, deep=False)
check("whole brain runs without errors", not br.errors, br.errors)
check("whole brain leaves the project as it was", pj == before)
check("whole brain finds the retake and the intro", {"retake", "retention"} <= {s.kind for s in out},
      [s.kind for s in out])

# ---------------------------------------------------------------------------- coloured timeline marks
from acs.brain import marks as MK  # noqa: E402
from acs.brain.suggest import Suggestion  # noqa: E402
sil = Suggestion("silence", "2 quiet parts", data={"ranges": [(3.0, 4.2), (10.0, 10.8)]}, span=(3.0, 4.2))
ret = Suggestion("retake", "said twice", span=(20.0, 23.5), data={"ranges": [(20.0, 23.5)]})
grp = Suggestion("retention", "long shots", span=(30, 45), data={"rule": "long_still", "items": [
    {"s": 30, "e": 45, "label": "a"}, {"s": 60, "e": 80, "label": "b"}]})
drop = Suggestion("retention", "left here", at=50.0, data={"rule": "drop_at"})
hk = Suggestion("hook", "best part", span=(5, 40))
hb = Suggestion("habit", "speed", data={"fields": {}})
ms = MK.marks_for([hb, grp, sil, ret, drop, hk], duration=70)
check("marks: one per quiet part, cuttable, amber, with its length", [(m["s"], m["cut"], m["color"], m["label"])
      for m in ms if m["kind"] == "silence"] == [(3.0, True, MK.AMBER, "Quiet 1.2 s"),
                                                (10.0, True, MK.AMBER, "Quiet 0.8 s")], ms)
check("marks: line said twice is amber and cuttable", [m for m in ms if m["kind"] == "retake"][0]["cut"])
check("marks: viewers-may-leave places are red, one per list place",
      [(m["item"], m["color"]) for m in ms if m["id"] == grp.id] == [(0, MK.RED), (1, MK.RED)])
check("marks: never past the end of the video", max(m["e"] for m in ms) <= 70)
check("marks: a moment gets a short mark", [m for m in ms if m["id"] == drop.id][0]["e"] == 50 + MK.POINT
      and [m for m in ms if m["id"] == drop.id][0]["label"] == "Viewers left here")
check("marks: best part for a Short is green, not cuttable", [(m["color"], m["cut"]) for m in ms
                                                              if m["kind"] == "hook"] == [(MK.GREEN, False)])
check("marks: no place, no mark", not [m for m in ms if m["kind"] == "habit"])
check("marks: in timeline order", [m["s"] for m in ms] == sorted(m["s"] for m in ms))
check("marks: one place of a list can go", len(MK.without(ms, grp.id, 0)) == len(ms) - 1
      and len(MK.without(ms, grp.id)) == len(ms) - 2)

print("\nALL OK" if not FAILS else "\n%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
sys.exit(1 if FAILS else 0)
