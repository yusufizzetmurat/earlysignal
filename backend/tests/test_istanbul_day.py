"""No code takes "today" from the server clock."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECKED = [*sorted((ROOT / "app").rglob("*.py")), *sorted((ROOT / "scripts").rglob("*.py"))]

# calls that read the server's day or a naive clock
BARE = {("date", "today"), ("datetime", "today"), ("datetime", "utcnow")}


def bare_clock_calls(source: str) -> list[tuple[int, str]]:
    """``date.today()``, ``datetime.today()``, ``datetime.utcnow()`` and ``datetime.now()`` with no
    zone, as (line, text)."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        owner = node.func.value
        if not isinstance(owner, ast.Name):
            continue
        name = (owner.id, node.func.attr)
        if name in BARE or (name == ("datetime", "now") and not node.args and not node.keywords):
            found.append((node.lineno, f"{owner.id}.{node.func.attr}()"))
    return found


def test_the_check_finds_what_it_is_meant_to_find() -> None:
    bad = "from datetime import date, datetime\nx = date.today()\ny = datetime.now()\n"
    assert [t for _, t in bare_clock_calls(bad)] == ["date.today()", "datetime.now()"]
    bad2 = "from datetime import datetime\na = datetime.utcnow()\nb = datetime.today()\n"
    assert [t for _, t in bare_clock_calls(bad2)] == ["datetime.utcnow()", "datetime.today()"]
    fine = "from datetime import UTC, datetime\nz = datetime.now(UTC)\nj = istanbul_today()\n"
    assert bare_clock_calls(fine) == []


@pytest.mark.parametrize("path", CHECKED, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_bare_server_day(path: Path) -> None:
    found = bare_clock_calls(path.read_text(encoding="utf-8"))
    assert not found, f"{path.relative_to(ROOT)}: use istanbul_today() (or a zoned now): {found}"
