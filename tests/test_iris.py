import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('iris', Path(__file__).parents[1] / 'iris.py')
iris = importlib.util.module_from_spec(spec)
spec.loader.exec_module(iris)


class IrisTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = iris.ROOT, iris.HOME
        iris.ROOT = Path(self.temp.name) / 'repo'
        iris.HOME = Path(self.temp.name) / 'home'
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

    def test_import_collision_preserves_library(self):
        a = iris.HOME / 'a'
        b = iris.HOME / 'b'
        self.skill(a)
        self.skill(b, body='different')
        with self.assertRaises(RuntimeError):
            iris.import_skills([a, b])
        self.assertEqual(list((iris.ROOT / 'skills').iterdir()), [])

    def test_link_collision_preserves_existing_skill(self):
        self.skill(iris.ROOT / 'skills')
        local = self.skill(iris.HOME / '.claude/skills', body='local')
        with self.assertRaises(RuntimeError):
            iris.link_skills()
        self.assertFalse(local.is_symlink())
        self.assertIn('local', (local / 'SKILL.md').read_text())

    def test_system_skills_excluded(self):
        source = iris.HOME / '.codex/skills'
        self.skill(source / '.system')
        self.skill(source, name='custom')
        iris.import_skills([source])
        self.assertEqual([p.name for p in (iris.ROOT / 'skills').iterdir()], ['custom'])


if __name__ == '__main__':
    unittest.main()
