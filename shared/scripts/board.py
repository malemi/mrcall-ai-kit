#!/usr/bin/env python3
"""Entry point for the PA²S client-agnostic shared local board."""
import importlib.util
from pathlib import Path
import sys

sys.dont_write_bytecode = True


def _load_board_pkg():
    here = Path(__file__).resolve()
    candidates = [
        here.parent / 'board_app' / '__init__.py',   # installed under $KIT_GLOBAL/
        here.parents[1] / 'board' / '__init__.py',   # repo checkout shared/scripts/board.py
    ]
    for init_file in candidates:
        if init_file.is_file():
            pkg_dir = init_file.parent
            if str(pkg_dir.parent) not in sys.path:
                sys.path.insert(0, str(pkg_dir.parent))
            spec = importlib.util.spec_from_file_location(
                'board_app', init_file, submodule_search_locations=[str(pkg_dir)]
            )
            module = importlib.util.module_from_spec(spec)
            sys.modules['board_app'] = module
            spec.loader.exec_module(module)
            cli_spec = importlib.util.spec_from_file_location('board_app.cli', pkg_dir / 'cli.py')
            cli_mod = importlib.util.module_from_spec(cli_spec)
            sys.modules['board_app.cli'] = cli_mod
            cli_spec.loader.exec_module(cli_mod)
            return cli_mod
    raise ImportError('board_app package not found near ' + str(here))


if __name__ == '__main__':
    raise SystemExit(_load_board_pkg().main())
