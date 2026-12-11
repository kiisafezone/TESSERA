import importlib.util
from pathlib import Path


def load_module(path, name: str):
    """Load a .py file fresh, without registering it in sys.modules."""
    path = Path(path)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
