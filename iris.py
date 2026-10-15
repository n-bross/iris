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


def same(a, b):
    """Compare the complete trees, including support files."""
    aa = {p.relative_to(a): p for p in a.rglob('*') if p.is_file()}
    bb = {p.relative_to(b): p for p in b.rglob('*') if p.is_file()}
    return aa.keys() == bb.keys() and all(
        filecmp.cmp(aa[k], bb[k], shallow=False) for k in aa)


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
            if previous is not None and not same(source, previous):
                digest = hashlib.sha256()
                for path in sorted(source.rglob('*')):
                    if path.is_file():
                        data = path.read_bytes()
                        digest.update(str(path.relative_to(source)).encode() + b'\0')
                        digest.update(str(len(data)).encode() + b'\0' + data)
                variant = ROOT / 'variants' / name / digest.hexdigest()
                variants[variant] = source
                print(f'Keeping shared {name}; preserving alternative from {source} in {variant.relative_to(ROOT)}')
                continue
            pending[name] = source
    # Scan before writing; all alternatives are kept outside the active library.
    for dest, source in variants.items():
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, dest, symlinks=False)
    for name, source in pending.items():
        dest = ROOT / 'skills' / name
        if not dest.exists():
            shutil.copytree(source, dest, symlinks=False)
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
            if not (source / 'SKILL.md').is_file():
                continue
            dest = directory / source.name
            if dest.is_symlink() and dest.resolve() == source:
                continue
            if dest.exists() or dest.is_symlink():
                if dest.is_dir() and not dest.is_symlink() and same(dest, source):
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
    run('git', 'add', '--', *tracked)
    changed = subprocess.run(['git', 'diff', '--cached', '--quiet'], cwd=ROOT).returncode
    if changed:
        run('git', 'commit', '-m', 'feat: update shared skill library')
    run('git', 'pull', '--rebase')
    run('git', 'push')
    link_skills()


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
        # Quote arguments for systemd; escape literal percent specifiers.
        quoted = ' '.join('"' + v.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"' for v in command)
        (target / 'iris.service').write_text('[Unit]\nDescription=Iris skill sync\n[Service]\nType=oneshot\nExecStart=' + quoted + '\n')
        (target / 'iris.timer').write_text('[Unit]\nDescription=Sync Iris skills every 15 minutes\n[Timer]\nOnStartupSec=1min\nOnUnitActiveSec=15min\nPersistent=true\n[Install]\nWantedBy=timers.target\n')
        run('systemctl', '--user', 'daemon-reload')
        run('systemctl', '--user', 'enable', '--now', 'iris.timer')
    else:
        raise RuntimeError('Automatic scheduling supports macOS and Linux.')
    print('Automatic sync installed: every 15 minutes while this computer is running.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['import', 'link', 'sync', 'publish', 'auto'])
    parser.add_argument('paths', nargs='*', type=Path)
    args = parser.parse_args()
    # OS releases the lock after a crash; concurrent sync/import never overlap.
    with (ROOT / '.iris.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.command == 'import':
            paths = args.paths or [HOME / '.agents/skills'] + [HOME / d for d in AGENTS.values()]
            import_skills([p.expanduser().resolve() for p in paths if p.expanduser().is_dir()])
        else:
            globals()[{'link': 'link_skills'}.get(args.command, args.command)]()


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(f'Iris: {exc}', file=sys.stderr)
        sys.exit(1)
