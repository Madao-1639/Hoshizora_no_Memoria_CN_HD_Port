"""原生快照存储的无游戏文件回归测试。"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tool"))
from rewind_history import RewindHistory


class HistoryTest(unittest.TestCase):
    def test_wrap_and_branch(self):
        history = RewindHistory()
        earlier = history.capture(99, b"A"*4096+b"B")
        later = history.capture(0, b"A"*4096+b"C")
        self.assertEqual(len(history.blocks), 3)
        self.assertEqual(history.selected(0, 1), earlier)
        self.assertEqual(history.restore_bytes(earlier), b"A"*4096+b"B")
        history.load_completed(earlier)
        self.assertIsNone(history.restore_bytes(later))
        self.assertIsNone(history.selected(0, 0))
        replacement = history.capture(99, b"again")
        self.assertGreater(replacement, later)
        self.assertEqual(history.selected(99, 0), replacement)

    def test_budget_and_uncaptured_row(self):
        history = RewindHistory(200)
        older = history.capture(1, b"A"*60)
        newer = history.capture(2, b"B"*60)
        self.assertIsNone(history.restore_bytes(older))
        self.assertIsNone(history.selected(2, 1))
        history.clear_row(2)
        self.assertIsNone(history.selected(2, 0))
        self.assertEqual(history.restore_bytes(newer), b"B"*60)
        self.assertIsNone(history.capture(2, b"x"*201))


if __name__ == "__main__":
    unittest.main()
