import io
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from engine import LatestFrame, read_raw_frame, profiles, packet_queue_size

class LowDelayTests(unittest.TestCase):
    def test_backlog_keeps_only_latest_unencoded_frame(self):
        box=LatestFrame()
        for stamp in range(7): box.put((stamp,bytes([stamp])))
        self.assertEqual(box.take(.01),(6,b'\x06'))
        self.assertEqual(box.overwrites,6)
        self.assertIsNone(box.take(.01))
    def test_short_read_never_emits_a_partial_frame(self):
        source=io.BytesIO(b'abcdefg')
        self.assertEqual(read_raw_frame(source,4),b'abcd')
        self.assertIsNone(read_raw_frame(source,4))
    def test_low_delay_never_has_a_large_encoded_queue(self):
        self.assertEqual(packet_queue_size(True),1)
        self.assertEqual(packet_queue_size(False),6)
        self.assertEqual(profiles['quick'][0],30)
        self.assertLess(profiles['quick'][1],profiles['smooth'][1])
        self.assertLessEqual(profiles['quick'][2],profiles['smooth'][2])
