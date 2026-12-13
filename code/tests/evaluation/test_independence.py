import ast
from pathlib import Path


def test_evaluation_does_not_import_engine():
    forbidden = {"engine", "agent", "providers", "output", "runner", "media"}
    directory = Path(__file__).resolve().parents[2] / "evaluation"
    for path in directory.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
                names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.Call) and (isinstance(node.func, ast.Name) and node.func.id == "__import__"
                                               or isinstance(node.func, ast.Attribute) and node.func.attr == "import_module"):
                assert node.args and isinstance(node.args[0], ast.Constant), f"dynamic import in {path}"
                names = [node.args[0].value]
            for name in names:
                assert not forbidden.intersection(name.split(".")), f"forbidden dependency {name} in {path}"
