"""Structure.md rule 4, enforced: money-path modules are float-free.

AST-based, so docstrings and comments don't false-positive: any float
constant or call to float() in a money-path file fails the build.
"""

import ast
from pathlib import Path

import pytest

MONEY_PATH_FILES = [
    "src/arb/engine/depth.py",
    "src/arb/engine/fees.py",
    "src/arb/engine/triangular.py",
    "src/arb/engine/cross.py",
]
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("rel", MONEY_PATH_FILES)
def test_no_floats_on_the_money_path(rel):
    tree = ast.parse((ROOT / rel).read_text())
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            violations.append(f"float literal {node.value!r} at line {node.lineno}")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float":
            violations.append(f"float() call at line {node.lineno}")
    assert not violations, f"{rel}: {violations}"
