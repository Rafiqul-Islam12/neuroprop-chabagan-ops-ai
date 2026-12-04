"""Architecture test (statement Section 19): the domain core imports nothing
but the standard library and itself. If core/ ever imports an adapter, a
framework, a database driver, an HTTP client or an LLM SDK, this fails."""
import ast
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent / "core"
STDLIB = set(sys.stdlib_module_names) | {"__future__"}


def _imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name.split(".")[0], node.lineno
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split(".")[0], node.lineno


def test_core_imports_only_stdlib_and_core():
    bad = []
    for f in CORE.rglob("*.py"):
        for mod, line in _imports(f):
            if mod not in STDLIB and mod != "core":
                bad.append(f"{f.relative_to(CORE.parent)}:{line} imports {mod}")
    assert not bad, "core must stay framework-free:\n" + "\n".join(bad)
