"""Extract WOP-added daScript function signatures from a WOP game archive.

The wiki branch stores only signatures and source locations, not game source.
Run this from a local checkout that has a WOP 0.9.6 / 2.63.0.9 install:

    python wiki/tools/extract_game_functions.py \
        --game-root "E:/WarThunderOffline/263-019" \
        --loader "tools/WOP-PatchLoader"

The default output is wiki/data/game-functions.json.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


DEF_RE = re.compile(
    r"^\s*def\s+(?:(public|private)\s+)?(wtoffline_[A-Za-z0-9_]+)\s*\("
)


def signature(lines: list[str], start: int) -> tuple[str, int]:
    """Return the complete signature and the line after it."""
    text = lines[start].strip()
    depth = text.count("(") - text.count(")")
    end = start
    while depth > 0:
        end += 1
        if end >= len(lines):
            raise ValueError(f"unterminated signature at line {start + 1}")
        line = lines[end].strip()
        text += " " + line
        depth += line.count("(") - line.count(")")
    sig = text.split("{", 1)[0].strip()
    sig = re.sub(r"\s+", " ", sig)
    return sig, end + 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-root", required=True, type=Path)
    parser.add_argument(
        "--archive", default="client/game.vromfs.bin",
        help="archive path; relative paths are resolved under --game-root",
    )
    parser.add_argument(
        "--archive-label", default="client/game.vromfs.bin",
        help="stable logical path recorded in the wiki",
    )
    parser.add_argument(
        "--loader",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "tools" / "WOP-PatchLoader",
        help="WOP-PatchLoader directory containing wop_patch.py",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "game-functions.json",
    )
    args = parser.parse_args()

    loader = args.loader.resolve()
    sys.path.insert(0, str(loader))
    import wop_patch  # type: ignore

    wop_patch.configure_root(args.game_root.resolve())
    archive_path = Path(args.archive)
    if not archive_path.is_absolute():
        archive_path = args.game_root.resolve() / archive_path
    image = wop_patch.read_archive(archive_path)
    functions = []
    for member, raw in sorted(image.members.items()):
        if not member.endswith(".das"):
            continue
        lines = raw.decode("utf-8", errors="replace").splitlines()
        for index, line in enumerate(lines):
            match = DEF_RE.match(line)
            if not match:
                continue
            visibility, name = match.group(1) or "internal", match.group(2)
            sig, _after = signature(lines, index)
            stem = Path(member).stem
            name_tags = name.removeprefix("wtoffline_").split("_")[:2]
            tags = ["wop", "game", stem, *name_tags]
            if "spawn" in name.lower() or "respawn" in name.lower():
                tags.append("spawn")
            functions.append({
                "name": name,
                "kind": "game",
                "signature": sig,
                "source": f"{args.archive_label}::{member}",
                "line": index + 1,
                "visibility": visibility,
                "summary": "",
                "pitfalls": [],
                "tags": sorted(set(tags)),
            })
    payload = {
        "schema": "wop-wiki-game-functions/1",
        "sourceVersion": "WOP 0.9.6 / client 2.63.0.9",
        "archive": args.archive_label,
        "count": len(functions),
        "functions": functions,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {len(functions)} game functions to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
