#!/usr/bin/env python3
"""Entry point for the PA²S local operator dashboard CLI/server."""
import importlib.util
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True


def _load_dashboard_pkg():
    logical = Path(os.path.abspath(__file__))
    install_root = logical.parent
    here = logical.resolve()
    candidates = [
        here.parent / 'dashboard_app' / '__init__.py',   # installed under $KIT_GLOBAL/
        here.parents[1] / 'dashboard' / '__init__.py',   # repo checkout shared/scripts/dashboard.py
    ]
    for init_file in candidates:
        if init_file.is_file():
            pkg_dir = init_file.parent
            if str(pkg_dir.parent) not in sys.path:
                sys.path.insert(0, str(pkg_dir.parent))
            spec = importlib.util.spec_from_file_location(
                'dashboard_app', init_file, submodule_search_locations=[str(pkg_dir)]
            )
            module = importlib.util.module_from_spec(spec)
            sys.modules['dashboard_app'] = module
            spec.loader.exec_module(module)
            data_spec = importlib.util.spec_from_file_location('dashboard_app.data', pkg_dir / 'data.py')
            data_mod = importlib.util.module_from_spec(data_spec)
            sys.modules['dashboard_app.data'] = data_mod
            data_spec.loader.exec_module(data_mod)
            data_mod._INSTALL_ROOT = install_root
            srv_spec = importlib.util.spec_from_file_location('dashboard_app.server', pkg_dir / 'server.py')
            srv_mod = importlib.util.module_from_spec(srv_spec)
            sys.modules['dashboard_app.server'] = srv_mod
            srv_spec.loader.exec_module(srv_mod)
            srv_mod._ENTRY_PATH = str(logical)
            return srv_mod
    raise ImportError('dashboard_app package not found near ' + str(here))


if __name__ == '__main__':
    raise SystemExit(_load_dashboard_pkg().main())
