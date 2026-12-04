"""Architectural isolation test: consistency_engine must NEVER import discord."""

from __future__ import annotations

import ast
from pathlib import Path


def test_consistency_engine_has_zero_discord_imports() -> None:
    engine_root = Path(__file__).resolve().parents[2] / "src" / "consistency_engine"
    py_files = list(engine_root.rglob("*.py"))
    assert len(py_files) > 10

    violations: list[str] = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("discord"):
                        violations.append(f"{path}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod.startswith("discord"):
                    violations.append(f"{path}: from {mod} import ...")

    assert not violations, f"Found forbidden Discord imports in core engine: {violations}"
