"""Decode War Thunder / WOP .clog files with the known XOR key.

Examples:
    python wiki/tools/decode_clog.py .game_logs/2026_12_23_07_46_31__39036.clog
    python wiki/tools/decode_clog.py --latest "client/.game_logs" --tail 80
    python wiki/tools/decode_clog.py --latest "client/.game_logs" --grep "failed to compile" --grep "error["

The default behavior writes <name>.clog.decoded.txt next to the input.
"""
from __future__ import annotations

import argparse
from pathlib import Path


XOR_KEY = [
    130, 135, 151, 64, 141, 139, 70, 11, 187, 115, 148, 3, 229, 179, 131, 83,
    105, 107, 131, 218, 149, 175, 74, 35, 135, 229, 151, 172, 36, 88, 175, 54,
    78, 225, 90, 249, 241, 1, 75, 177, 173, 182, 76, 76, 250, 116, 40, 105,
    194, 139, 17, 23, 213, 182, 71, 206, 179, 183, 205, 85, 254, 249, 193, 36,
    255, 174, 144, 46, 73, 108, 78, 9, 146, 129, 78, 103, 188, 107, 156, 222,
    177, 15, 104, 186, 139, 128, 68, 5, 135, 94, 243, 78, 254, 9, 151, 50,
    192, 173, 159, 233, 187, 253, 77, 6, 145, 80, 137, 110, 224, 232, 238, 153,
    83, 0, 60, 166, 184, 34, 65, 50, 177, 189, 245, 40, 80, 224, 114, 174,
]


def decode_bytes(data: bytes) -> bytes:
    return bytes(value ^ XOR_KEY[index % len(XOR_KEY)]
                 for index, value in enumerate(data))


def latest_log(directory: Path) -> Path:
    files = sorted(directory.glob("*.clog"), key=lambda path: path.stat().st_mtime)
    if not files:
        raise SystemExit(f"no .clog files in {directory}")
    return files[-1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path)
    parser.add_argument("--latest", type=Path, metavar="DIR",
                        help="decode the newest .clog in DIR")
    parser.add_argument("--out-dir", type=Path,
                        help="directory for .decoded.txt output")
    parser.add_argument("--grep", action="append", default=[],
                        help="print matching decoded lines; repeat for OR terms")
    parser.add_argument("--tail", type=int,
                        help="print the last N decoded lines instead of writing a file")
    parser.add_argument("--print", action="store_true",
                        help="print the full decoded text instead of writing a file")
    args = parser.parse_args()

    paths = list(args.paths)
    if args.latest:
        paths.append(latest_log(args.latest))
    if not paths:
        parser.error("provide at least one .clog path or --latest DIR")

    for path in paths:
        text = decode_bytes(path.read_bytes()).decode("utf-8", errors="replace")
        lines = text.splitlines()
        if args.grep:
            terms = [term.lower() for term in args.grep]
            for number, line in enumerate(lines, 1):
                if any(term in line.lower() for term in terms):
                    print(f"{path.name}:{number}: {line}")
            continue
        if args.tail is not None:
            for line in lines[-max(0, args.tail):]:
                print(line)
            continue
        if args.print:
            print(text, end="" if text.endswith("\n") else "\n")
            continue
        target_dir = args.out_dir or path.parent
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / (path.name + ".decoded.txt")
        target.write_text(text, encoding="utf-8")
        print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
