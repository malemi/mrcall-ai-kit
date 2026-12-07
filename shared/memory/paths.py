"""Store root, project identity and client-store locations for the memory feature."""
import hashlib
import os
from pathlib import Path
import subprocess


def kit_home():
    return Path(os.environ.get('MRCALL_KIT_HOME', str(Path.home() / '.config/mrcall-ai-kit'))).absolute()


def store_root(env=None):
    env = os.environ if env is None else env
    explicit = env.get('MRCALL_KIT_MEMORY_HOME')
    if explicit:
        return Path(explicit).absolute()
    xdg = env.get('XDG_STATE_HOME')
    base = Path(xdg).absolute() if xdg else Path.home() / '.local/state'
    return base / 'mrcall-ai-kit' / 'memory'


def activation_flag_path():
    return kit_home() / 'memory.on'


def is_active():
    return activation_flag_path().exists()


def ensure_private_dir(path):
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def ensure_private_file_mode(path):
    os.chmod(path, 0o600)


def claude_config_dir(env=None):
    env = os.environ if env is None else env
    return Path(env.get('CLAUDE_CONFIG_DIR', str(Path.home() / '.claude'))).absolute()


def codex_home(env=None):
    env = os.environ if env is None else env
    return Path(env.get('CODEX_HOME', str(Path.home() / '.codex'))).absolute()


def opencode_data_dir(env=None):
    env = os.environ if env is None else env
    xdg = env.get('XDG_DATA_HOME')
    base = Path(xdg).absolute() if xdg else Path.home() / '.local/share'
    return base / 'opencode'


def project_root(start=None):
    """The project root of `start` (default: the current directory), or None outside a repository.

    A linked worktree belongs to the repository of its main worktree (design contract,
    "Vocabulary"): `--show-toplevel` alone would return the linked worktree's own directory, so
    when the absolute git dir (`--absolute-git-dir`, under `<main>/.git/worktrees/<name>`) differs
    from the common dir (`--git-common-dir`, always `<main>/.git`), the main worktree — the common
    dir's parent — is returned instead. A submodule has no such split (its git dir equals its
    common dir), so it keeps its own `--show-toplevel`.
    """
    start = Path.cwd() if start is None else Path(start)
    try:
        output = subprocess.run(['git', '-C', str(start), 'rev-parse', '--show-toplevel'],
                                 capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if output.returncode != 0:
        return None
    toplevel = str(Path(output.stdout.strip()).resolve())
    try:
        dirs = subprocess.run(['git', '-C', str(start), 'rev-parse', '--path-format=absolute',
                               '--absolute-git-dir', '--git-common-dir'],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return toplevel
    lines = dirs.stdout.splitlines() if dirs.returncode == 0 else []
    if len(lines) == 2:
        git_dir, common_dir = Path(lines[0]), Path(lines[1])
        if git_dir != common_dir and common_dir.name == '.git':
            return str(common_dir.parent.resolve())
    return toplevel


def project_slug(root):
    """A filesystem-safe, stable name for a project's database file."""
    digest = hashlib.sha256(str(root).encode()).hexdigest()[:16]
    tail = Path(root).name or 'root'
    safe = ''.join(char if char.isalnum() or char in '-_' else '-' for char in tail)[:40]
    return f'{safe}-{digest}'


def project_db_path(root, env=None, ensure=True):
    """The project's database path. `ensure=False` only computes the path, creating no directory
    — a check for whether a store already exists must never itself create one (a reading
    command or a hook with no store for the repository "answers that there is none and creates
    nothing")."""
    directory = store_root(env) / 'projects'
    if ensure:
        ensure_private_dir(directory)
    return directory / (project_slug(root) + '.sqlite')


def catalog_db_path(env=None, ensure=True):
    directory = store_root(env)
    if ensure:
        ensure_private_dir(directory)
    return directory / 'catalog.sqlite'
