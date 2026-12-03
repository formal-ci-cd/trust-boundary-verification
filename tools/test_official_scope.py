"""仕様表の完成フラグだけでは，分類漏れが通らないことを確認します．"""
import json
from pathlib import Path
import unittest

from check_official_scope import validate

ROOT = Path(__file__).resolve().parents[1]


class OfficialScopeTests(unittest.TestCase):
    def setUp(self):
        self.document = json.loads((ROOT / 'docs/official-feature-review.json').read_text())

    def test_catalog_is_consistent(self):
        self.assertEqual(validate(self.document, ROOT)['primary_inputs'], 294)

    def test_input_without_effect_is_rejected(self):
        action = self.document['action_metadata'][0]
        action['input_effects'].pop(next(iter(action['inputs'])))
        with self.assertRaisesRegex(ValueError, '入力と効果'):
            validate(self.document, ROOT)

    def test_abstraction_without_reason_is_rejected(self):
        effect = next(effect for action in self.document['action_metadata']
                      for effect in action['input_effects'].values()
                      if effect['handling'] == 'conditional-abstraction')
        effect['reason'] = ''
        with self.assertRaisesRegex(ValueError, '理由がありません'):
            validate(self.document, ROOT)

    def test_unknown_compatibility_effect_is_rejected(self):
        profile = self.document['compatibility_profiles'][0]
        profile['input_effect_refs'][next(iter(profile['inputs']))] = 'missing/effect'
        with self.assertRaisesRegex(ValueError, '効果参照が不明'):
            validate(self.document, ROOT)

    def test_unsupported_without_reason_is_rejected(self):
        effect = self.document['action_metadata'][0]['input_effects']['path']
        effect['implementation']['reason'] = ''
        with self.assertRaisesRegex(ValueError, '対応限界の理由'):
            validate(self.document, ROOT)


if __name__ == '__main__':
    unittest.main()
