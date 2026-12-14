"""Mail-format patches and git diffs (no tree-sitter grammar).

Each message (from a `From <sha>` line, or the file start) with a
`Subject:` header becomes a `patch` symbol named by the subject without
its `[PATCH ...]` prefix; the commit message is its docstring. Each
`diff --git` section becomes a `patch_file` whose path is the file's
path. A plain `.diff` has only `patch_file` symbols.
"""
from __future__ import annotations
import re
from email.header import decode_header, make_header

from codemunch.engine import DOC_MAX, Language, signature

_FROM = re.compile(rb"From [0-9a-f]{7,64} ")
_PREFIX = re.compile(r"^(?:\[[^\]]*\]\s*)+")
_HEADER = re.compile(rb"[A-Za-z][A-Za-z0-9-]*:")


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _subject(value: str) -> str:
    try:
        value = str(make_header(decode_header(value)))
    except (ValueError, LookupError):
        pass
    return " ".join(_PREFIX.sub("", " ".join(value.split())).split())


def _unquote(path: str) -> str:
    if len(path) >= 2 and path[0] == path[-1] == '"':
        path = path[1:-1]
    return path


def _file_path(lines: list[bytes], start: int, stop: int) -> str | None:
    """Path of one `diff --git` section: new name, else old, else header."""
    new = old = renamed = None
    for line in lines[start + 1:stop]:
        if line.startswith(b"@@"):
            break
        text = _text(line).rstrip("\r\n")
        if text.startswith("+++ "):
            new = _unquote(text[4:].split("\t")[0])
        elif text.startswith("--- "):
            old = _unquote(text[4:].split("\t")[0])
        elif text.startswith("rename to "):
            renamed = text[len("rename to "):]
    for cand, strip in ((new, "b/"), (old, "a/")):
        if cand and cand != "/dev/null":
            return cand[len(strip):] if cand.startswith(strip) else cand
    if renamed:
        return renamed
    head = _text(lines[start]).rstrip("\r\n")[len("diff --git "):]
    # "a/<p> b/<p>": both halves are the same length when unrenamed.
    half = (len(head) - 1) // 2
    if head.startswith("a/") and head[half + 1:half + 3] == "b/":
        return head[half + 3:]
    return head.split(" b/", 1)[-1] or None


def extract(source: bytes, rel_path: str) -> dict:
    lines = source.split(b"\n")
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line) + 1)
    total = len(source)

    def span(first: int, last_excl: int) -> tuple[int, int, int]:
        """Byte start, byte end and last line, trailing blanks dropped."""
        while last_excl > first + 1 and not lines[last_excl - 1].strip():
            last_excl -= 1
        end = min(offsets[last_excl], total)
        return offsets[first], end, last_excl

    msg_starts = [i for i, line in enumerate(lines) if _FROM.match(line)]
    if not msg_starts or msg_starts[0] != 0:
        msg_starts.insert(0, 0)
    bounds = list(zip(msg_starts, msg_starts[1:] + [len(lines)]))

    symbols: list[dict] = []
    for m_start, m_stop in bounds:
        diffs = [i for i in range(m_start, m_stop)
                 if lines[i].startswith(b"diff --git ")]
        body_stop = diffs[0] if diffs else m_stop
        subject_at = None
        subject = ""
        body_from = None
        i = m_start
        while i < body_stop:
            line = lines[i].rstrip(b"\r")
            if not line:
                body_from = i + 1
                break
            if line.lower().startswith(b"subject:"):
                subject_at = i
                subject = _text(line[len(b"subject:"):])
                while (i + 1 < body_stop and lines[i + 1][:1] in (b" ", b"\t")
                       and lines[i + 1].strip()):
                    i += 1
                    subject += " " + _text(lines[i]).strip()
            elif not (_HEADER.match(line) or _FROM.match(line)
                      or line[:1] in (b" ", b"\t")):
                break
            i += 1
        name = _subject(subject) if subject_at is not None else ""
        if name:
            start, end, last = span(m_start, m_stop)
            doc = None
            if body_from is not None:
                msg = []
                for line in lines[body_from:body_stop]:
                    if line.rstrip(b"\r") == b"---":
                        break
                    msg.append(_text(line).rstrip())
                doc = "\n".join(msg).strip()[:DOC_MAX] or None
            def_byte = offsets[subject_at]
            symbols.append({
                "name": name, "path": name, "kind": "patch", "parent": None,
                "start_byte": start, "end_byte": end, "def_byte": def_byte,
                "start_line": m_start + 1, "end_line": last,
                "signature": signature(source, def_byte, None, end),
                "docstring": doc,
            })
        for n, d_start in enumerate(diffs):
            d_stop = diffs[n + 1] if n + 1 < len(diffs) else m_stop
            if n + 1 == len(diffs):
                # A mail ends with "-- " and the git version: not part of
                # the diff. Only the last few lines are checked, since a
                # hunk can remove a "- " line.
                tail = [j for j in range(d_stop - 1, d_start, -1)
                        if lines[j].strip()][:3]
                d_stop = next((j for j in tail
                               if lines[j].rstrip(b"\r") == b"-- "), d_stop)
            path = _file_path(lines, d_start, d_stop)
            if not path:
                continue
            start, end, last = span(d_start, d_stop)
            symbols.append({
                "name": path, "path": path, "kind": "patch_file",
                "parent": None, "start_byte": start, "end_byte": end,
                "def_byte": start, "start_line": d_start + 1,
                "end_line": last,
                "signature": signature(source, start, None, end),
            })
    return {"symbols": symbols, "imports": []}


LANGUAGE = Language(name="patch", extensions=(".patch", ".diff"),
                    extract=extract)
