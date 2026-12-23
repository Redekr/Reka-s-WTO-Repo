"""Build the machine-readable WOP function index and generated reference pages."""
from __future__ import annotations

import ast
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
WIKI = Path(__file__).resolve().parents[1]
PATCHLOADER = ROOT / "source" / "WOP-PatchLoader" / "3.0.0-26309"


def format_arguments(args: ast.arguments) -> str:
    parts: list[str] = []
    positional = [*args.posonlyargs, *args.args]
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for index, (arg, default) in enumerate(zip(positional, defaults)):
        text = arg.arg
        if arg.annotation is not None:
            text += ": " + ast.unparse(arg.annotation)
        if default is not None:
            text += "=" + ast.unparse(default)
        parts.append(text)
        if args.posonlyargs and index == len(args.posonlyargs) - 1:
            parts.append("/")
    if args.vararg is not None:
        text = "*" + args.vararg.arg
        if args.vararg.annotation is not None:
            text += ": " + ast.unparse(args.vararg.annotation)
        parts.append(text)
    if args.kwonlyargs:
        if args.vararg is None:
            parts.append("*")
        for arg, default in zip(args.kwonlyargs, args.kw_defaults):
            text = arg.arg
            if arg.annotation is not None:
                text += ": " + ast.unparse(arg.annotation)
            if default is not None:
                text += "=" + ast.unparse(default)
            parts.append(text)
    if args.kwarg is not None:
        text = "**" + args.kwarg.arg
        if args.kwarg.annotation is not None:
            text += ": " + ast.unparse(args.kwarg.annotation)
        parts.append(text)
    return ", ".join(parts)


def function_signature(node: ast.FunctionDef) -> str:
    result = f"{node.name}({format_arguments(node.args)})"
    if node.returns is not None:
        result += " -> " + ast.unparse(node.returns)
    return result


def parse_patchloader(module: str, path: Path) -> list[dict]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    relative = path.relative_to(ROOT).as_posix()
    entries = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        private = node.name.startswith("_")
        doc = ast.get_docstring(node) or ""
        summary = doc.strip().splitlines()[0].strip() if doc.strip() else ""
        tags = ["patchloader", module]
        if private:
            tags.append("private")
        if node.name.startswith("cmd_") or node.name == "main":
            tags.append("cli")
        entries.append({
            "name": node.name,
            "kind": "patchloader",
            "signature": function_signature(node),
            "source": relative,
            "line": node.lineno,
            "visibility": "private" if private else "public",
            "summary": summary,
            "doc": doc,
            "pitfalls": [],
            "tags": sorted(set(tags)),
            "module": module,
        })
    return entries


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_game_reference(functions: list[dict]) -> None:
    lines = [
        "# WOP game functions (`wtoffline_*`)",
        "",
        "这些是从当前 WOP `game.vromfs.bin` 中提取的 `wtoffline_*` 定义。",
        "这里只保存签名和来源位置，不保存游戏源码。源码行号可能随存档版本变化。",
        "",
    ]
    for source in sorted({item["source"] for item in functions}):
        subset = sorted(
            (item for item in functions if item["source"] == source),
            key=lambda item: (item["line"], item["name"]),
        )
        lines.extend([f"## `{source}`", ""])
        for item in subset:
            lines.extend([
                f"### `{item['name']}`",
                "",
                "```das",
                item["signature"],
                "```",
                "",
                f"- visibility: `{item['visibility']}`",
                f"- line: `{item['line']}`",
                "",
            ])
    target = WIKI / "game-api" / "wtoffline-functions.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "\n".join(lines), encoding="utf-8"
    )


def write_patchloader_reference(module: str, entries: list[dict]) -> None:
    lines = [
        f"# `{module}` API",
        "",
        "由 `source/WOP-PatchLoader/3.0.0-26309` 源码自动生成。",
        "签名和文档字符串来自源码；调用前仍应确认当前加载器版本的实现。",
        "",
    ]
    for item in entries:
        lines.extend([
            f"## `{item['name']}`",
            "",
            "```python",
            item["signature"],
            "```",
            "",
            f"- source: `{item['source']}:{item['line']}`",
            f"- visibility: `{item['visibility']}`",
            "",
        ])
        if item.get("doc"):
            lines.extend([item["doc"].strip(), ""])
    target = WIKI / "patchloader" / f"{module}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "\n".join(lines), encoding="utf-8"
    )


def main() -> int:
    game_data = load_json(WIKI / "data" / "game-functions.json", {})
    native_entries = load_json(WIKI / "data" / "native-functions.json", [])
    patch_entries = []
    for module in ("wop_patch", "wop_profile"):
        patch_entries.extend(parse_patchloader(module, PATCHLOADER / f"{module}.py"))
    game_entries = game_data.get("functions", [])
    entries = [*patch_entries, *game_entries, *native_entries]
    entries.sort(key=lambda item: (item["kind"], item["name"], item["source"]))
    counts = {}
    for item in entries:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    index = {
        "schema": "wop-wiki-index/1",
        "sourceVersion": game_data.get("sourceVersion", "WOP 0.9.6 / client 2.63.0.9"),
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "counts": counts,
        "entries": entries,
    }
    (WIKI / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    write_game_reference(game_entries)
    write_patchloader_reference(
        "wop_patch", [item for item in patch_entries if item["module"] == "wop_patch"]
    )
    write_patchloader_reference(
        "wop_profile", [item for item in patch_entries if item["module"] == "wop_profile"]
    )
    print(f"wrote {len(entries)} entries: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
