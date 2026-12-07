"""Notebook run selection must be explicit or unambiguous."""

import tempfile
import unittest
from pathlib import Path

from ml.models.market_risk.artifacts import resolve_run


class ArtifactResolutionTests(unittest.TestCase):
    def test_explicit_directory_requires_metrics(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with self.assertRaises(FileNotFoundError):
                resolve_run(path)
            (path / "metrics.json").write_text("{}", encoding="utf-8")
            self.assertEqual(resolve_run(path), path.resolve())


if __name__ == "__main__":
    unittest.main()
