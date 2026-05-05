"""Run the pinned query corpus and write results.md.

Compares bytes returned by each tool vs a baseline (full-file read for symbol
queries; full-file read for outlines; sum of matching files for refs).
"""
from __future__ import annotations
import json
import statistics
import time
from pathlib import Path

from codemunch.indexer import Indexer
from codemunch.query import Query


SKIP_DIRS = {".venv", "venv", ".git", "__pycache__", "node_modules",
             "dist", "build", ".pytest_cache", ".mypy_cache", ".ruff_cache",
             ".tox", ".nox", ".codemunch"}


def walk_python_files(repo: Path):
    for p in repo.rglob("*.py"):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS for part in p.relative_to(repo).parts):
            continue
        yield p


def file_size(repo: Path, file: str) -> int:
    p = repo / file
    return p.stat().st_size if p.exists() else 0


def baseline_bytes(repo: Path, tool: str, args: dict, q: Query) -> int:
    if tool == "search_symbols":
        total = 0
        needle = args["query"].lower().encode()
        for p in walk_python_files(repo):
            try:
                data = p.read_bytes()
                if needle in data.lower():
                    total += len(data)
            except OSError:
                continue
        return total
    if tool == "get_symbol_source":
        src = q.get_symbol_source(args["qualified_name"])
        if not src:
            return 0
        return file_size(repo, src["file"])
    if tool == "get_file_outline":
        return file_size(repo, args["file"])
    if tool == "get_repo_outline":
        return sum(p.stat().st_size for p in walk_python_files(repo))
    if tool == "find_references":
        needle = args["name"].encode()
        total = 0
        for p in walk_python_files(repo):
            try:
                if needle in p.read_bytes():
                    total += p.stat().st_size
            except OSError:
                continue
        return total
    if tool == "get_context_bundle":
        bundle = q.get_context_bundle(args["qualified_name"])
        if not bundle or not bundle.get("target"):
            return 0
        target = bundle["target"]
        if not isinstance(target, dict) or not target.get("file"):
            return 0
        total = file_size(repo, target["file"])
        for c in bundle.get("callers", []):
            total += file_size(repo, c["file"])
        return total
    return 0


def call_tool(tool: str, args: dict, q: Query):
    if tool == "search_symbols":
        return q.search_symbols(args["query"], args.get("kind"),
                                int(args.get("limit", 50)))
    if tool == "get_symbol_source":
        return q.get_symbol_source(args["qualified_name"])
    if tool == "get_file_outline":
        return q.get_file_outline(args["file"])
    if tool == "get_repo_outline":
        return q.get_repo_outline(int(args.get("max_depth", 4)))
    if tool == "find_references":
        return q.find_references(args["name"], int(args.get("limit", 200)))
    if tool == "get_context_bundle":
        return q.get_context_bundle(args["qualified_name"])
    raise ValueError(f"unknown tool {tool}")


def main() -> None:
    here = Path(__file__).resolve().parent
    config = json.loads((here / "queries.json").read_text())
    repo = (here / config["repo_path"]).resolve()
    if not repo.exists():
        raise SystemExit(f"repo not found: {repo}")

    print(f"Indexing {repo} ...")
    t0 = time.monotonic()
    stats = Indexer(repo).reindex(force=False)
    index_ms = int((time.monotonic() - t0) * 1000)
    print(f"  indexed={stats['indexed']} skipped={stats['skipped']} "
          f"deleted={stats['deleted']} ms={stats['ms']}")

    q = Query(repo)
    rows = []
    for spec in config["queries"]:
        t0 = time.monotonic()
        result = call_tool(spec["tool"], spec["args"], q)
        query_ms = int((time.monotonic() - t0) * 1000)
        bytes_returned = len(json.dumps(result, default=str).encode("utf-8"))
        bytes_baseline = baseline_bytes(repo, spec["tool"], spec["args"], q)
        savings_pct = (
            1 - bytes_returned / bytes_baseline
            if bytes_baseline > 0 else 0.0
        )
        rows.append({
            "id": spec["id"], "tool": spec["tool"],
            "bytes_returned": bytes_returned,
            "bytes_baseline": bytes_baseline,
            "savings_pct": savings_pct,
            "query_ms": query_ms,
        })
        print(f"  {spec['id']:7s} {spec['tool']:18s} "
              f"returned={bytes_returned:>9d}  "
              f"baseline={bytes_baseline:>9d}  "
              f"saved={savings_pct*100:5.1f}%  "
              f"ms={query_ms}")

    savings = [r["savings_pct"] for r in rows]
    median = statistics.median(savings)
    p95 = sorted(savings)[int(len(savings) * 0.95) - 1] if len(savings) >= 20 else max(savings)
    mean = statistics.mean(savings)

    md = ["# codemunch benchmark - results", ""]
    md.append(f"Repo: `{repo.name}`")
    md.append(f"Index: {stats['indexed']} files indexed, {stats['skipped']} skipped, {index_ms} ms")
    md.append("")
    md.append(f"**Headline:** median savings = **{median*100:.1f}%** "
              f"(mean {mean*100:.1f}%, p95 {p95*100:.1f}%)")
    md.append(f"Pass criterion: median >= 85%. Result: "
              f"{'PASS' if median >= 0.85 else 'FAIL'}")
    md.append("")
    md.append("| id | tool | bytes_returned | bytes_baseline | savings | ms |")
    md.append("|---|---|--:|--:|--:|--:|")
    for r in rows:
        md.append(f"| {r['id']} | {r['tool']} | {r['bytes_returned']} | "
                  f"{r['bytes_baseline']} | {r['savings_pct']*100:.1f}% | "
                  f"{r['query_ms']} |")
    md.append("")
    md.append("## Honesty note")
    md.append("This measures **bytes returned by the tool** vs **bytes you would have "
              "read with full-file access** to answer the same query. It does NOT "
              "measure end-to-end Claude tokens, which include system prompt overhead, "
              "tool-call framing, and any subsequent file reads the model still does. "
              "Token estimate `bytes/4` is a rough heuristic; real tokens differ.")
    out = here / "results.md"
    out.write_text("\n".join(md), encoding="utf-8")
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
