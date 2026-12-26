from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def load_static_plugins(plugins_dir: str | Path = "plugins") -> list[str]:
    """Scan and load plugins/*.py once at startup (no hot-reload state pollution)."""
    root = Path(plugins_dir)
    if not root.is_dir():
        return []

    loaded: list[str] = []
    for py_file in sorted(root.glob("*.py")):
        if py_file.name.startswith("_"):
            continue
        mod_name = f"gateway_plugin_{py_file.stem}"
        try:
            spec = importlib.util.spec_from_file_location(mod_name, py_file)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
            loaded.append(py_file.name)
            logger.info("Loaded plugin: %s", py_file.name)
        except Exception:
            logger.exception("Failed to load plugin %s", py_file.name)
    return loaded
