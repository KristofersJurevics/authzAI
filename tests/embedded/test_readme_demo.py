"""examples/embedded/readme_demo.py — the code at the top of the README — runs as published.

The README shows this file verbatim, and the GIF under it is a recording of it running, so
the file, the README and the refusal it prints must not drift apart.
"""

from __future__ import annotations

import ast
import runpy
import socket
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "examples" / "embedded" / "readme_demo.py"


def _code_after_docstring() -> str:
    source = SCRIPT.read_text()
    docstring = ast.parse(source).body[0]
    return "".join(source.splitlines(keepends=True)[docstring.end_lineno :]).strip()


def test_main_is_at_most_ten_lines() -> None:
    main = next(
        node
        for node in ast.parse(SCRIPT.read_text()).body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "main"
    )
    last = main.body[-1].end_lineno
    assert last is not None
    lines = last - main.body[0].lineno + 1
    assert lines <= 10, lines


def test_readme_shows_the_script_verbatim() -> None:
    assert _code_after_docstring() in (ROOT / "README.md").read_text()


def test_demo_runs_offline_and_is_refused_at_hop_three(monkeypatch, capsys) -> None:
    def refuse(*_a, **_k):
        raise AssertionError("the README demo opened a network connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.chdir(ROOT)

    runpy.run_path(str(SCRIPT), run_name="__main__")

    out = capsys.readouterr().out.splitlines()
    assert out == [
        "allow  user:alice → agent://bank-assistant → agent://balance-agent",
        "deny   agent://support-agent → mcp://accounts.internal/terminate_account "
        "OUT_OF_SCOPE at hop 3",
    ]
