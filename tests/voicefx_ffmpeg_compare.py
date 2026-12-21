"""Why can the voice changer's voice shape differ between FFmpeg builds? For each FFmpeg given (default: the app's),
the natural voice modes are made the way render() makes them, and the voice shape (F1, F2 together) is measured
after the pitch step alone and after the formant step. Prints a table; not a pass/fail test.

    python tests/voicefx_ffmpeg_compare.py [ffmpeg.exe ...]
"""
import os
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import voicefx_test as T  # noqa: E402
from acs import voicefx as VF  # noqa: E402

SR = VF.SR


def run(ff, args):
    subprocess.run([ff, "-nostdin", "-y", "-v", "error"] + args, check=True)


def main():
    ffs = sys.argv[1:] or [T.FF]
    tmp = tempfile.mkdtemp(prefix="vfx_cmp_")
    src = os.path.join(tmp, "voice.wav")
    x = T.synth_voice()
    T.write_wav(src, x)
    f1, f2 = T.formants(x, SR)
    print("source F0 %.1f, F1 %.0f, F2 %.0f" % (T.pitch(x, SR), f1, f2))
    for ff in ffs:
        ver = subprocess.run([ff, "-hide_banner", "-version"], capture_output=True).stdout.decode("utf-8", "replace")
        print("=" * 70)
        print(ff, "|", ver.splitlines()[0] if ver else "?")
        hlp = subprocess.run([ff, "-hide_banner", "-h", "filter=rubberband"], capture_output=True).stdout.decode(
            "utf-8", "replace")
        print("rubberband:", VF.has_rubberband(ff), "| options:", " ".join(
            l.split()[0] for l in hlp.splitlines() if l.startswith("   ") and l.split() and l.split()[0][:1].isalpha())[:300])
        raw = ["-f", "f32le", "-ar", str(SR), "-ac", "2"]
        xf = os.path.join(tmp, "x.f32")
        run(ff, ["-i", src, "-af", "aformat=sample_fmts=flt:sample_rates=%d:channel_layouts=stereo" % SR] + raw + [xf])
        x2 = np.fromfile(xf, dtype=np.float32).reshape(-1, 2)
        for key in ("deeper", "older", "younger", "heavy_man", "soft_higher", "lighter"):
            if key not in VF.MODE_KEYS:
                continue
            p = VF.effective(VF.preset(key))
            pr, fr = 2.0 ** (p["pitch"] / 12.0), 1.0 + p["formant"] / 100.0
            for clar in ("smooth", "crisp"):
                pf = VF._pitch_filters(pr, True, clar)
                yf = os.path.join(tmp, "y.f32")
                run(ff, raw + ["-i", xf, "-af", ",".join(pf + ["apad", "atrim=end_sample=%d" % len(x2)])] + raw + [yf])
                y2 = np.fromfile(yf, dtype=np.float32).reshape(-1, 2)[:len(x2)]
                z = np.zeros_like(y2)
                VF.formant_fix(y2, x2.mean(1), z, fr, pr)
                def shape(a):
                    g1, g2 = T.formants(a.mean(1), SR)
                    return np.sqrt(g1 / f1 * g2 / f2), T.pitch(a.mean(1), SR)
                sy, py = shape(y2)
                sz, pz = shape(z)
                print("%-12s %-6s pitch x%.3f want shape x%.3f | after pitch step: shape x%.3f F0 %.1f | after "
                      "formant step: shape x%.3f F0 %.1f | peak %.2f/%.2f" % (
                          key, clar, pr, fr, sy, py, sz, pz, np.abs(y2).max(), np.abs(z).max()))


if __name__ == "__main__":
    main()
