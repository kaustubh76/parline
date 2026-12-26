"""The wheel ships the library only, and the repo tools still find the demo agent.

A top-level ``agents`` package in the wheel overwrote the OpenAI Agents SDK (it installs
under the same name): ``from agents import Agent`` failed after ``pip install parline``.
"""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _find_config() -> tuple[list[str], list[str]]:
    """``where`` and ``include`` of ``[tool.setuptools.packages.find]``."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    try:
        import tomllib
    except ModuleNotFoundError:          # Python 3.10: read the two lines we need
        section = text.split("[tool.setuptools.packages.find]", 1)[1].split("\n[", 1)[0]

        def strings(key: str) -> list[str]:
            m = re.search(rf"^{key}\s*=\s*\[(.*?)\]", section, re.M | re.S)
            assert m, f"{key} missing from [tool.setuptools.packages.find]"
            return re.findall(r'"([^"]*)"', m.group(1))
        return strings("where"), strings("include")
    find = tomllib.loads(text)["tool"]["setuptools"]["packages"]["find"]
    return list(find["where"]), list(find["include"])


def _packages(where: list[str], include: list[str]) -> set[str]:
    """What setuptools' find_packages(namespaces=False) would ship: dirs with __init__.py."""
    found: set[str] = set()
    for base in where:
        root = ROOT / base
        for init in root.rglob("__init__.py"):
            parts = init.parent.relative_to(root).parts
            if not parts or any(p.startswith(".") or p == "__pycache__" for p in parts):
                continue
            # a package is only reachable if every parent directory is a package too
            if not all((root.joinpath(*parts[:i]) / "__init__.py").is_file()
                       for i in range(1, len(parts))):
                continue
            name = ".".join(parts)
            if any(fnmatch.fnmatchcase(name, pat) for pat in include):
                found.add(name)
    return found


def test_wheel_ships_only_the_parline_package():
    where, include = _find_config()
    shipped = _packages(where, include)
    assert "parline" in shipped
    assert {name.split(".")[0] for name in shipped} == {"parline"}
    assert not any(name.startswith("agents") for name in shipped)


@pytest.mark.parametrize("tool", ["preflight.py", "post_numbers.py"])
def test_tools_import_the_demo_agent_from_any_directory(tool, tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    done = subprocess.run([sys.executable, str(ROOT / "tools" / tool), "--help"],
                          cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    assert "usage" in done.stdout.lower()
