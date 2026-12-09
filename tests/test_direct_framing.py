import io,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from engine import pes_frames, profiles

def pes(frame, length=True):
    n=3+len(frame)
    return b'\x00\x00\x01\xe0'+(n if length else 0).to_bytes(2,'big')+b'\x80\x00\x00'+frame

def ts(payload,start=True,pid=256):
    assert 0 < len(payload) <= 184
    header=bytes([0x47,((pid>>8)&0x1f)|(0x40 if start else 0),pid&255,0x10 if len(payload)==184 else 0x30])
    spare=184-len(payload)
    return header+(bytes([spare-1])+bytes(spare-1) if spare else b'')+payload

class DirectFramingTests(unittest.TestCase):
    def test_frame_does_not_require_following_start_code(self):
        frame=b'\x00\x00\x00\x01\x09'+bytes(370)
        data=pes(frame)
        parts=b''.join(ts(data[i:i+184],i==0) for i in range(0,len(data),184))
        s=io.BytesIO(parts+ts(pes(b'following frame')))
        stream=pes_frames(s)
        self.assertEqual(next(stream),frame)
        self.assertEqual(s.tell(),len(parts))
    def test_large_pes_with_unknown_size_waits_until_next_header(self):
        a=ts(pes(b'first',False))
        b=ts(pes(b'second'))
        self.assertEqual(list(pes_frames(io.BytesIO(a+b))),[b'first',b'second'])
    def test_bad_or_partial_packet_does_not_produce_payload(self):
        with self.assertRaises(ValueError):
            list(pes_frames(io.BytesIO(b'\x00'*188)))
        with self.assertRaises(ValueError):
            list(pes_frames(io.BytesIO(ts(pes(b'first'))[:-12])))
    def test_ignores_other_program_packets(self):
        self.assertEqual(list(pes_frames(io.BytesIO(ts(pes(b'other'),pid=257)+ts(pes(b'h264'))))),[b'h264'])
    def test_experimental_lead_reduces_delay_without_changing_the_other_presets(self):
        self.assertEqual(profiles['quick'][1],.050)
        self.assertLess(profiles['instant'][1],profiles['quick'][1])
