"""Query the checked-in WOP function index.

Examples:
    python wiki/tools/query.py is_in_area
    python wiki/tools/query.py --kind game --tag air
    python wiki/tools/query.py --json capture
    python wiki/tools/query.py --exact configure_root
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


INDEX = Path(__file__).resolve().parents[1] / "index.json"


def load_index() -> dict:
    return json.loads(INDEX.read_text(encoding="utf-8"))


def matches(entry: dict, terms: list[str], kind: str | None, tag: str | None) -> bool:
    if kind and entry.get("kind") != kind:
        return False
    if tag and tag.lower() not in {item.lower() for item in entry.get("tags", [])}:
        return False
    if not terms:
        return True
    haystack = " ".join([
        entry.get("name", ""),
        entry.get("signature", ""),
        entry.get("summary", ""),
        entry.get("source", ""),
        " ".join(entry.get("tags", [])),
        " ".join(entry.get("pitfalls", [])),
    ]).lower()
    return all(term.lower() in haystack for term in terms)


def print_entry(entry: dict) -> None:
    print(f"[{entry.get('kind', '?')}] {entry.get('name', '?')}")
    print(f"  {entry.get('signature', '')}")
    if entry.get("source"):
        line = f":{entry['line']}" if entry.get("line") else ""
        print(f"  source: {entry['source']}{line}")
    if entry.get("summary"):
        print(f"  summary: {entry['summary']}")
    if entry.get("tags"):
        print(f"  tags: {', '.join(entry['tags'])}")
    for pitfall in entry.get("pitfalls", []):
        print(f"  pitfall: {pitfall}")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("terms", nargs="*", help="case-insensitive search terms")
    parser.add_argument("--kind", choices=("game", "patchloader", "native"))
    parser.add_argument("--tag", help="exact tag filter (case-insensitive)")
    parser.add_argument("--exact", action="store_true", help="require exact name match")
    parser.add_argument("--json", action="store_true", help="emit matching entries as JSON")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    data = load_index()
    entries = data.get("entries", [])
    if args.exact:
        if not args.terms:
            parser.error("--exact requires a name")
        entries = [item for item in entries
                   if item.get("name", "").lower() == args.terms[0].lower()]
        if len(args.terms) > 1:
            entries = [item for item in entries
                       if matches(item, args.terms[1:], args.kind, args.tag)]
        elif args.kind or args.tag:
            entries = [item for item in entries if matches(item, [], args.kind, args.tag)]
    else:
        entries = [item for item in entries
                   if matches(item, args.terms, args.kind, args.tag)]
    if len(args.terms) == 1:
        entries.sort(key=lambda item: (item.get("name", "").lower() != args.terms[0].lower(),
                                       item.get("kind", ""), item.get("name", "")))
    if args.json:
        print(json.dumps(entries[:args.limit], ensure_ascii=False, indent=2))
        return 0
    if not entries:
        print("no matches")
        return 1
    total = len(entries)
    for entry in entries[:args.limit]:
        print_entry(entry)
    if total > args.limit:
        print(f"... {total - args.limit} more; increase --limit or narrow the query")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
