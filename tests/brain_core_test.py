"""AI Brain core: learning memory, online/offline queue, suggestion ranking, export doctor. No internet, no Qt.

    python tests/brain_core_test.py
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from acs.brain import net, selffix  # noqa: E402
from acs.brain.store import BrainStore, HABIT_MIN  # noqa: E402
from acs.brain.suggest import Brain, Suggestion  # noqa: E402

WORK = tempfile.mkdtemp(prefix="brain_core_test_")
FAILS = []


def check(name, ok, info=""):
    print(("OK   " if ok else "FAIL ") + name + (("  " + str(info)) if info and not ok else ""))
    if not ok:
        FAILS.append(name)


# ---------------------------------------------------------------- store
path = os.path.join(WORK, "brain.json")
st = BrainStore(path)
check("new store starts neutral", abs(st.confidence("silence") - 0.5) < 1e-9)
st.record("silence", "kept")
st.record("silence", "kept")
check("kept raises confidence", st.confidence("silence") > 0.5)
check("one undo outweighs one skip", (lambda a, b: a.confidence("x") < b.confidence("y"))(
    *(lambda s: (s.record("x", "undone"), s.record("y", "skipped"), s)[2:] * 2)(BrainStore(os.path.join(WORK, "u.json")))))
st2 = BrainStore(path)
check("store survives restart", st2.decisions("silence") == 2)

for _ in range(10):
    st.record("broll", "skipped")
check("kind hidden after many skips", not st.wants("broll"))
st.record("broll", "kept")
check("kind comes back after one keep", st.wants("broll"))
for _ in range(5):
    st.record("hook", "skipped")
check("few skips never hide", st.wants("hook"))

for i in range(HABIT_MIN - 1):
    st.note_habit("speed", 1.2)
check("habit not ready too early", not st.habit_ready("speed", 1.2))
st.note_habit("speed", 1.2)
check("habit ready after repeats", st.habit_ready("speed", 1.2))
st.remember_habit("zoom", 1.1)
check("remembered habit ready at once", st.habit_ready("zoom", 1.1) and len(st.remembered_habits()) == 1)

st.learn_word("saeed bhai", "Saeed Bhai")
st.learn_word("Mrcaption", "MrCaptions")
check("learned word fixed with punctuation", st.word_fix("mrcaption,") == "MrCaptions,", st.word_fix("mrcaption,"))
check("unknown word left alone", st.word_fix("hello") is None)

st.add_lesson({"rule": "intro_max", "value": 8.0, "drop": 0.35})
check("lesson stored", st.lessons("intro_max")[0]["value"] == 8.0)
s = st.summary()
check("summary counts", s["words"] == 2 and s["lessons"] == 1 and s["habits"] >= 2, s)
anon = st.anonymous_counts()
check("anonymous counts carry no words or habits", "words" not in str(anon) and "MrCaptions" not in str(anon)
      and set(anon) >= {"silence", "broll"})

st.set_learning(False)
st.record("silence", "kept")
check("learning off records nothing", st.decisions("silence") == 2)
st.set_learning(True)
st.forget_all()
check("forget everything", BrainStore(path).summary() == {"choices": 0, "habits": 0, "words": 0, "lessons": 0})

# corrupt file must not crash
with open(path, "w") as fh:
    fh.write("{not json")
check("corrupt file starts fresh", BrainStore(path).summary()["choices"] == 0)

# ---------------------------------------------------------------- net
check("mode default auto", net.mode({}) == "auto" and net.mode({"brain_net_mode": "bad"}) == "auto")
check("pc only never online", not net.can_use_internet({"brain_net_mode": "pc_only"}, lambda: True))
check("status offline", net.status({}, lambda: False)[0] == "offline")
check("status pc only", net.status({"brain_net_mode": "pc_only"}, lambda: True)[0] == "pc_only")
check("is_online false with dead probe", net.is_online(force=True, timeout=0.3, probes=(("127.0.0.1", 9),)) is False)

qpath = os.path.join(WORK, "queue.json")
q = net.WaitQueue(qpath)
q.add("broll_search", {"q": "lahore"}, key="b1")
q.add("broll_search", {"q": "lahore winter"}, key="b1")
q.add("yt_retention", {"video": "abc"})
check("same key replaces job", len(q.pending()) == 2 and q.pending("broll_search")[0]["payload"]["q"] == "lahore winter")
done = []
r = q.run({"broll_search": lambda p: done.append(p) or True}, {}, online_fn=lambda: False)
check("offline runs nothing", r == (0, 0, 2) and not done)
r = q.run({"broll_search": lambda p: done.append(p) or True}, {}, online_fn=lambda: True)
check("online runs jobs with a handler", r == (1, 0, 1) and done, r)
check("queue survives restart", len(net.WaitQueue(qpath).pending()) == 1)
q2 = net.WaitQueue(qpath)
for _ in range(net.MAX_TRIES):
    q2.run({"yt_retention": lambda p: 1 / 0}, {}, online_fn=lambda: True)
check("failing job dropped after max tries", not q2.pending())

# ---------------------------------------------------------------- brain ranking
br = Brain(BrainStore(os.path.join(WORK, "rank.json")))
br.register("a", lambda p, c: [Suggestion("broll", "B-roll", at=5.0), Suggestion("silence", "Silence", at=2.0)])
br.register("bad", lambda p, c: 1 / 0)
br.register("c", lambda p, c: [Suggestion("copyright", "Song may be claimed", level="warn")])
proj = {"clips": [{"id": "c1", "in": 0.0, "out": 3.0}], "caps": []}
import copy  # noqa: E402
before = copy.deepcopy(proj)
br.register("z", lambda p, c: [])
out = br.analyze(proj)
check("broken analyzer skipped, others kept", len(out) == 3 and br.errors and br.errors[0][0] == "bad")
check("warning first", out[0].kind == "copyright")
check("silence above broll before learning", [s.kind for s in out].index("silence") < [s.kind for s in out].index("broll"))
for _ in range(6):
    br.decide(Suggestion("broll", "x"), "kept")
    br.decide(Suggestion("silence", "x"), "skipped")
out = br.analyze({"clips": []})
check("learning reorders", [s.kind for s in out].index("broll") < [s.kind for s in out].index("silence"))
check("analyzing leaves the project as it was", proj == before)

# ---------------------------------------------------------------- self-fix
d = selffix.diagnose("av_interleaved_write_frame(): No space left on device\nError writing E:\\out\\v.mp4")
check("disk full found", d.cause == "disk_full" and "E:" in d.reason, d)
d = selffix.diagnose("[h264_nvenc @ 0x] OpenEncodeSessionEx failed: unsupported device (2): (no details)\n"
                     "No NVENC capable devices found")
check("gpu encoder found", d.cause == "encoder" and d.fixes == ["cpu_encoder"], d)
d = selffix.diagnose("C:\\Users\\Ali\\Videos\\out.mp4: Permission denied")
check("locked file found", d.cause == "file_locked")
d = selffix.diagnose("", PermissionError(13, "Permission denied", "Z:/readonly/out.mp4"))
check("read-only or missing folder found", d.cause == "folder_locked" and "other_folder" in d.fixes, d)
r = selffix.retry_settings(d, {"out": "Z:/readonly/out.mp4", "enc": "libx264"}, 1)
check("retry saves in a folder that works", r and os.path.basename(r["out"]) == "out.mp4" and
      selffix.folder_writable(os.path.dirname(r["out"])), r)
ok_dir = tempfile.mkdtemp()
d = selffix.diagnose("Permission denied", PermissionError(13, "Permission denied", os.path.join(ok_dir, "v.mp4")))
check("file in a folder that works: the file is in use", d.cause == "file_locked", d)
d = selffix.diagnose("", MemoryError())
check("memory found", d.cause == "memory")
d = selffix.diagnose("moov atom not found")
check("bad input found, no blind retry", d.cause == "bad_input" and d.fixes == [])

exp = {"w": 1920, "h": 1080, "encoder": "h264_nvenc", "path": os.path.join(WORK, "v.mp4")}
d = selffix.diagnose("No NVENC capable devices found")
r1 = selffix.retry_settings(d, exp, 1)
check("retry switches to cpu", r1 and r1["encoder"] == "libx264" and r1["h"] == 1080, r1)
check("nothing left after cpu", selffix.retry_settings(d, r1, 2) is None)
d = selffix.diagnose("", MemoryError())
r1 = selffix.retry_settings(d, exp, 1)
check("memory lowers size first", r1["h"] == 720 and r1["w"] == 1280, r1)
check("retry limit", selffix.retry_settings(d, exp, selffix.MAX_AUTO_TRIES + 1) is None)
open(exp["path"], "w").close()
d = selffix.diagnose("Permission denied")
r1 = selffix.retry_settings(d, exp, 1)
check("locked file gets free name", r1["path"].endswith("v (2).mp4"), r1)

tmpd = os.path.join(WORK, "previews")
os.makedirs(tmpd)
old, new, kept = (os.path.join(tmpd, n) for n in ("old.mp4", "new.mp4", "kept.mp4"))
for p in (old, new, kept):
    with open(p, "wb") as fh:
        fh.write(b"x" * 1000)
past = time.time() - 10 * 3600
os.utime(old, (past, past))
os.utime(kept, (past, past))
n, freed = selffix.free_old_files([tmpd], keep=[kept])
check("only old unkept files deleted", n == 1 and freed == 1000 and os.path.exists(new) and os.path.exists(kept)
      and not os.path.exists(old))
check("roomiest folder", selffix.roomiest_folder([WORK]) == WORK)

rep = selffix.bug_report(selffix.diagnose("Error opening C:\\Users\\Ali\\Desktop\\shaadi.mp4: No such file"),
                         ["cpu_encoder"], "1.5.0", {"gpu": "GTX 1050", "path": "D:\\x\\y.mp4"})
check("bug report has no paths or names", "Ali" not in str(rep) and "shaadi" not in str(rep) and "D:\\x" not in str(rep), rep)
check("report needs permission by default", not selffix.may_send_report({}) and selffix.may_send_report({}, True))
check("never means never", not selffix.may_send_report({"brain_bug_reports": "never"}, True))

print("\nALL OK" if not FAILS else "\n%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
sys.exit(1 if FAILS else 0)
