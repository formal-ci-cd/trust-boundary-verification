"""一時ディレクトリだけで，分類・再実行・上書き拒否を確認する．"""
import json
import tempfile
import unittest
from pathlib import Path

from organize_outputs import VIEW, organize


class OutputViewTests(unittest.TestCase):
    def test_relative_links_cover_new_outputs_and_leave_originals_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workbook = root / 'oss100-compare-2026-12-01' / 'OSS200比較まとめ.xlsx'
            workbook.parent.mkdir()
            workbook.write_bytes(b'original workbook')
            extra = root / 'new-experiment'
            extra.mkdir()
            (extra / 'result.json').write_text('{"status":"unknown"}')
            original = workbook.read_bytes()
            with self.assertRaises(ValueError):
                organize(root, check=True)
            first = organize(root)
            self.assertEqual(first, organize(root))
            self.assertEqual(first, organize(root, check=True))
            self.assertEqual(workbook.read_bytes(), original)
            self.assertEqual((extra / 'result.json').read_text(), '{"status":"unknown"}')
            for row in first['links']:
                link = root / row['view']
                self.assertTrue(link.is_symlink())
                self.assertEqual(link.resolve(), (root / row['source']).resolve())
            self.assertTrue((root / VIEW / '05_未分類' / extra.name).is_symlink())

    def test_conflicting_file_fails_before_any_links_are_created(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('public-policy-2026-12-03', 'literal-output-2026-12-03'):
                (root / name).mkdir()
            group = root / VIEW / '01_最新結果'
            group.mkdir(parents=True)
            collision = group / '追加実装の検証（回収未完）'
            collision.write_text('user file')
            with self.assertRaises(ValueError):
                organize(root)
            self.assertEqual(collision.read_text(), 'user file')
            self.assertFalse((group / '公開条件200件の評価').exists())

    def test_external_directory_and_foreign_catalog_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as elsewhere:
            root = Path(directory)
            source = root / 'new-experiment'
            source.symlink_to(elsewhere, target_is_directory=True)
            with self.assertRaises(ValueError):
                organize(root)
            self.assertFalse((root / VIEW).exists())
            source.unlink()
            source.mkdir()
            view = root / VIEW
            view.mkdir()
            index = view / 'catalog.json'
            index.write_text(json.dumps({'generated_by': 'other tool'}))
            with self.assertRaises(ValueError):
                organize(root)
            self.assertEqual(json.loads(index.read_text())['generated_by'], 'other tool')
            self.assertFalse((view / '05_未分類').exists())

    def test_empty_root_with_redirected_view_or_broken_source_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as elsewhere:
            root = Path(directory)
            view = root / VIEW
            view.symlink_to(elsewhere, target_is_directory=True)
            with self.assertRaises(ValueError):
                organize(root)
            self.assertEqual(list(Path(elsewhere).iterdir()), [])
            view.unlink()
            (root / 'broken-link').symlink_to('missing-source')
            with self.assertRaises(ValueError):
                organize(root)
            self.assertFalse(view.exists())


if __name__ == '__main__':
    unittest.main()
