"""Export continues after a power cut (acs/export_resume.py).

Part A, no window: the job's part files with real FFmpeg encodes. A power cut is played three ways: the part file cut
off part-way, the same with zeros after the cut (what a disk can hold after the PC turns off), and FFmpeg killed
mid-encode. Each time the export continues from the last good key frame, and the joined video has every frame, in
order, with no gap, and matches a video made in one go.
Part B, the real export (needs PySide6): a 70 s export in a second Python process is killed part-way; exporting
again in this process continues from where it stopped and makes a full, valid video.

    python tests/export_resume_test.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import signal
import time

os.environ.setdefault("MRC_NO_TELEMETRY", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from acs import export_resume as ER  # noqa: E402
from acs.paths import tool  # noqa: E402

FF, FP = tool("ffmpeg"), tool("ffprobe")
NOWIN = 0x08000000 if os.name == "nt" else 0
WORK = tempfile.mkdtemp(prefix="mrc_resume_")
TOTAL, FPS = 40.0, 30
ok = True
FAILS = []


def check(name, cond, info=""):
    global ok
    print(("OK   " if cond else "FAIL ") + name + (("  " + str(info)) if info != "" else ""), flush=True)
    ok = ok and bool(cond)
    if not cond:
        FAILS.append(name)


def encode_cmd(job, slow=0):
    """The same kind of command the export runs: a filter graph, x264 + AAC, -r, -g 2 s, then the job's output."""
    g = "[0:v]scale=320:240,format=yuv420p%s[v];[1:a]anull[aseq]" % (",realtime=speed=%d" % slow if slow else "")
    return [FF, "-nostdin", "-y", "-v", "error", "-progress", "pipe:1",
            "-f", "lavfi", "-i", "testsrc2=s=320x240:r=%d:d=%g" % (FPS, TOTAL),
            "-f", "lavfi", "-i", "sine=f=330:d=%g:sample_rate=48000" % TOTAL,
            "-filter_complex", g, "-map", "[v]", "-map", "[aseq]", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-g", str(FPS * 2), "-c:a", "aac", "-b:a", "128k"] + job.output_args()


def run_job(job, slow=0):
    r = subprocess.run(encode_cmd(job, slow), capture_output=True, creationflags=NOWIN)
    return r.returncode


def video_pts(path):
    r = subprocess.run([FP, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time", "-of",
                        "csv=p=0", path], capture_output=True, text=True, creationflags=NOWIN)
    return sorted(float(x) for x in r.stdout.split() if x.strip())


def durations(path):
    r = subprocess.run([FP, "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", path],
                       capture_output=True, text=True, creationflags=NOWIN)
    return {s["codec_type"]: float(s.get("duration") or 0) for s in json.loads(r.stdout or "{}").get("streams", [])}


REF = os.path.join(WORK, "ref.mp4")
subprocess.run([FF, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=%d:d=%g" % (FPS, TOTAL),
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", REF], check=True,
               creationflags=NOWIN)


def min_psnr(path):
    """Lowest PSNR of any frame against the video made in one go: a missing or doubled frame drops it to ~10."""
    r = subprocess.run([FF, "-nostdin", "-v", "info", "-i", path, "-i", REF, "-lavfi",
                        "[0:v][1:v]psnr=stats_file=-", "-f", "null", "-"], capture_output=True, text=True,
                       creationflags=NOWIN)
    vals = []
    for line in r.stdout.splitlines():
        for part in line.split():
            if part.startswith("psnr_avg:"):
                v = part.split(":", 1)[1]
                vals.append(99.0 if v == "inf" else float(v))
    return (min(vals) if vals else 0.0), len(vals)


def check_joined(name, out):
    pts = video_pts(out)
    gaps = [round(b - a, 3) for a, b in zip(pts, pts[1:]) if abs((b - a) - 1.0 / FPS) > 0.004]
    d = durations(out)
    mp, n = min_psnr(out)
    check(name + ": every frame there", len(pts) == int(TOTAL * FPS), len(pts))
    check(name + ": no gap or jump between frames", not gaps, gaps[:5])
    check(name + ": picture and sound as long as the video", abs(d.get("video", 0) - TOTAL) < 0.05
          and abs(d.get("audio", 0) - TOTAL) < 0.1, d)
    check(name + ": each frame is the right one (min PSNR vs one-go video)", mp > 30 and n == int(TOTAL * FPS),
          (round(mp, 1), n))


def kill_tree(pr):
    """Stop a process and everything it started (FFmpeg too), like the PC turning off."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pr.pid)], capture_output=True)
    else:
        try:
            os.killpg(pr.pid, signal.SIGKILL)
        except OSError:
            pr.kill()
    pr.wait()


def dead_pid(job):
    """What the journal looks like after a power cut: the MrCaptions that wrote it is gone."""
    job.data["pid"] = 2 ** 22 + 12345
    ER._write_json(job.journal, job.data)


# ---------------------------------------------------------------------------- A1. rules
print("== A1. when an export can continue", flush=True)
check("short exports are made in one go", not ER.wanted(30, True))
check("long exports can continue", ER.wanted(75, True))
check("the setting turns it off", not ER.wanted(600, False))
media = os.path.join(WORK, "clip.mp4")
shutil.copyfile(REF, media)
k1 = ER.fingerprint(clips=[{"src": media, "in": 0}], W=1280, quality="high")
check("same project + settings = same job", k1 == ER.fingerprint(clips=[{"src": media, "in": 0}], W=1280,
                                                                    quality="high"))
check("new clip ids (project opened again) = same job",
      ER.fingerprint(clips=[{"src": REF, "id": "a1", "root": "a1"}], W=1280)
      == ER.fingerprint(clips=[{"src": REF, "id": "z9", "root": "z9"}], W=1280))
check("other settings = another job", k1 != ER.fingerprint(clips=[{"src": media, "in": 0}], W=1920,
                                                          quality="high"))
with open(media, "ab") as fh:
    fh.write(b"\0" * 64)
check("a changed media file = another job (no mixing old and new video)",
      k1 != ER.fingerprint(clips=[{"src": media, "in": 0}], W=1280, quality="high"))

# ---------------------------------------------------------------------------- A2. power cuts
root = os.path.join(WORK, "resume")


def cut_case(name, cut_frac, zeros=False):
    print("== A2. %s" % name, flush=True)
    key = ER.fingerprint(case=name)
    out = os.path.join(WORK, name.replace(" ", "_") + ".mp4")
    job = ER.ResumeJob(key, TOTAL, out=out, root=root)
    check(name + ": first run starts at 0", job.begin("cpu h264") == 0.0)
    check(name + ": encode ok", run_job(job) == 0)
    p = job.part_path()
    size = os.path.getsize(p)
    with open(p, "r+b") as fh:          # the power cut: the rest of the file never reached the disk
        fh.truncate(int(size * cut_frac))
        if zeros:
            fh.seek(0, 2)
            fh.write(b"\0" * (size - int(size * cut_frac)))
    dead_pid(job)
    js = ER.jobs(root)
    line = ER.notice(root)
    check(name + ": the editor finds the stopped export", any(j["key"] == key for j in js), line)
    job2 = ER.ResumeJob(key, TOTAL, out=out, root=root)
    off = job2.begin("cpu h264")
    check(name + ": continues from a key frame before the cut", 0 < off < TOTAL * cut_frac + 2.1
          and abs(off * FPS - round(off * FPS)) < 1e-3 and abs(off / 2.0 - round(off / 2.0)) < 1e-3, off)
    t0 = time.time()
    check(name + ": second run ok", run_job(job2) == 0)
    job2.encoded()
    job2.join(out)
    check_joined(name, out)
    job2.discard()
    check(name + ": its temp folder is gone", not os.path.isdir(job2.folder))
    return time.time() - t0


cut_case("cut at 55 percent", 0.55)
cut_case("cut with zeros after", 0.4, zeros=True)

print("== A2. FFmpeg killed mid-encode", flush=True)
key = ER.fingerprint(case="kill")
out = os.path.join(WORK, "killed.mp4")
job = ER.ResumeJob(key, TOTAL, out=out, root=root)
job.begin("cpu h264")
pr = subprocess.Popen(encode_cmd(job, slow=8), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                      creationflags=NOWIN)
t_end = time.time() + 30
while time.time() < t_end and (ER.safe_end(job.part_path()) or 0) < 9:
    time.sleep(0.3)
pr.kill()
pr.wait()
dead_pid(job)
done = ER.ResumeJob(key, TOTAL, out=out, root=root).progress_done()
check("killed: some of the video was kept", 8 <= done < TOTAL, done)
job2 = ER.ResumeJob(key, TOTAL, out=out, root=root)
off = job2.begin("cpu h264")
check("killed: continues where the kept part ends", abs(off - done) < 0.01, (off, done))
check("killed: second run ok", run_job(job2) == 0)
job2.encoded()
job2.join(out)
check_joined("killed", out)

print("== A2. stopped twice", flush=True)
key = ER.fingerprint(case="twice")
out = os.path.join(WORK, "twice.mp4")
job = ER.ResumeJob(key, TOTAL, out=out, root=root)
job.begin("cpu h264")
run_job(job)
with open(job.part_path(), "r+b") as fh:
    fh.truncate(int(os.path.getsize(job.part_path()) * 0.3))
dead_pid(job)
job = ER.ResumeJob(key, TOTAL, out=out, root=root)
off1 = job.begin("cpu h264")
run_job(job)
with open(job.part_path(), "r+b") as fh:
    fh.truncate(int(os.path.getsize(job.part_path()) * 0.5))
dead_pid(job)
job = ER.ResumeJob(key, TOTAL, out=out, root=root)
off2 = job.begin("cpu h264")
check("twice: third run starts after the second", off1 < off2 < TOTAL, (off1, off2))
check("twice: third run ok", run_job(job) == 0)
job.encoded()
job.join(out)
check_joined("twice", out)
check("twice: three parts joined", len(job.good_parts()) == 3, job.good_parts())

print("== A3. other cases", flush=True)
key = ER.fingerprint(case="enc")
job = ER.ResumeJob(key, TOTAL, out=os.path.join(WORK, "enc.mp4"), root=root)
job.begin("nvenc h264")
run_job(job)
with open(job.part_path(), "r+b") as fh:
    fh.truncate(int(os.path.getsize(job.part_path()) * 0.5))
dead_pid(job)
job = ER.ResumeJob(key, TOTAL, out=os.path.join(WORK, "enc.mp4"), root=root)
check("another encoder starts again from 0 (parts would not join)", job.begin("cpu h264") == 0.0)
check("... and the old part is deleted", len([f for f in os.listdir(job.folder) if f.startswith("part_")]) == 0,
      os.listdir(job.folder))

key = ER.fingerprint(case="complete")
out = os.path.join(WORK, "complete.mp4")
job = ER.ResumeJob(key, TOTAL, out=out, root=root)
job.begin("cpu h264")
run_job(job)
job.encoded()
dead_pid(job)    # the PC turned off after the encode, before the join
job = ER.ResumeJob(key, TOTAL, out=out, root=root)
job.begin("cpu h264")
check("encode done but not joined: nothing is encoded again", job.complete)
job.join(out)
check_joined("join only", out)

out_same = os.path.join(WORK, "same.mp4")
ja = ER.ResumeJob("aaaa", TOTAL, out=out_same, root=root)
ja.begin("cpu h264")
ja.failed()
n = ER.drop_others(out_same, "bbbb", root=root)
check("a new export to the same file drops the old unfinished one", n == 1 and not os.path.isdir(ja.folder))
jold = ER.ResumeJob("old", TOTAL, out=os.path.join(WORK, "old.mp4"), root=root)
jold.begin("cpu h264")
check("unfinished jobs older than a week are deleted", ER.cleanup(root, now=time.time() + 8 * 86400) >= 1
      and not os.path.isdir(jold.folder))
check("nothing to say when nothing stopped", ER.notice(os.path.join(WORK, "empty")) == "")
ER.cleanup(root, now=time.time() + 30 * 86400)

# ---------------------------------------------------------------------------- B. the real export
import importlib.util  # noqa: E402
if importlib.util.find_spec("PySide6") is None:
    print("SKIP Part B: PySide6 is not installed here (runs on the Windows build)", flush=True)
else:
    print("== B. the real export, killed and exported again", flush=True)
    from acs.paths import TEMP
    LONG = os.path.join(WORK, "long.mp4")
    subprocess.run([FF, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=70",
                    "-f", "lavfi", "-i", "sine=f=440:d=70:sample_rate=48000", "-shortest", "-c:v", "libx264",
                    "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", LONG], check=True,
                   creationflags=NOWIN)
    OUT = os.path.join(WORK, "exported.mp4")
    child = os.path.join(WORK, "child.py")
    with open(child, "w", encoding="utf-8") as fh:
        fh.write(
            "import os, sys\n"
            "sys.path.insert(0, %r)\n"
            "from acs import exporter, media as M, sequence as Q\n"
            "clips = [Q.make_clip(%r, M.probe(%r))]\n"
            "exporter.export_edit(clips, [], [], {}, %r, 1920, 1080, 30, _hw=False)\n" % (ROOT, LONG, LONG, OUT))
    pr = subprocess.Popen([sys.executable, child], creationflags=NOWIN | (0x00000200 if os.name == "nt" else 0),
                          start_new_session=os.name != "nt")
    rdir = os.path.join(TEMP, "resume")
    got, t_end = 0.0, time.time() + 300
    while time.time() < t_end and pr.poll() is None:
        time.sleep(0.5)
        for k in os.listdir(rdir) if os.path.isdir(rdir) else []:
            j = ER.ResumeJob(k, 70.0, root=rdir)
            if j.data.get("out") == OUT:
                g = j.good_parts()
                got = g[-1][2] if g else 0.0
        if got >= 10:
            break
    killed = pr.poll() is None
    if killed:
        kill_tree(pr)   # the power cut: the whole app is gone, FFmpeg with it
    time.sleep(1.5)
    check("B: the export was stopped part-way", killed and got >= 10, got)
    from acs import exporter, media as M, sequence as Q
    msgs = []
    clips = [Q.make_clip(LONG, M.probe(LONG))]
    exporter.export_edit(clips, [], [], {}, OUT, 1920, 1080, 30, _hw=False,
                         on_progress=lambda f, m="": msgs.append(str(m)))
    cont = [m for m in msgs if m.startswith("Continuing from")]
    check("B: exporting again continues", bool(cont), cont[:1])
    info = M.probe(OUT)
    check("B: the video is whole", abs((info.get("duration") or 0) - 70.0) < 0.2 and info.get("has_video")
          and info.get("has_audio"), info.get("duration"))
    pts = video_pts(OUT)
    gaps = [round(b - a, 3) for a, b in zip(pts, pts[1:]) if abs((b - a) - 1 / 30.0) > 0.004]
    check("B: every frame, no gap", len(pts) == 2100 and not gaps, (len(pts), gaps[:5]))
    left = [k for k in (os.listdir(rdir) if os.path.isdir(rdir) else [])
            if ER.ResumeJob(k, 0, root=rdir).data.get("out") == OUT]
    check("B: the temp parts are deleted after the export", not left, left)
    msgs2 = []
    exporter.export_edit(clips, [], [], {}, os.path.join(WORK, "short_off.mp4"), 640, 360, 30, _hw=False,
                         on_progress=lambda f, m="": msgs2.append(str(m)), resume=False)
    check("B: with the setting off it exports in one go", not any(m.startswith("Continuing") for m in msgs2))

shutil.rmtree(WORK, ignore_errors=True)
print("ALL OK" if ok else "SOME FAILED: " + "; ".join(FAILS), flush=True)
sys.exit(0 if ok else 1)
