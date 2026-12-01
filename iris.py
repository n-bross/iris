#!/usr/bin/env python3
"""Iris: a shared skill library for local agents on macOS and Linux."""
import argparse
import filecmp
import fcntl
import hashlib
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
from datetime import datetime

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
AGENTS = {
    'codex': '.codex/skills', 'claude': '.claude/skills',
    'hermes': '.hermes/skills', 'cursor': '.cursor/skills',
    'gemini': '.gemini/skills', 'copilot': '.copilot/skills',
    'opencode': '.config/opencode/skills',
    'antigravity': '.gemini/config/skills',
    'antigravity-cli': '.gemini/antigravity-cli/skills',
}


def run(*args, **kwargs):
    return subprocess.run(args, cwd=ROOT, check=True, text=True, **kwargs)


def tree(root):
    """Map relative path -> file for a skill, following only links inside it.

    Links leaving the skill, dangling links and directory cycles raise
    RuntimeError, so nothing outside a skill is compared, copied or published.
    """
    base = root.resolve()
    files = {}

    def walk(directory, rel, seen):
        for entry in sorted(directory.iterdir()):
            target = entry.resolve()
            if entry.is_symlink() and (not target.is_relative_to(base) or not target.exists()):
                raise RuntimeError(f'Unsafe symlink {entry} -> {target}')
            if entry.is_dir():
                if target in seen:
                    raise RuntimeError(f'Symlink cycle at {entry}')
                walk(entry, rel / entry.name, seen | {target})
            elif entry.is_file():
                files[rel / entry.name] = entry

    walk(root, Path(), {base})
    return files


def executable(path):
    return bool(path.stat().st_mode & stat.S_IXUSR)


def same(a, b):
    """Compare the complete trees, including support files and executable bits."""
    aa, bb = tree(a), tree(b)
    return aa.keys() == bb.keys() and all(
        executable(aa[k]) == executable(bb[k]) and filecmp.cmp(aa[k], bb[k], shallow=False)
        for k in aa)


def copy_skill(source, dest):
    """Copy into a temporary sibling and rename, so failures leave no partial skill."""
    files = tree(source)
    tmp = dest.parent / f'.{dest.name}.tmp-{os.getpid()}'
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        for rel, path in files.items():
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, tmp / rel)
        tmp.rename(dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def skills_at(directory):
    for manifest in sorted(directory.rglob('SKILL.md')):
        rel = manifest.relative_to(directory)
        if any(p.startswith('.') or p in ('node_modules', '__pycache__') for p in rel.parts):
            continue
        # A symlink managed by Iris is already in the library.
        if manifest.resolve().is_relative_to(ROOT / 'skills'):
            continue
        data = manifest.read_text()
        front = data.split('---', 2)
        match = re.search(r'^name:\s*[\'"]?([a-zA-Z0-9_-]+)[\'"]?\s*$', front[1], re.M) if len(front) == 3 else None
        if not match:
            raise RuntimeError(f'Invalid skill name/frontmatter: {manifest}')
        yield match[1], manifest.parent


def import_skills(paths):
    pending = {}
    variants = {}
    for directory in paths:
        for name, source in skills_at(directory):
            dest = ROOT / 'skills' / name
            previous = pending.get(name, dest if dest.exists() else None)
            try:
                files = tree(source)
                differs = previous is not None and not same(source, previous)
            except (RuntimeError, OSError) as exc:
                print(f'Iris: Skipping {source}: {exc}', file=sys.stderr)
                continue
            if differs:
                known = ROOT / 'variants' / name
                if known.is_dir() and any(v.is_dir() and same(source, v) for v in known.iterdir()):
                    continue
                digest = hashlib.sha256()
                for rel, path in sorted(files.items()):
                    data = path.read_bytes()
                    digest.update(str(rel).encode() + b'\0')
                    digest.update(str(len(data)).encode() + b'\0' + data)
                    if executable(path):
                        digest.update(b'+x\0')
                variant = ROOT / 'variants' / name / digest.hexdigest()
                variants[variant] = source
                print(f'Keeping shared {name}; preserving alternative from {source} in {variant.relative_to(ROOT)}')
                continue
            pending[name] = source
    # Scan before writing; all alternatives are kept outside the active library.
    for dest, source in variants.items():
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            copy_skill(source, dest)
    for name, source in pending.items():
        dest = ROOT / 'skills' / name
        if not dest.exists():
            copy_skill(source, dest)
            print(f'Imported {name} from {source}')
    print(f'Checked {len(pending)} skills.')


def link_skills():
    destinations = [HOME / '.agents/skills']
    destinations += [HOME / d for name, d in AGENTS.items()
                     if (HOME / ('.gemini' if name.startswith('antigravity') else str(Path(d).parent))).exists()]
    conflicts = []
    for directory in destinations:
        directory.mkdir(parents=True, exist_ok=True)
        for source in sorted((ROOT / 'skills').iterdir()):
            if source.name.startswith('.') or not (source / 'SKILL.md').is_file():
                continue
            dest = directory / source.name
            if dest.is_symlink() and dest.resolve() == source:
                continue
            if dest.exists() or dest.is_symlink():
                try:
                    identical = dest.is_dir() and not dest.is_symlink() and same(dest, source)
                except (RuntimeError, OSError):
                    identical = False
                if identical:
                    backup = HOME / '.local/state/iris/backups' / datetime.now().strftime('%Y%m%d-%H%M%S-%f') / directory.relative_to(HOME)
                    backup.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(dest), backup / dest.name)
                else:
                    conflicts.append(str(dest))
                    continue
            dest.symlink_to(source, target_is_directory=True)
            print(f'Linked {dest}')
    if conflicts:
        print('Iris: Existing different local skills preserved (not linked):\n' + '\n'.join(conflicts), file=sys.stderr)
    return conflicts


def sync():
    if run('git', 'status', '--porcelain', stdout=subprocess.PIPE).stdout.strip():
        raise RuntimeError('Local changes present. Run publish before syncing.')
    run('git', 'pull', '--ff-only')
    link_skills()


def publish():
    tracked = ['skills'] + (['variants'] if (ROOT / 'variants').exists() else [])
    # Never commit or push changes the user staged elsewhere in the checkout.
    staged = run('git', 'diff', '--cached', '--name-only', '--', '.',
                 *(f':(exclude){t}' for t in tracked), stdout=subprocess.PIPE).stdout.split()
    if staged:
        raise RuntimeError('Staged changes outside the library: ' + ', '.join(staged))
    run('git', 'add', '--', *tracked)
    changed = subprocess.run(['git', 'diff', '--cached', '--quiet', '--', *tracked], cwd=ROOT).returncode
    if changed:
        run('git', 'commit', '-m', 'feat: update shared skill library', '--', *tracked)
    run('git', 'pull', '--rebase')
    run('git', 'push')
    link_skills()


def systemd_quote(value):
    """Quote one ExecStart argument; escape specifiers and variable expansion."""
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%').replace('$', '$$') + '"'


def auto():
    python = str(Path(sys.executable).resolve())
    command = [python, str(ROOT / 'iris.py'), 'sync']
    logs = HOME / '.local/state/iris'
    logs.mkdir(parents=True, exist_ok=True)
    if sys.platform == 'darwin':
        target = HOME / 'Library/LaunchAgents/dev.n-bross.iris.plist'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(plistlib.dumps({
            'Label': 'dev.n-bross.iris', 'ProgramArguments': command,
            'StartInterval': 900, 'RunAtLoad': True,
            'StandardOutPath': str(logs / 'sync.log'),
            'StandardErrorPath': str(logs / 'error.log'),
        }))
        domain = f'gui/{os.getuid()}'
        subprocess.run(['launchctl', 'bootout', domain, str(target)], capture_output=True)
        run('launchctl', 'bootstrap', domain, str(target))
    elif sys.platform.startswith('linux'):
        # Remote shells may omit this although the user's manager is running.
        runtime = Path('/run/user') / str(os.getuid())
        if 'XDG_RUNTIME_DIR' not in os.environ and (runtime / 'bus').exists():
            os.environ['XDG_RUNTIME_DIR'] = str(runtime)
        target = HOME / '.config/systemd/user'
        target.mkdir(parents=True, exist_ok=True)
        quoted = ' '.join(systemd_quote(v) for v in command)
        (target / 'iris.service').write_text('[Unit]\nDescription=Iris skill sync\n[Service]\nType=oneshot\nExecStart=' + quoted + '\n')
        (target / 'iris.timer').write_text('[Unit]\nDescription=Sync Iris skills every 15 minutes\n[Timer]\nOnStartupSec=1min\nOnUnitActiveSec=15min\nPersistent=true\n[Install]\nWantedBy=timers.target\n')
        run('systemctl', '--user', 'daemon-reload')
        run('systemctl', '--user', 'enable', '--now', 'iris.timer')
    else:
        raise RuntimeError('Automatic scheduling supports macOS and Linux.')
    print('Automatic sync installed: every 15 minutes while this computer is running.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['import', 'link', 'sync', 'publish', 'auto', 'setup'])
    parser.add_argument('paths', nargs='*', type=Path)
    args = parser.parse_args()
    paths = args.paths or [HOME / '.agents/skills'] + [HOME / d for d in AGENTS.values()]
    paths = [p.expanduser().resolve() for p in paths if p.expanduser().is_dir()]
    # OS releases the lock after a crash; concurrent sync/import never overlap.
    with (ROOT / '.iris.lock').open('w') as lock:
        # Setup waits for a running timer sync and then keeps the lock throughout.
        fcntl.flock(lock, fcntl.LOCK_EX | (0 if args.command == 'setup' else fcntl.LOCK_NB))
        if args.command == 'import':
            import_skills(paths)
        elif args.command == 'setup':
            run('git', 'pull', '--ff-only')
            import_skills(paths)
            publish()
            auto()
        else:
            globals()[{'link': 'link_skills'}.get(args.command, args.command)]()


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(f'Iris: {exc}', file=sys.stderr)
        sys.exit(1)
