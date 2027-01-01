"""R7 migration checks on small tables, independent of the four models."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.verify_research import compare_history, compare_table


class HistoricalResults(unittest.TestCase):
    original = b"case,quantity,log_file\nA,12,hot/a/moves.jsonl\nB,14,hot/b/moves.jsonl\n"

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "trades.csv"
        self.current = self.original.replace(b"hot/", b"compiled/")

    def test_only_cobweb_directory_may_change(self):
        self.path.write_bytes(self.current.replace(b"\n", b"\r\n"))
        compare_table(self.path, self.original, cobweb=True)
        with self.assertRaisesRegex(ValueError, "log_file"):
            compare_table(self.path, self.original)
        self.path.write_bytes(self.current.replace(b"a/moves", b"b/moves"))
        with self.assertRaisesRegex(ValueError, "log_file"):
            compare_table(self.path, self.original, cobweb=True)

    def test_missing_extra_reordered_and_changed_rows(self):
        header, a, b = self.current.splitlines(keepends=True)
        for data in (header + a, self.current + b, header + b + a, header + a + a):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.path.write_bytes(data)
                compare_table(self.path, self.original, cobweb=True)
        self.path.write_bytes(self.current.replace(b",14,", b",15,"))
        with self.assertRaisesRegex(ValueError, "2 .*quantity.*14.*15"):
            compare_table(self.path, self.original, cobweb=True)

    def test_published_paths_must_already_be_compiled(self):
        self.path.write_bytes(self.current)
        root = self.path.parent
        published = root / "research/cobweb/data/trades.csv"
        published.parent.mkdir(parents=True)
        with patch("tools.verify_research.subprocess.check_output", return_value=self.original):
            published.write_bytes(self.original)
            with self.assertRaisesRegex(ValueError, "log_file"):
                compare_history("cobweb", root, published=root)
            published.write_bytes(self.current)
            compare_history("cobweb", root, published=root)
