import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from progress import parse_progress


class ProgressTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(parse_progress('SKY_PROGRESS {"done":2,"total":18,"label":"done"}')["done"], 2)

    def test_invalid(self):
        for line in ('ordinary log', 'SKY_PROGRESS {}', 'SKY_PROGRESS {"done":19,"total":18,"label":"bad"}'):
            self.assertIsNone(parse_progress(line))
