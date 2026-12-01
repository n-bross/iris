import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('iris', Path(__file__).parents[1] / 'iris.py')
iris = importlib.util.module_from_spec(spec)
spec.loader.exec_module(iris)


class IrisTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = iris.ROOT, iris.HOME
        base = Path(self.temp.name).resolve()  # macOS: /var -> /private/var
        iris.ROOT = base / 'repo'
        iris.HOME = base / 'home'
        (iris.ROOT / 'skills').mkdir(parents=True)
        iris.HOME.mkdir()

    def tearDown(self):
        iris.ROOT, iris.HOME = self.old
        self.temp.cleanup()

    def skill(self, parent, name='design', body='original'):
        path = parent / name
        path.mkdir(parents=True, exist_ok=True)
        (path / 'SKILL.md').write_text(f'---\nname: {name}\ndescription: Design\n---\n{body}')
        (path / 'resources').mkdir(exist_ok=True)
        (path / 'resources/template.html').write_text(body)
        return path

    def test_import_links_and_updates_support_files(self):
        agent = iris.HOME / '.claude/skills'
        source = self.skill(agent)
        iris.import_skills([agent])
        iris.link_skills()
        self.assertTrue(source.is_symlink())
        self.assertTrue((iris.HOME / '.agents/skills/design').is_symlink())
        (iris.ROOT / 'skills/design/resources/template.html').write_text('updated')
        self.assertEqual((source / 'resources/template.html').read_text(), 'updated')
        self.assertTrue(list((iris.HOME / '.local/state/iris/backups').rglob('SKILL.md')))
        iris.link_skills()  # Idempotent.
        iris.import_skills([agent])  # Do not reimport managed links.

    def test_import_collision_archives_alternative_idempotently(self):
        a = iris.HOME / 'a'
        b = iris.HOME / 'b'
        self.skill(a)
        self.skill(b, body='different')
        iris.import_skills([a, b])
        self.assertIn('original', (iris.ROOT / 'skills/design/SKILL.md').read_text())
        manifests = list((iris.ROOT / 'variants/design').rglob('SKILL.md'))
        self.assertEqual(len(manifests), 1)
        self.assertIn('different', manifests[0].read_text())
        self.assertEqual((manifests[0].parent / 'resources/template.html').read_text(), 'different')
        iris.import_skills([a, b])
        self.assertEqual(len(list((iris.ROOT / 'variants').rglob('SKILL.md'))), 1)

    def test_link_collision_preserves_existing_skill(self):
        self.skill(iris.ROOT / 'skills')
        local = self.skill(iris.HOME / '.claude/skills', body='local')
        conflicts = iris.link_skills()
        self.assertEqual(conflicts, [str(local)])
        self.assertFalse(local.is_symlink())
        self.assertIn('local', (local / 'SKILL.md').read_text())

    def test_synced_agent_variants_do_not_block_other_skills(self):
        shared = iris.HOME / '.agents/skills'
        claude = iris.HOME / '.claude/skills'
        self.skill(shared / 'synced/session', name='built-in-browser')
        self.skill(claude / 'synced/session', name='built-in-browser', body='agent tools')
        self.skill(claude, name='design')
        iris.import_skills([shared, claude])
        self.assertEqual(sorted(p.name for p in (iris.ROOT / 'skills').iterdir()), ['built-in-browser', 'design'])
        iris.link_skills()
        self.assertTrue((shared / 'design').is_symlink())

    def test_system_skills_excluded(self):
        source = iris.HOME / '.codex/skills'
        self.skill(source / '.system')
        self.skill(source, name='custom')
        iris.import_skills([source])
        self.assertEqual([p.name for p in (iris.ROOT / 'skills').iterdir()], ['custom'])

    def test_antigravity_global_paths_used_by_t3(self):
        self.skill(iris.ROOT / 'skills')
        (iris.HOME / '.gemini').mkdir()
        iris.link_skills()
        for directory in ['.gemini/config/skills', '.gemini/antigravity-cli/skills']:
            manifest = iris.HOME / directory / 'design/SKILL.md'
            self.assertTrue(manifest.is_file(), f'T3 Antigravity cannot discover {manifest}')
            self.assertEqual(manifest.resolve(), iris.ROOT / 'skills/design/SKILL.md')


    def test_import_rejects_symlinks_leaving_the_skill(self):
        agent = iris.HOME / '.claude/skills'
        secret = iris.HOME / 'secret.txt'
        secret.write_text('token')
        source = self.skill(agent)
        (source / 'resources/leak.txt').symlink_to(secret)
        self.skill(agent, name='other')
        iris.import_skills([agent])
        self.assertEqual([p.name for p in (iris.ROOT / 'skills').iterdir()], ['other'])

    def test_import_rejects_symlink_cycles_and_keeps_internal_links(self):
        agent = iris.HOME / '.claude/skills'
        source = self.skill(agent)
        (source / 'resources/alias.html').symlink_to('template.html')
        cyclic = self.skill(agent, name='cyclic')
        (cyclic / 'resources/loop').symlink_to('..', target_is_directory=True)
        iris.import_skills([agent])
        self.assertEqual([p.name for p in (iris.ROOT / 'skills').iterdir()], ['design'])
        copied = iris.ROOT / 'skills/design/resources/alias.html'
        self.assertFalse(copied.is_symlink())
        self.assertEqual(copied.read_text(), 'original')

    def test_executable_bit_counts_as_difference(self):
        a, b = iris.HOME / 'a', iris.HOME / 'b'
        self.skill(a)
        script = self.skill(b) / 'resources/template.html'
        script.chmod(0o755)
        iris.import_skills([a, b])
        variants = list((iris.ROOT / 'variants/design').iterdir())
        self.assertEqual(len(variants), 1)
        self.assertTrue(os.access(variants[0] / 'resources/template.html', os.X_OK))

    def test_failed_copy_leaves_no_partial_skill(self):
        agent = iris.HOME / '.claude/skills'
        self.skill(agent)
        original = iris.shutil.copy2

        def fail(src, dst):
            if Path(src).name == 'template.html':
                raise OSError('unreadable')
            return original(src, dst)

        iris.shutil.copy2 = fail
        try:
            with self.assertRaises(OSError):
                iris.import_skills([agent])
        finally:
            iris.shutil.copy2 = original
        self.assertEqual(list((iris.ROOT / 'skills').iterdir()), [])

    def test_systemd_quote_escapes_expansion(self):
        self.assertEqual(iris.systemd_quote('/a/${X}/%h "q"'), '"/a/$${X}/%%h \\"q\\""')

    def test_publish_refuses_unrelated_staged_changes(self):
        def git(*args):
            subprocess.run(['git', *args], cwd=iris.ROOT, check=True, capture_output=True)
        remote = iris.ROOT.parent / 'remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(remote)], check=True)
        git('init', '-q', '-b', 'main')
        git('config', 'user.email', 't@example.com')
        git('config', 'user.name', 't')
        self.skill(iris.ROOT / 'skills')
        git('add', '.')
        git('commit', '-qm', 'init')
        git('remote', 'add', 'origin', str(remote))
        git('push', '-qu', 'origin', 'main')
        (iris.ROOT / 'notes.txt').write_text('private')
        git('add', 'notes.txt')
        self.skill(iris.ROOT / 'skills', name='new')
        with self.assertRaisesRegex(RuntimeError, 'notes.txt'):
            iris.publish()
        git('restore', '--staged', 'notes.txt')
        iris.publish()
        pushed = subprocess.run(['git', '--git-dir', str(remote), 'ls-tree', '-r', '--name-only', 'main'],
                                check=True, capture_output=True, text=True).stdout.split()
        self.assertIn('skills/new/SKILL.md', pushed)
        self.assertNotIn('notes.txt', pushed)


if __name__ == '__main__':
    unittest.main()
