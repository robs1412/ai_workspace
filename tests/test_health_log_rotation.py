import concurrent.futures
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import health_log_rotation as rotation


class RotationTests(unittest.TestCase):
    def test_concurrent_writers_preserve_every_record_across_rotation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'health.jsonl'
            def append(number):
                rotation.append_health_jsonl(path, {'number': number}, max_bytes=100)
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(append, range(100)))
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            archives = list((path.parent / 'archive' / 'size-rotation').glob('*.gz'))
            self.assertTrue(archives)
            for archive in archives:
                with gzip.open(archive, 'rt') as reader:
                    rows.extend(json.loads(line) for line in reader)
            self.assertEqual(sorted(row['number'] for row in rows), list(range(100)))

    def test_compression_failure_retains_old_data_and_accepts_new_record(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'health.jsonl'
            old = '{"old": true}\n'
            path.write_text(old)
            with patch.object(rotation, 'compress_verified', side_effect=OSError(28, 'disk full')):
                rotation.append_health_jsonl(path, {'new': True}, max_bytes=1)
            segments = list((path.parent / 'archive' / 'size-rotation').glob('*.jsonl'))
            self.assertEqual(len(segments), 1)
            self.assertEqual(segments[0].read_text(), old)
            self.assertEqual(json.loads(path.read_text()), {'new': True})


if __name__ == '__main__':
    unittest.main()
