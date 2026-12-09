import io, struct, sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from engine import private_host, select_display, require_accepted, allowed, packet, Reject, dns_airplay, timing_request

class EngineTests(unittest.TestCase):
    def test_local_ipv4_only(self):
        self.assertEqual(private_host(' 192.168.1.2 '),'192.168.1.2')
        for bad in ['8.8.8.8','100.64.0.2','127.0.0.1','apple.tv','192.168.1.2:7000']:
            with self.assertRaises(Reject): private_host(bad)
    def test_extend_has_no_primary_fallback(self):
        p=(True,0,0,1920,1080,'DISPLAY1')
        s=(False,-1280,0,1280,720,'DISPLAY2')
        self.assertEqual(select_display([s,p],'extend'),s)
        self.assertEqual(select_display([s,p],'mirror'),p)
        for displays in ([p],[p,s,s]):
            with self.assertRaises(Reject): select_display(displays,'extend')
    def test_missing_or_denied_response_is_never_accepted(self):
        for raw in [b'', b'HTTP/1.1 401 Unauthorized\r\n\r\n',b'HTTP/1.1 200 OK\r\n',b'RTSP/1.0 200 OK\r\n\r\n']:
            with self.assertRaises((Reject,EOFError)): require_accepted(io.BytesIO(raw).read)
        require_accepted(io.BytesIO(b'HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n').read)
    def test_security_flags_fail_closed(self):
        for info in [{'flags':'0x80'}, {'flags':512}, {'pw':True}, {'passwordRequired':True}, {}, {'flags':0,'model':'AppleTV3,1'}]:
            with self.assertRaises(Reject): allowed({'model':'AppleTV2,1','flags':0,**info} if info else info)
        allowed({'model':'AppleTV2,1','flags':0})
    def test_dns_txt_parsing_and_truncated_data(self):
        chunks=[b'flags=0x44',b'deviceid=00:11:22:33:44:55',b'model=AppleTV2,1']
        fields=b''.join(bytes([len(c)])+c for c in chunks)
        name=b'\x02TV\x08_airplay\x04_tcp\x05local\x00'
        data=struct.pack('!6H',0,0x8400,0,1,0,0)+name+struct.pack('!HHIH',16,1,120,len(fields))+fields
        self.assertEqual(dns_airplay(data)[0]['flags'],'0x44')
        with self.assertRaises(ValueError): dns_airplay(data[:-1])
    def test_pin_and_restricted_access_fail_closed(self):
        for item in [{'flags':'0x8'}, {'flags':'0x44','acl':'1'}, {'flags':'0x44','act':'2'}, {'flags':'0x44','sf':'0x80'}]:
            with self.assertRaises(Reject): allowed({'model':'AppleTV2,1',**item})
    def test_clock_confirmation_must_come_from_receiver(self):
        host='192.168.1.2'; ping=b'\x23'+bytes(47)
        self.assertTrue(timing_request(host,ping,(host,7011)))
        self.assertFalse(timing_request(host,ping,(host,7010)))
        self.assertFalse(timing_request(host,ping,('192.168.1.3',7011)))
        self.assertFalse(timing_request(host,ping[:-1],(host,7011)))
    def test_packet_layout(self):
        frame=packet(0,b'abc',32,1280,720)
        self.assertEqual(len(frame),131)
        self.assertEqual(frame[:4],b'\x03\x00\x00\x00')
        self.assertEqual(frame[-3:],b'abc')
