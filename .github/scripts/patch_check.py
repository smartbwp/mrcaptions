"""Is a small update patch (new MrCaptions.exe + base_library.zip) safe for PCs that run the last release?

The exe carries the Python code of every library (numpy, requests ...), while the compiled parts (.pyd, .dll) stay
in the user's _internal folder from the version they installed. If this build has a newer version of a library,
its new Python code would meet the old compiled files and the app could fail to start.

This compares the code inside the last released exe with the new one, module by module (code only: paths and
build folders are ignored). For each library whose code changed or is new, it lists that library's folders in
dist\\MrCaptions\\_internal so make_patch.ps1 ships them too. Library folders that the patch would need but
that are too large are reported, and the script fails so that no unsafe patch is made.

usage: python patch_check.py OLD.exe NEW.exe DIST_DIR OUT_LIST [--max-mb 120]
"""
import importlib.metadata as md
import importlib.util
import marshal
import os
import struct
import sys
import types
import zlib


def read_pyz(path):
    data = open(path, "rb").read()
    pos = data.rfind(b"MEI\014\013\012\013\016")
    if pos < 0:
        raise SystemExit("%s: not a PyInstaller exe" % path)
    _, pkg_len, toc_off, toc_len, _pyver = struct.unpack("!8sIIII", data[pos:pos + 24])
    start = pos + 88 - pkg_len
    toc = data[start + toc_off:start + toc_off + toc_len]
    i, zp = 0, None
    while i < len(toc):
        elen, epos, clen, _ulen, _cflag, typ = struct.unpack("!IIIIBc", toc[i:i + 18])
        if typ == b"z":
            zp = (epos, clen)
        i += elen
    pyz = data[start + zp[0]:start + zp[0] + zp[1]]
    ptoc = marshal.loads(pyz[struct.unpack("!i", pyz[8:12])[0]:])
    ptoc = dict(ptoc) if isinstance(ptoc, list) else ptoc
    same_py = pyz[4:8] == importlib.util.MAGIC_NUMBER  # code from another Python version is compared as bytes
    out = {}
    for name, (typ, off, ln) in ptoc.items():
        if not ln:  # namespace package: no code
            out[name] = None
            continue
        raw = zlib.decompress(pyz[off:off + ln])
        out[name] = marshal.loads(raw) if same_py else ("raw", raw)
    return out


def sig(x):
    """The code without its file name and line numbers (those differ between build PCs)."""
    if isinstance(x, types.CodeType):
        return ("code", x.co_name, x.co_code, tuple(sig(c) for c in x.co_consts), x.co_names, x.co_varnames,
                x.co_freevars, x.co_cellvars, x.co_flags, x.co_argcount, x.co_kwonlyargcount)
    if isinstance(x, (tuple, list, frozenset)):
        return (type(x).__name__,) + tuple(sig(c) for c in (sorted(x, key=repr) if isinstance(x, frozenset) else x))
    return x


def main():
    a = sys.argv[1:]
    max_mb = 120.0
    if "--max-mb" in a:
        i = a.index("--max-mb")
        max_mb = float(a[i + 1])
        del a[i:i + 2]
    old_exe, new_exe, dist, out_list = a
    old, new = read_pyz(old_exe), read_pyz(new_exe)
    std = set(sys.stdlib_module_names)
    own = ("acs", "_pyi_rth_utils", "pyimod", "PyInstaller", "_distutils_hack")
    changed, std_changed = {}, set()
    for name, code in new.items():
        top = name.split(".")[0]
        if top.startswith(own):
            continue
        if name not in old:
            why = "new"
        elif sig(old[name]) != sig(code):
            why = "changed"
        else:
            continue
        if top in std:
            std_changed.add(name)
        else:
            changed.setdefault(top, []).append((why, name))
    removed = sorted({n.split(".")[0] for n in old} - {n.split(".")[0] for n in new} - std)
    print("modules: old %d, new %d" % (len(old), len(new)))
    if std_changed:
        print("Python's own modules that differ (Python version): %d, e.g. %s" % (len(std_changed), sorted(std_changed)[:5]))
    if removed:
        print("libraries no longer in the exe: %s" % ", ".join(removed))

    internal = os.path.join(dist, "_internal")
    by_top = md.packages_distributions()
    paths, total = [], 0
    for top in sorted(changed):
        n_new = sum(1 for w, _ in changed[top] if w == "new")
        dists = by_top.get(top, [])
        vers = ", ".join("%s %s" % (d, md.version(d)) for d in dists) or "?"
        entries = []
        for cand in os.listdir(internal):
            low = cand.lower()
            norm = [d.lower().replace("-", "_") for d in dists]
            if cand == top or low == top.lower() + ".libs" or any(
                    low.startswith(d + "-") and low.endswith(".dist-info") for d in norm):
                entries.append(cand)
        size = 0
        for e in entries:
            p = os.path.join(internal, e)
            if os.path.isdir(p):
                for r, _ds, fs in os.walk(p):
                    size += sum(os.path.getsize(os.path.join(r, f)) for f in fs)
            else:
                size += os.path.getsize(p)
        total += size
        print("%-22s %4d modules differ (%d new)  [%s]  ships: %s (%.1f MB)" % (
            top, len(changed[top]), n_new, vers, ", ".join(entries) or "-", size / 1e6))
        paths += ["_internal\\" + e for e in entries]
    with open(out_list, "w", encoding="utf-8") as fh:
        fh.write("\n".join(paths) + ("\n" if paths else ""))
    print("extra folders for the patch: %d, %.1f MB" % (len(paths), total / 1e6))
    if total > max_mb * 1e6:
        print("PATCH NOT SAFE TO MAKE SMALL: the changed libraries need %.0f MB (limit %.0f). "
              "Pin them in build-constraints.txt or ship only the installer." % (total / 1e6, max_mb))
        sys.exit(2)


if __name__ == "__main__":
    main()
