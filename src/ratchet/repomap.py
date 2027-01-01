"""Aider-style repo map: tree-sitter symbol extraction, ranked by cross-file references, token-bounded."""
import re
from pathlib import Path

import tree_sitter_python as tspython
from tree_sitter import Language, Parser

_parser = Parser(Language(tspython.language()))
SKIP = {".git", "__pycache__", ".venv", "venv", "node_modules", "sessions", "build", "dist", "site-packages", ".tox",
        ".mypy_cache", ".pytest_cache", ".ruff_cache"}


def _sig(node, src: bytes) -> str:
    """First line of a def/class, e.g. `def f(a, b) -> int:` """
    return src[node.start_byte:node.end_byte].split(b"\n", 1)[0].decode(errors="replace").strip()


def symbols(path: Path) -> list[tuple[int, str]]:
    """[(indent_level, signature)] for classes/functions; methods are level 1."""
    src = path.read_bytes()
    out = []

    def walk(node, depth):
        for c in node.children:
            if c.type == "decorated_definition":
                c = c.child_by_field_name("definition")
            if c is not None and c.type in ("function_definition", "class_definition"):
                out.append((depth, _sig(c, src)))
                if c.type == "class_definition":
                    walk(c.child_by_field_name("body"), depth + 1)

    walk(_parser.parse(src).root_node, 0)
    return out


def est_tokens(s: str) -> int:
    return len(s) // 4 + 1  # ponytail: chars/4 estimate, swap for litellm.token_counter if precision matters


def repo_map(root: str | Path, budget_tokens: int = 1000) -> str:
    """Files ranked by how many other files mention their symbols; fill until the token budget is hit."""
    root = Path(root)
    texts, syms = {}, {}
    for p in sorted(root.rglob("*.py")):
        if SKIP & set(p.relative_to(root).parts) or not p.resolve().is_relative_to(root.resolve()):
            continue
        try:  # a dangling link or a latin-1 file must not stop the run
            texts[p], syms[p] = p.read_text(), symbols(p)
        except (OSError, UnicodeDecodeError):
            continue
    files = list(texts)
    names = {p: {re.findall(r"(\w+)\(", s)[0] for _, s in syms[p] if re.findall(r"(\w+)\(", s)}
             | {m for _, s in syms[p] for m in re.findall(r"class (\w+)", s)} for p in files}

    def rank(p):  # incoming references from other files; tests rank lowest, ties by path
        refs = sum(any(re.search(rf"\b{n}\b", texts[q]) for n in names[p]) for q in files if q != p)
        return (p.name.startswith("test_"), -refs, str(p))

    lines, used, shown = [], 0, 0
    for p in sorted(files, key=rank):
        block = [f"{p.relative_to(root)}:"] + [f"{'  ' * (d + 1)}{s}" for d, s in syms[p]]
        cost = est_tokens("\n".join(block))
        if used + cost > budget_tokens:
            continue
        lines += block
        used += cost
        shown += 1
    if shown < len(files):
        lines.append(f"[{len(files) - shown} more files not shown; use search/read_file]")
    return "\n".join(lines)
