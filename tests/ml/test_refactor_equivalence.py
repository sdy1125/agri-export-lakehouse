"""Deterministic sampling and Metabase metadata after shared-helper extraction."""
import unittest

import numpy as np


class RefactorEquivalenceTests(unittest.TestCase):
    def test_subsamples_keep_exact_original_sequence(self):
        from ml.models.global_supply_archetypes.clustering import subsamples
        rng = np.random.default_rng(42)
        expected = [rng.choice(149, size=int(np.floor(.8 * 149)), replace=False)
                    for _ in range(200)]
        actual = list(subsamples(149))
        self.assertEqual(len(actual), 200)
        for old, new in zip(expected, actual):
            np.testing.assert_array_equal(old, new)

    def test_dashboard_wrapping_keeps_unicode_column_identity(self):
        from scripts.metabase_global_supply_archetypes import table_settings
        self.assertEqual(table_settings(['Mặt hàng', 'Quốc gia']), {
            'column_settings': {
                '["name","Mặt hàng"]': {'text_wrapping': True},
                '["name","Quốc gia"]': {'text_wrapping': True},
            }
        })
