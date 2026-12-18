#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only queries over Mount & Blade II: Bannerlord module files (standard library only).

Replaces the throwaway inline Python that keeps being rewritten to poke at game modules.
Never writes, renames or deletes anything.

Game root: --game-dir, else env BANNERLORD_DIR, else the default Steam path. Modules live in <root>\\Modules\\<Name>.
A <target> is a module name (case-insensitive), '*' (every module), 'bin' (the game's bin\\Win64_Shipping_Client),
or a path to a file/folder.

Subcommands
  strings  <target> <term> [<term> ...]   does each term occur in the module DLL(s)? ASCII/UTF-8 and UTF-16LE
  xml      <target>                       find elements in ModuleData XML (ElementTree, with line numbers)
  files    <target> [--glob PAT]          locate files inside a module
  modules  [text]                         list modules with version, DLLs and dependencies (SubModule.xml)
  compare  <A> <B>                        files only in A / only in B / different (size, then bytes)

Examples
  python bl_query.py strings MyModule MyClassName some_method_name
  python bl_query.py strings bin --dll TaleWorlds.MountAndBlade.dll SpawnTroop spawnWithHorse
  python bl_query.py xml MyModule --tag Item --attr type=HandArmor --limit 1 --full
  python bl_query.py xml MyModule --file lords.xml --tag NPCCharacter --id my_lord_id --full
  python bl_query.py xml '*' --tag Settlement --grep "Town1|Town2" --fields id,name,culture
  python bl_query.py files MyModule --glob "*.dll"
  python bl_query.py compare MyModule "<path to a backup copy>" --file "ModuleData/*.xml"
  python bl_query.py xml MyModule --tag Item --json     # one JSON object instead of text

Exit codes: 0 at least one match, 1 no match, 2 usage or environment error.
"""
import argparse
import difflib
import fnmatch
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from xml.parsers import expat

DEFAULT_GAME_DIR = r"C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord"
BIN_REL = os.path.join("bin", "Win64_Shipping_Client")
THIRD_PARTY_DLL = ("0harmony", "mono.", "system.", "microsoft.", "newtonsoft", "taleworlds.", "netstandard",
                   "mscorlib", "bannerlord.harmony", "bannerlord.butr", "bannerlord.uiextender", "bannerlord.mcm")


class Fatal(Exception):
    """Usage or environment error (exit code 2)."""


def log(msg):
    sys.stderr.write(msg + "\n")


# ------------------------------------------------------------------ game folder and targets

def game_dir(args):
    cand = args.game_dir or os.environ.get("BANNERLORD_DIR") or DEFAULT_GAME_DIR
    if not os.path.isdir(os.path.join(cand, "Modules")):
        raise Fatal("Bannerlord folder not found (no 'Modules' folder in %r). Pass --game-dir <path> or set the "
                    "environment variable BANNERLORD_DIR." % cand)
    return cand


def list_modules(game):
    mdir = os.path.join(game, "Modules")
    return {n.lower(): (n, os.path.join(mdir, n)) for n in sorted(os.listdir(mdir))
            if os.path.isdir(os.path.join(mdir, n))}


class Target:
    def __init__(self, root, prefix="", name=""):
        self.root, self.prefix, self.name = root, prefix, name or os.path.basename(root.rstrip("\\/"))

    @property
    def is_file(self):
        return os.path.isfile(self.root)

    def rel(self, path):
        if self.is_file:
            return os.path.basename(path)
        return self.prefix + os.path.relpath(path, self.root).replace("\\", "/")


def resolve_targets(arg, args):
    """Module name | '*' | 'bin' | path -> list of Target."""
    looks_like_path = any(c in arg for c in "\\/:") or arg in (".", "..")
    if arg == "*":
        return [Target(p, n + "/", n) for n, p in list_modules(game_dir(args)).values()]
    if looks_like_path:
        if not os.path.exists(arg):
            raise Fatal("path not found: %s" % arg)
        return [Target(os.path.abspath(arg))]
    game = game_dir(args)
    mods = list_modules(game)
    if arg.lower() in mods:
        n, p = mods[arg.lower()]
        return [Target(p, name=n)]
    if arg.lower() == "bin":
        return [Target(os.path.join(game, BIN_REL), name="bin")]
    if os.path.exists(arg):
        return [Target(os.path.abspath(arg))]
    close = difflib.get_close_matches(arg.lower(), list(mods), n=5, cutoff=0.5)
    hint = "close matches: " + ", ".join(mods[c][0] for c in close) if close else \
        "available: " + ", ".join(v[0] for v in mods.values())
    raise Fatal("unknown module %r (%s)" % (arg, hint))


def one_target(arg, args):
    ts = resolve_targets(arg, args)
    if len(ts) != 1:
        raise Fatal("'*' is not valid here; give one module")
    return ts[0]


def rel_match(rel, pat):
    """Case-insensitive glob; a pattern without '/' matches the file name, otherwise the relative path."""
    rel, pat = rel.replace("\\", "/").lower(), pat.replace("\\", "/").lower()
    if "/" not in pat:
        return fnmatch.fnmatch(rel.rsplit("/", 1)[-1], pat)
    return fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel, pat.replace("**/", ""))


def walk_files(target, pattern=None, subdir=None):
    """Yield (abs, rel) of files in the target, optionally restricted to a subfolder and a glob."""
    if target.is_file:
        yield target.root, os.path.basename(target.root)
        return
    start = target.root
    if subdir and os.path.isdir(os.path.join(start, subdir)):
        start = os.path.join(start, subdir)
    elif subdir:
        return
    for d, dirs, files in os.walk(start):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(d, f)
            rel = target.rel(p)
            local = rel[len(target.prefix):]
            if pattern is None or rel_match(local, pattern):
                yield p, rel


# ------------------------------------------------------------------ output

def emit(args, payload, lines, total, shown):
    if args.json:
        payload["total"], payload["shown"] = total, shown
        print(json.dumps(payload, ensure_ascii=False))
        return
    for ln in lines:
        print(ln)
    if total > shown:
        print("... %d more (raise --limit)" % (total - shown))


# ------------------------------------------------------------------ strings

def pick_dlls(target, args):
    if target.is_file:
        return [target.root]
    root = target.root
    bdir = os.path.join(root, BIN_REL)
    if not os.path.isdir(bdir):
        bdir = root
    dlls = sorted(os.path.join(bdir, f) for f in os.listdir(bdir) if f.lower().endswith(".dll"))
    if not dlls:
        raise Fatal("no DLL found under %s" % bdir)
    if args.dll:
        dlls = [d for d in dlls if fnmatch.fnmatch(os.path.basename(d).lower(), args.dll.lower())]
    elif not args.all_dlls:
        if target.name == "bin":
            raise Fatal("the game's bin folder has ~100 DLLs; give --dll <name or glob> or --all-dlls")
        dlls = [d for d in dlls if not os.path.basename(d).lower().startswith(THIRD_PARTY_DLL)]
    if not dlls:
        raise Fatal("no DLL left after filtering in %s (try --all-dlls or --dll)" % bdir)
    return dlls


def count_term(data, term, ignore_case):
    out = {}
    for key, pat in (("utf8", term.encode("utf-8")), ("utf16", term.encode("utf-16-le"))):
        if ignore_case:
            out[key] = sum(1 for _ in re.finditer(re.escape(pat), data, re.I))
        else:
            out[key] = data.count(pat)
    return out


def cmd_strings(args):
    target = one_target(args.target, args)
    dlls = pick_dlls(target, args)
    results = {t: [] for t in args.terms}
    for d in dlls:
        log("scanning %s (%.1f MB)" % (os.path.basename(d), os.path.getsize(d) / 1048576))
        with open(d, "rb") as fh:
            data = fh.read()
        for t in args.terms:
            c = count_term(data, t, args.ignore_case)
            if c["utf8"] or c["utf16"]:
                results[t].append({"dll": os.path.basename(d), **c})
    lines, terms = [], []
    for t in args.terms:
        hits = results[t]
        terms.append({"term": t, "found": bool(hits), "hits": hits})
        if hits:
            desc = "; ".join("%s utf8=%d utf16=%d" % (h["dll"], h["utf8"], h["utf16"]) for h in hits)
            lines.append("FOUND   %s  [%s]" % (t, desc))
        else:
            lines.append("MISSING %s  (searched %d dll%s)" % (t, len(dlls), "" if len(dlls) == 1 else "s"))
    emit(args, {"command": "strings", "dlls": [os.path.basename(d) for d in dlls], "terms": terms},
         lines, len(terms), len(terms))
    return 0 if any(x["found"] for x in terms) else 1


# ------------------------------------------------------------------ xml

class LElem(ET.Element):
    """Element that remembers the source line of its start tag."""


def parse_with_lines(raw):
    try:
        data = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        data = raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw
    p = expat.ParserCreate()
    p.buffer_text = True
    stack, box = [], []

    def start(tag, attrs):
        e = LElem(tag, dict(attrs))
        e.line = p.CurrentLineNumber
        if stack:
            stack[-1].append(e)
        else:
            box.append(e)
        stack.append(e)

    def end(tag):
        stack.pop()

    def chars(s):
        if not stack:
            return
        parent = stack[-1]
        if len(parent):
            parent[-1].tail = (parent[-1].tail or "") + s
        else:
            parent.text = (parent.text or "") + s

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    p.Parse(data, True)
    if not box:
        raise ValueError("no root element")
    return box[0]


START_TAG_RE = re.compile(r"<([A-Za-z_][\w.:-]*)((?:\s+[^<>]*?)?)\s*/?>", re.S)
ATTR_RE = re.compile(r"([\w.:-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


def regex_scan(text):
    """Fallback for unparseable files: yields (tag, attrs, line, start_tag_text) of every start tag."""
    for m in START_TAG_RE.finditer(text):
        attrs = {a.group(1): a.group(2) if a.group(2) is not None else a.group(3) for a in ATTR_RE.finditer(m.group(2))}
        yield m.group(1), attrs, text.count("\n", 0, m.start()) + 1, m.group(0)


def attr_ok(attrs, wants, contains, ic):
    for name, val in wants:
        got = [v for k, v in attrs.items() if k.lower() == name.lower()]
        if not got:
            return False
        if val is None:
            continue
        g = got[0]
        a, b = (g.lower(), val.lower()) if ic else (g, val)
        if (b not in a) if contains else (a != b):
            return False
    return True


def parse_wants(args):
    wants = []
    for spec in args.attr or []:
        name, sep, val = spec.partition("=")
        if not name:
            raise Fatal("bad --attr %r (use name=value or name)" % spec)
        wants.append((name, val if sep else None))
    if args.id is not None:
        wants.append(("id", args.id))
    return wants


def start_text(e, limit=220):
    s = "<%s%s>" % (e.tag, "".join(' %s="%s"' % kv for kv in e.attrib.items()))
    return s if len(s) <= limit else s[:limit - 3] + "..."


def format_match(m, args):
    head = "%s:%d" % (m["file"], m["line"])
    if args.full and m.get("xml"):
        x = m["xml"] if len(m["xml"]) <= 3000 else m["xml"][:3000] + "\n... (element truncated at 3000 chars)"
        return head + (" [regex-fallback]" if m.get("partial") else "") + "\n" + x
    if args.fields:
        vals = ["%s=%s" % (f, next((v for k, v in m["attrs"].items() if k.lower() == f.lower()), "-"))
                for f in args.fields]
        return "%s  %s  %s" % (head, m["tag"], "  ".join(vals))
    tag = m["start"] if m.get("start") else "<%s>" % m["tag"]
    return head + ("  [regex-fallback] " if m.get("partial") else "  ") + tag


def cmd_xml(args):
    wants = parse_wants(args)
    pat = args.file
    regex = re.compile(args.grep, re.S | (re.I if args.ignore_case else 0)) if args.grep else None
    args.fields = [f.strip() for f in args.fields.split(",") if f.strip()] if args.fields else None
    tag_l = args.tag.lower() if args.tag else None
    matches, total, skipped, nfiles = [], 0, [], 0
    for target in resolve_targets(args.target, args):
        if target.is_file:
            files = list(walk_files(target))
        elif pat:
            files = [x for x in walk_files(target, pat, None if "/" in pat.replace("\\", "/") else "ModuleData")
                     if x[0].lower().endswith(".xml")]
        else:
            files = [x for x in walk_files(target, "ModuleData/**/*.xml")]
        for path, rel in files:
            nfiles += 1
            with open(path, "rb") as fh:
                raw = fh.read()
            found = []
            try:
                root = parse_with_lines(raw)
                for e in root.iter():
                    if tag_l and e.tag.lower() != tag_l:
                        continue
                    if not attr_ok(e.attrib, wants, args.contains, args.ignore_case):
                        continue
                    ser = None
                    if regex or args.full:
                        ser = ET.tostring(e, encoding="unicode")
                        if regex and not regex.search(ser):
                            continue
                    found.append({"file": rel, "line": e.line, "tag": e.tag, "attrs": dict(e.attrib),
                                  "start": start_text(e), "xml": ser if args.full else None})
            except (expat.ExpatError, ValueError) as ex:
                reason = str(ex)
                text = raw.decode("utf-8-sig", errors="replace")
                for tag, attrs, line, st in regex_scan(text):
                    if tag_l and tag.lower() != tag_l:
                        continue
                    if not attr_ok(attrs, wants, args.contains, args.ignore_case):
                        continue
                    if regex and not regex.search(st):
                        continue
                    found.append({"file": rel, "line": line, "tag": tag, "attrs": attrs, "start": st[:220],
                                  "xml": st if args.full else None, "partial": True})
                skipped.append({"file": rel, "reason": reason, "regex_fallback_matches": len(found)})
            for m in found:
                total += 1
                if len(matches) < args.limit:
                    matches.append(m)
    log("scanned %d xml file(s), %d skipped" % (nfiles, len(skipped)))
    lines = [format_match(m, args) for m in matches]
    if skipped and not args.json:
        lines.append("skipped (not parseable, scanned by regex on start tags only): " +
                     "; ".join("%s (%s)" % (s["file"], s["reason"]) for s in skipped))
    payload = {"command": "xml", "files_scanned": nfiles, "matches": matches, "skipped": skipped}
    emit(args, payload, lines, total, len(matches))
    return 0 if total else 1


# ------------------------------------------------------------------ files / modules / compare

def cmd_files(args):
    out, total = [], 0
    for target in resolve_targets(args.target, args):
        for p, rel in walk_files(target, args.glob):
            total += 1
            if len(out) < args.limit:
                out.append({"file": rel, "size": os.path.getsize(p)})
    lines = ["%s  (%d bytes)" % (o["file"], o["size"]) for o in out]
    emit(args, {"command": "files", "files": out}, lines, total, len(out))
    return 0 if total else 1


def submodule_info(path):
    sm = os.path.join(path, "SubModule.xml")
    info = {"version": "", "dlls": [], "depends": []}
    if not os.path.isfile(sm):
        return info, False
    try:
        with open(sm, "rb") as fh:
            root = parse_with_lines(fh.read())
    except (expat.ExpatError, ValueError):
        return info, False
    for e in root.iter():
        v = e.attrib.get("value", "")
        if e.tag == "Version" and not info["version"]:
            info["version"] = v
        elif e.tag == "DLLName":
            info["dlls"].append(v)
        elif e.tag == "DependedModule":
            info["depends"].append(e.attrib.get("Id", ""))
    return info, True


def cmd_modules(args):
    mods = list_modules(game_dir(args))
    rows = []
    for key, (name, path) in mods.items():
        if args.text and args.text.lower() not in key:
            continue
        info, ok = submodule_info(path)
        rows.append({"module": name, "version": info["version"], "dlls": info["dlls"], "depends": info["depends"],
                     "has_submodule_xml": ok})
    shown = rows[:args.limit]
    lines = ["%-28s %-12s dlls=%s depends=%s" % (r["module"], r["version"] or "-", ",".join(r["dlls"]) or "-",
                                                ",".join(r["depends"]) or "-") for r in shown]
    emit(args, {"command": "modules", "modules": shown}, lines, len(rows), len(shown))
    return 0 if rows else 1


def index_dir(target, pat):
    return {rel.lower(): p for p, rel in walk_files(target, pat)}


def same_bytes(a, b):
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(1 << 20), fb.read(1 << 20)
            if x != y:
                return False
            if not x:
                return True


def cmd_compare(args):
    ta, tb = one_target(args.a, args), one_target(args.b, args)
    pat = args.file
    if ta.is_file and tb.is_file:
        ia, ib = {"file": ta.root}, {"file": tb.root}
    else:
        ia, ib = index_dir(ta, pat), index_dir(tb, pat)
    rows = []
    for k in sorted(set(ia) | set(ib)):
        if k not in ib:
            rows.append(("only_in_a", k))
        elif k not in ia:
            rows.append(("only_in_b", k))
        elif not same_bytes(ia[k], ib[k]):
            rows.append(("different", k))
    shown = rows[:args.limit]
    lines = ["%-10s %s" % (s, k) for s, k in shown]
    lines.append("compared %d vs %d file(s); %d difference(s)" % (len(ia), len(ib), len(rows)))
    emit(args, {"command": "compare", "a": ta.root, "b": tb.root, "files_a": len(ia), "files_b": len(ib),
                "differences": [{"status": s, "file": k} for s, k in shown]}, lines, len(rows), len(shown))
    return 0 if rows else 1


# ------------------------------------------------------------------ cli

def build_parser():
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument("--game-dir", help="Bannerlord root (default: env BANNERLORD_DIR, else the Steam path)")
    common.add_argument("--json", action="store_true", help="print one JSON object instead of text")
    ap = argparse.ArgumentParser(prog="bl_query.py", description="Read-only Bannerlord module queries.",
                                 epilog="Exit codes: 0 match, 1 no match, 2 usage/environment error.",
                                 parents=[common])
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("strings", parents=[common], help="search DLL(s) for strings (ASCII/UTF-8 and UTF-16LE)")
    s.add_argument("target", help="module name, 'bin', or a .dll / folder path")
    s.add_argument("terms", nargs="+")
    s.add_argument("--all-dlls", action="store_true", help="every DLL (default: the module's own, skipping libraries)")
    s.add_argument("--dll", help="only DLLs whose file name matches this glob")
    s.add_argument("--ignore-case", "-i", action="store_true", help="case-insensitive (ASCII letters)")
    s.set_defaults(fn=cmd_strings)

    x = sub.add_parser("xml", parents=[common], help="find elements in ModuleData XML")
    x.add_argument("target", help="module name, '*' for all modules, or an xml file / folder path")
    x.add_argument("--file", help="glob on file name or module-relative path (default ModuleData/**/*.xml)")
    x.add_argument("--tag", help="element name (case-insensitive)")
    x.add_argument("--attr", action="append", metavar="NAME=VALUE",
                   help="attribute filter, repeatable; name case-insensitive; 'NAME' alone = attribute exists")
    x.add_argument("--id", help="shortcut for --attr id=VALUE")
    x.add_argument("--contains", action="store_true", help="--attr/--id values match as substrings")
    x.add_argument("--ignore-case", "-i", action="store_true", help="case-insensitive attribute values and --grep")
    x.add_argument("--grep", help="regex over the element's serialized XML (incl. children)")
    x.add_argument("--fields", help="comma list of attributes to print")
    x.add_argument("--full", action="store_true", help="print the whole element")
    x.add_argument("--limit", type=int, default=20)
    x.set_defaults(fn=cmd_xml)

    f = sub.add_parser("files", parents=[common], help="locate files inside a module")
    f.add_argument("target", help="module name, '*' or a folder path")
    f.add_argument("--glob", help="pattern on file name, or on module-relative path if it contains '/'")
    f.add_argument("--limit", type=int, default=50)
    f.set_defaults(fn=cmd_files)

    m = sub.add_parser("modules", parents=[common], help="list modules (version, DLLs, dependencies)")
    m.add_argument("text", nargs="?", help="only module names containing this text")
    m.add_argument("--limit", type=int, default=100)
    m.set_defaults(fn=cmd_modules)

    c = sub.add_parser("compare", parents=[common], help="compare two modules/folders/files")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--file", default="ModuleData/**/*", help="glob (default ModuleData/**/*)")
    c.add_argument("--limit", type=int, default=50)
    c.set_defaults(fn=cmd_compare)
    return ap


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    args.game_dir, args.json = getattr(args, "game_dir", None), getattr(args, "json", False)
    try:
        if getattr(args, "limit", 1) < 1:
            raise Fatal("--limit must be >= 1")
        return args.fn(args)
    except Fatal as ex:
        log("error: %s" % ex)
        return 2
    except OSError as ex:
        log("error: %s" % ex)
        return 2


if __name__ == "__main__":
    sys.exit(main())
