"""Run with python -m unittest -v."""
import tempfile
import unittest
from pathlib import Path

import pdc_analytics as a


class AnalyticsTests(unittest.TestCase):
    def test_every_boundary(self):
        # Includes CRLF, UTF-8, a blank line, invalid bytes and no final newline.
        data = (b"2025-01-01T01:02:03Z\tc1\t/a\t200\t10\r\n"
                + "2025-01-01T01:02:04Z\tcafé\t/b\t500\t30\n".encode()
                + b"\ninvalid\xff\n2025-02-30T00:00:00Z\tc\t/a\t200\t1\n"
                + b"2025-01-01T01:02:05Z\tc1\t/a\t404\t20")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log.tsv"
            p.write_bytes(data)
            expected = a.summarize(data)
            self.assertEqual((expected["valid"], expected["malformed"]), (3, 3))
            for size in range(1, len(data) + 2):
                result = a.empty_summary()
                for task in a.ranges(str(p), size):
                    a.merge(result, a.summarize(a.read_range(task)))
                self.assertEqual(result, expected, size)

    def test_parallel_and_known_report(self):
        data = (b"2025-01-01T01:02:03Z\tc1\t/a\t200\t10\n"
                b"2025-01-01T01:02:04Z\tc2\t/b\t500\t30\n"
                b"2025-01-01T01:02:05Z\tc1\t/a\t404\t20\nBAD\n")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log.tsv"
            p.write_bytes(data)
            expected, _ = a.run(str(p), "serial", chunk=13)
            self.assertEqual(expected["top_pages"][0], {"page": "/a", "requests": 2})
            self.assertEqual(expected["hourly_errors"][0]["errors"], 2)
            self.assertEqual(expected["slowest_endpoints"][0]["page"], "/b")
            for mode, method in (("process", "map"), ("process", "imap"), ("thread", "imap")):
                result, _ = a.run(str(p), mode, 2, 13, method)
                self.assertEqual(result, expected)

    def test_empty_and_reproducible(self):
        with tempfile.TemporaryDirectory() as d:
            p, q = Path(d) / "a", Path(d) / "b"
            a.generate(str(p), 100, 334)
            a.generate(str(q), 100, 334)
            self.assertEqual(p.read_bytes(), q.read_bytes())
            p.write_bytes(b"")
            result, _ = a.run(str(p), "process", 2, 1)
            self.assertEqual(result["valid"], 0)
            self.assertEqual(result["malformed"], 0)


if __name__ == "__main__":
    unittest.main()
