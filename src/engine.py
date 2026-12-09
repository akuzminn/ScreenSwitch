"""Windows Apple TV 2 video sender, derived from the ScreenSwitch pilot."""
import argparse
import contextlib
import ctypes
import io
import ipaddress
import itertools
import plistlib
import queue
import re
import secrets
import select
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

WIDTH, HEIGHT = 1280, 720
class Reject(ValueError): pass

def private_host(value):
    try: address=ipaddress.IPv4Address(value.strip())
    except ValueError: raise Reject('Enter the local IPv4 address from Apple TV network settings.') from None
    if not any(address in ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise Reject('Only private home-network IPv4 addresses are allowed.')
    return str(address)

def select_display(layout, mode):
    if mode == 'extend':
        choices=[r for r in layout if not r[0]]
        if len(layout)!=2 or len(choices)!=1:
            raise Reject('Extend requires exactly two Windows displays. Check Settings > System > Display.')
    elif mode == 'mirror':
        choices=[r for r in layout if r[0]]
    else: raise Reject('Unknown display mode.')
    if len(choices)!=1: raise Reject('Cannot identify the screen to share.')
    return choices[0]

def packet(kind, data, ntp, width, height):
    h=bytearray(128)
    struct.pack_into('<IHHQ',h,0,len(data),kind,0x1e if kind==2 else 6,ntp)
    if kind in (0,1):
        struct.pack_into('<ff',h,16,width,height)
        struct.pack_into('<ff',h,40,width,height)
    if kind == 1: struct.pack_into('<ff',h,56,width,height)
    return bytes(h)+data

def truthy(value):
    return value is not None and str(value).lower() not in ('0','false','')

def allowed(info):
    if not isinstance(info,dict) or info.get('model') != 'AppleTV2,1':
        raise Reject('The receiver did not identify itself as Apple TV 2 (A1378).')
    values=[info[k] for k in ('statusFlags','flags','sf') if k in info]
    flags=0
    try:
        if not values: raise ValueError()
        for value in values:
            if isinstance(value,int) and not isinstance(value,bool): n=value
            elif isinstance(value,str): n=int(value,0)
            else: raise ValueError()
            if n<0: raise ValueError()
            flags|=n
    except ValueError:
        raise Reject('Cannot verify the receiver access policy. No video sent.') from None
    if flags & (0x8 | 0x80 | 0x200) or any(truthy(info.get(k)) for k in ('passwordRequired','pw','acl','act')):
        raise Reject('The receiver requires authentication or restricted access. No video sent.')

def dns_airplay(data):
    """Read bounded TXT data in a DNS reply for an AirPlay service instance."""
    service = (b'_airplay',b'_tcp',b'local')
    def name_at(pos):
        visited=set()
        labels=[]
        end=None
        while True:
            if pos>=len(data) or pos in visited or len(visited)>=128: raise ValueError('Invalid DNS name')
            visited.add(pos)
            size=data[pos]
            pos+=1
            if size==0: return tuple(labels),pos if end is None else end
            if size&192==192:
                if pos>=len(data): raise ValueError('Truncated DNS pointer')
                if end is None: end=pos+1
                pos=((size&63)<<8)|data[pos]
            else:
                if size>63 or pos+size>len(data): raise ValueError('Truncated DNS label')
                labels.append(data[pos:pos+size].lower())
                pos+=size
    if len(data)<12: raise ValueError('Truncated DNS header')
    _,flags,qd,ans,ns,ar=struct.unpack_from('!6H',data)
    if not flags&0x8000 or flags&0x020f or qd+ans+ns+ar>128: raise ValueError('Unexpected DNS reply')
    p=12
    for _ in range(qd):
        _,p=name_at(p)
        p+=4
    found=[]
    for _ in range(ans+ns+ar):
        name,p=name_at(p)
        if p+10>len(data): raise ValueError('Truncated resource header')
        kind,cls,ttl,size=struct.unpack_from('!HHIH',data,p)
        p+=10
        end=p+size
        if end>len(data): raise ValueError('Truncated resource data')
        if kind==16 and cls&0x7fff==1 and ttl and name[1:]==service:
            keys={}
            while p<end:
                size=data[p]
                p+=1
                if p+size>end: raise ValueError('Truncated TXT field')
                key,sep,val=data[p:p+size].partition(b'=')
                p+=size
                if not sep: continue
                key=key.decode('ascii').lower()
                if key in keys: raise ValueError('Ambiguous TXT data')
                keys[key]=val.decode('ascii',errors='replace')
            found.append(keys)
        p=end
    return found

def receiver_policy(host, info):
    if not isinstance(info,dict) or info.get('model')!='AppleTV2,1':
        raise Reject('The receiver did not identify itself as Apple TV 2 (A1378).')
    # This generation can announce different IDs for Wi-Fi, Ethernet and
    # mirroring. Ask only the chosen address, match source and model, and
    # deny if any matching records report that access is restricted.
    query=bytes.fromhex('000000000001000000000000')+b'\x08_airplay\x04_tcp\x05local\x00'+struct.pack('!HH',12,0x8001)
    until=time.monotonic()+1.4
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.sendto(query,(host,5353))
        while time.monotonic()<until:
            sock.settimeout(max(.01,until-time.monotonic()))
            try: data,src=sock.recvfrom(8192)
            except TimeoutError: break
            if src!=(host,5353): continue
            try: services=dns_airplay(data)
            except ValueError: continue
            matching=[txt for txt in services if txt.get('model')==info['model']]
            if not matching: continue
            if any(k in info for k in ('flags','statusFlags','sf')): allowed(info)
            if info.get('passwordRequired') or truthy(info.get('pw')): raise Reject('Receiver authentication required.')
            for txt in matching: allowed({**info,**txt})
            return
    raise Reject('Could not verify AirPlay access settings over local mDNS. No video sent.')

def require_accepted(read):
    raw=bytearray()
    until=time.monotonic()+3
    while not (raw.endswith(b'\r\n\r\n') or raw.endswith(b'\n\n')):
        if len(raw)>=8192 or time.monotonic()>until:
            raise Reject('The receiver did not confirm the stream.')
        part=read(1)
        if not part: raise EOFError('Receiver closed the setup connection.')
        raw.extend(part)
    if not re.match(rb'^HTTP/1\.[01] 2\d\d(?:[ \r\n])',raw):
        raise Reject('The receiver refused the stream. No video sent.')

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None
def caps(host, port, path):
    req=urllib.request.Request(f'http://{host}:{port}/{path}')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open(req,timeout=4) as f:
        raw=f.read(32769)
    if len(raw)>32768: raise ValueError('Oversize capabilities')
    return plistlib.loads(raw)


def windows_monitors():
    from ctypes import wintypes as wt
    u=ctypes.windll.user32
    try: u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError,OSError): u.SetProcessDPIAware()
    class MI(ctypes.Structure):
        _fields_=[('size',wt.DWORD),('rect',wt.RECT),('work',wt.RECT),('flags',wt.DWORD),('name',wt.WCHAR*32)]
    u.GetMonitorInfoW.argtypes=[wt.HANDLE,ctypes.POINTER(MI)]
    cbtype=ctypes.WINFUNCTYPE(wt.BOOL,wt.HANDLE,wt.HDC,ctypes.POINTER(wt.RECT),wt.LPARAM)
    u.EnumDisplayMonitors.argtypes=[wt.HDC,ctypes.POINTER(wt.RECT),cbtype,wt.LPARAM]
    def monitors():
        result=[]
        @cbtype
        def cb(handle,dc,rect,param):
            info=MI()
            info.size=ctypes.sizeof(info)
            if u.GetMonitorInfoW(handle,ctypes.byref(info)):
                r=info.rect
                result.append((bool(info.flags&1),r.left,r.top,r.right-r.left,r.bottom-r.top,info.name))
            return True
        if not u.EnumDisplayMonitors(None,None,cb,0): raise OSError('Display enumeration failed')
        return sorted(result, key=lambda m:m[-1])
    return monitors


profiles={
    'smooth':(30,.085,2200,23,'bicubic'),
    'quick':(30,.050,1650,24,'fast_bilinear'),
    'instant':(30,.032,1650,24,'fast_bilinear'),
    'stable':(20,.12,1600,23,'bicubic'),
    'quality':(30,.090,2500,21,'bicubic'),
}

def video_filter(mode, scaler):
    prefix=f'scale=1280:720:flags={scaler}'
    if mode=='fit':
        return prefix+':force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1'
    if mode=='fill':
        return prefix+':force_original_aspect_ratio=increase:force_divisible_by=2,crop=1280:720,setsar=1'
    if mode=='stretch':
        return prefix+',setsar=1'
    raise Reject('Unknown screen fit mode.')

def pace(deadline, last_sent, now, period):
    if now-deadline>period:
        return now,True
    return max(deadline,last_sent+.8*period),False

def calibration_input(fps_arg):
    colors=('red','lime','cyan','yellow')
    corner=((0,0),(1216,0),(0,656),(1216,656))
    boxes=','.join(f'drawbox=x={x}:y={y}:w=64:h=64:color={col}:t=fill' for (x,y),col in zip(corner,colors))
    outer='drawbox=x=0:y=0:w=1280:h=720:color=white:t=6'
    inner='drawbox=x=32:y=18:w=1216:h=684:color=gray:t=3'
    center='drawbox=x=600:y=320:w=80:h=80:color=white:t=3'
    return ['-re','-f','lavfi','-i',f'color=c=0x292E3B:s=1280x720:r={fps_arg},{boxes},{outer},{inner},{center}']


class LatestFrame:
    """A mailbox for independent raw frames. Replacing one cannot break H.264."""
    def __init__(self):
        self._ready=threading.Condition()
        self._frame=None
        self._closed=False
        self.overwrites=0

    def put(self,frame):
        with self._ready:
            if self._closed: return
            if self._frame is not None: self.overwrites+=1
            self._frame=frame
            self._ready.notify()

    def take(self,timeout):
        with self._ready:
            self._ready.wait_for(lambda: self._closed or self._frame is not None,timeout)
            frame=self._frame
            self._frame=None
            return frame

    def close(self):
        with self._ready:
            self._closed=True
            self._ready.notify_all()

    @property
    def closed(self):
        with self._ready:
            return self._closed

def read_raw_frame(stream,size):
    data=stream.read(size)
    return data if len(data)==size else None

def packet_queue_size(quick):
    return 1 if quick else 6

@contextlib.contextmanager
def encoder_process(input_args,base,source,video,encode,out,fps,quick):
    quiet=dict(stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    with contextlib.ExitStack() as stack:
        cap=None
        if quick:
            cap=stack.enter_context(subprocess.Popen(
                base+source+['-an','-vf',video,'-pix_fmt','yuv420p','-fps_mode','passthrough','-flush_packets','1','-f','rawvideo','pipe:1'],
                stdout=subprocess.PIPE,**quiet))
            stack.callback(lambda: cap.kill() if cap.poll() is None else None)
            input_args=['-f','rawvideo','-pixel_format','yuv420p','-video_size',f'{WIDTH}x{HEIGHT}','-framerate',str(fps),'-i','pipe:0']
        proc=stack.enter_context(subprocess.Popen(
            base+input_args+encode+out,stdin=subprocess.PIPE if quick else None,stdout=subprocess.PIPE,**quiet))
        mailbox=None
        threads=[]
        try:
            if quick:
                mailbox=LatestFrame()
                def collect():
                    try:
                        while not mailbox.closed:
                            frame=read_raw_frame(cap.stdout,WIDTH*HEIGHT*3//2)
                            if frame is None: break
                            mailbox.put((time.monotonic(),frame))
                    except OSError: pass
                    finally: mailbox.close()
                def feed():
                    # Discard stale raw frames before encoding, never encoded frames.
                    try:
                        while True:
                            pair=mailbox.take(.1)
                            if pair is None:
                                if mailbox.closed: break
                                continue
                            ts,frame=pair
                            if time.monotonic()-ts<=.12:
                                proc.stdin.write(frame)
                                proc.stdin.flush()
                    except (BrokenPipeError,OSError): pass
                    finally:
                        try: proc.stdin.close()
                        except OSError: pass
                for f in (collect,feed):
                    t=threading.Thread(target=f,daemon=True)
                    threads.append(t);t.start()
            yield proc
        finally:
            if mailbox is not None: mailbox.close()
            for child in (proc,cap):
                if child is not None and child.poll() is None:
                    try: child.kill()
                    except OSError: pass
            for t in threads: t.join(timeout=1)
            if mailbox is not None:
                print(f'Raw frames replaced before encoding: {mailbox.overwrites}.',flush=True)


def pes_frames(stream,pid=256):
    """Yield Annex B access units from a local FFmpeg MPEG-TS pipe.

    The muxer writes a PES per video frame and includes its length when it
    fits. Larger PES packets legally use zero length; only those need to
    wait for the start of the following unit.
    """
    packet_size=188
    data=bytearray()
    expected=None
    active=False
    def payload(buf):
        if len(buf)<9 or buf[:3]!=b'\x00\x00\x01' or not 0xe0<=buf[3]<=0xef:
            raise ValueError('Invalid video PES')
        offset=9+buf[8]
        if offset>=len(buf): raise ValueError('Missing video PES payload')
        return bytes(buf[offset:])
    while True:
        packet=stream.read(packet_size)
        if not packet:
            if active and data:
                if expected is None and len(data)>=9: yield payload(data)
                else: raise ValueError('Truncated video PES')
            return
        if len(packet)!=packet_size or packet[0]!=0x47: raise ValueError('Invalid local MPEG-TS packet')
        if (((packet[1]&0x1f)<<8)|packet[2])!=pid: continue
        if packet[1]&0x80 or packet[3]&0xc0: raise ValueError('Corrupt local video packet')
        mode=(packet[3]>>4)&3
        if mode not in (1,3): continue
        offset=4 if mode==1 else 5+packet[4]
        if offset>=packet_size: raise ValueError('Invalid local MPEG-TS payload')
        if packet[1]&0x40:
            if active and data:
                if expected is not None or len(data)<9: raise ValueError('Truncated video PES')
                yield payload(data)
            data.clear()
            expected=None
            active=True
        if not active: continue
        data.extend(packet[offset:])
        if len(data)>1024*1024: raise ValueError('Oversize video PES')
        if expected is None and len(data)>=6:
            length=(data[4]<<8)|data[5]
            if length: expected=length+6
        if expected is not None and len(data)>=expected:
            frame=payload(data[:expected])
            active=False
            data.clear()
            yield frame

def frames_from(enc,monitors,layout,display,fps,bitrate,cancel,fit='fit',scaler='bicubic',crf=23,quick=False,direct=False):
    _,x,y,width,height,_=display
    if not (320<=width<=7680 and 240<=height<=4320): raise Reject('Display size unsupported.')
    fps_arg=str(fps)
    base=[str(enc),'-nostdin','-loglevel','error']
    if display[-1]=='SYNTHETIC':
        source=['-re','-f','lavfi','-i',f'color=c=black:s=1280x720:r={fps_arg}']
    elif display[-1]=='CALIBRATION':
        source=calibration_input(fps_arg)
    else:
        source=['-f','gdigrab','-framerate',fps_arg,'-draw_mouse','1','-offset_x',str(x),'-offset_y',str(y),
                '-video_size',f'{width}x{height}','-i','desktop']
    video=video_filter(fit,scaler)
    input_args=source+['-an','-vf',video]
    encode=['-an','-c:v','libx264','-crf',str(crf),'-threads','2',
            '-preset','ultrafast' if quick else 'superfast','-tune','zerolatency','-profile:v','main','-level:v','3.1',
            '-pix_fmt','yuv420p','-g',str(fps),'-bf','0','-x264-params','aud=1:repeat-headers=1:scenecut=0:cabac=1',
            '-maxrate',f'{bitrate}k','-bufsize','300k' if quick else '700k']
    out=['-flush_packets','1','-muxdelay','0','-muxpreload','0','-omit_video_pes_length','0','-streamid','0:256','-f','mpegts','pipe:1'] if direct else ['-flush_packets','1','-f','h264','pipe:1']
    q=queue.Queue(packet_queue_size(quick))
    stop=threading.Event()
    with encoder_process(input_args,base,source,video,encode,out,fps,quick) as proc:
        def emit(x):
            while not stop.is_set():
                try: q.put(x,timeout=.15); return True
                except queue.Full: pass
            return False
        def pump():
            pat=re.compile(rb'\x00\x00(?:\x00)?\x01\x09')
            buf=b''
            try:
                if direct:
                    for frame in pes_frames(proc.stdout):
                        if not emit(frame): break
                    return
                while not stop.is_set():
                    chunk=proc.stdout.read1(16384)
                    if not chunk:
                        if buf: emit(buf)
                        break
                    buf+=chunk
                    matches=list(pat.finditer(buf))
                    if len(matches)>1:
                        offsets=[m.start() for m in matches]
                        for a,b in zip(offsets,offsets[1:]):
                            if not emit(buf[a:b]): return
                        buf=buf[offsets[-1]:]
                    if len(buf)>1024*1024: raise ValueError('Access unit too large')
            except Exception as e: emit(e)
            finally: emit(None)
        t=threading.Thread(target=pump,daemon=True)
        t.start()
        config=None
        try:
            until=time.monotonic()+6
            while not cancel.is_set():
                if monitors()!=layout: raise Reject('Display layout changed. Sharing stopped.')
                try: raw=q.get(timeout=.2)
                except queue.Empty:
                    if time.monotonic()>until: raise Reject('FFmpeg is not producing video. Check the encoder and display.')
                    continue
                until=time.monotonic()+5
                if raw is None: raise Reject('FFmpeg capture stopped unexpectedly.')
                if isinstance(raw,Exception): raise raw
                nals=[n for n in re.split(rb'\x00\x00(?:\x00)?\x01',raw) if n]
                sps=next((n for n in nals if n[0]&31==7),None)
                pps=next((n for n in nals if n[0]&31==8),None)
                if sps and pps:
                    config=bytes([1,*sps[1:4],255,225])+struct.pack('!H',len(sps))+sps+b'\x01'+struct.pack('!H',len(pps))+pps
                if not config: continue
                if any(1<=n[0]&31<=5 for n in nals):
                    yield config,b''.join(struct.pack('!I',len(n))+n for n in nals if n[0]&31 not in (7,8))
        finally:
            stop.set()
            if proc.poll() is None: proc.kill()
            t.join(timeout=2)


def timing_request(host,packet,address):
    return address==(host,7011) and len(packet)==48 and packet[0] in (0x1b,0x23)

def run(args,cancel):
    host=private_host(args.host)
    receiver_policy(host,caps(host,7000,'server-info'))
    capability=caps(host,7100,'stream.xml')
    if not isinstance(capability,dict) or (capability.get('width'),capability.get('height'))!=(WIDTH,HEIGHT):
        raise Reject('The receiver did not offer the supported 720p mode.')
    if args.check:
        print('Apple TV 2 found; 720p supported. No capture started.',flush=True)
        return
    enc=Path(args.encoder)
    if not enc.is_file(): raise Reject('Select ffmpeg.exe first.')
    monitors=windows_monitors()
    layout=monitors()
    calibration=args.calibrate
    display=(True,0,0,WIDTH,HEIGHT,'CALIBRATION') if calibration else select_display(layout,args.mode)
    _,x,y,w,h,name=display
    print(f'Source: {name} ({w}x{h} at {x},{y}); output: {WIDTH}x{HEIGHT}; fit: {args.fit}; profile: {args.preset}; overscan flag: {capability.get("overscanned","unknown")}',flush=True)
    receiver_policy(host,caps(host,7000,'server-info'))
    # Use the sender MAC, as in the tested pilot, for legacy receiver compatibility.
    import uuid
    device=uuid.getnode()
    fps,lead,bitrate,crf,scaler=profiles[args.preset]
    direct=args.preset=='instant'
    quick=args.preset in ('quick','instant')
    payload=plistlib.dumps(dict(deviceID=device,sessionID=secrets.randbelow(2**31),
        version=str(capability.get('version','')),latencyMs=int(lead*1000),fpsInfo=[],timestampInfo=[]),
        fmt=plistlib.FMT_BINARY)
    req=(f'POST /stream HTTP/1.1\r\nHost: {host}:7100\r\n'
         f'Content-Type: application/x-apple-binary-plist\r\nContent-Length: {len(payload)}\r\n'
         f'X-Apple-Device-ID: 0x{device:012x}\r\nUser-Agent: ScreenSwitch/0.3.1\r\nConnection: keep-alive\r\n\r\n').encode('ascii')
    with socket.create_connection((host,7100),timeout=3) as sock, socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as udp:
        if cancel.is_set(): return
        sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        if quick:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_SNDBUF,32*1024)
            sock.settimeout(.5)
        udp.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        udp.bind((sock.getsockname()[0],7010))
        udp.setblocking(False)
        start=time.monotonic()
        count=timing=resyncs=0
        max_late=0.
        def stamp(): return int((time.monotonic()-start)*2**32)
        ctl_pending=b''
        ctl_done=False
        def control_reply():
            nonlocal ctl_pending,ctl_done
            raw=sock.recv(1024)
            if not raw: raise Reject('Apple TV ended the stream.')
            if ctl_done: return False
            ctl_pending+=raw
            if len(ctl_pending)>8192: raise Reject('Unexpected response from Apple TV.')
            if b'\r\n\r\n' in ctl_pending or b'\n\n' in ctl_pending:
                require_accepted(io.BytesIO(ctl_pending).read)
                ctl_done=True
                return True
            if b'\n' in ctl_pending and not re.match(rb'^HTTP/1\.[01] 2\d\d(?:[ \r\n])',ctl_pending.splitlines()[0]+b' '):
                raise Reject('Apple TV refused the stream.')
            return False
        def service_io():
            nonlocal timing
            ready,_,_=select.select([udp,sock],[],[],0)
            positive=sock in ready and control_reply()
            if udp in ready:
                q,src=udp.recvfrom(512)
                if timing_request(host,q,src):
                    rx=stamp()
                    hdr=bytes([(q[0]&0x38)|4,1,2,232])+bytes(8)+b'AIRP'+bytes(8)
                    udp.sendto(hdr+q[40:48]+struct.pack('!QQ',rx,stamp()),src)
                    timing+=1
                    positive=True
            return positive
        def push_frame(data,pts):
            try:
                sock.sendall(packet(0,data,int((pts+lead)*2**32),WIDTH,HEIGHT))
            except TimeoutError:
                raise Reject('The receiver or network is not reading video fast enough. Try Smooth or wired Ethernet.') from None
        placeholder=(True,0,0,WIDTH,HEIGHT,'SYNTHETIC')
        with contextlib.closing(frames_from(enc,monitors,layout,placeholder,fps,bitrate,cancel)) as warmup:
            first=next(warmup,None)
            if not first or cancel.is_set(): return
            config,_=first
            sock.sendall(req+payload+packet(1,config,stamp(),WIDTH,HEIGHT))
            until=time.monotonic()+4
            # This receiver does not return HTTP 200 for a normal legacy
            # session. Send only generated black frames until it begins
            # exchanging clock packets. Explicit refusal always aborts.
            for i,(_,frame) in enumerate(itertools.chain((first,),warmup)):
                if cancel.is_set(): return
                if service_io(): break
                if time.monotonic()>until:
                    raise Reject('No confirmed Apple TV session. Only a black test pattern was sent.')
                if i%fps==0: sock.sendall(packet(2,b'',0,WIDTH,HEIGHT))
                push_frame(frame,time.monotonic()-start)
            else: return
        if cancel.is_set(): return
        # Recheck advertised access settings before sending any desktop pixels.
        receiver_policy(host,caps(host,7000,'server-info'))
        with contextlib.closing(frames_from(enc,monitors,layout,display,fps,bitrate,cancel,args.fit,scaler,crf,quick,direct)) as frames:
            first=next(frames,None)
            if not first or cancel.is_set(): return
            config,_=first
            service_io()
            sock.sendall(packet(1,config,stamp(),WIDTH,HEIGHT))
            label='Test pattern only' if calibration else 'No audio or recording'
            print(f'Connected: 720p / {fps} fps. {label}.',flush=True)
            media_start=time.monotonic()
            period=1/fps
            deadline=media_start
            last_sent=deadline-period
            try:
                for i,(c,f) in enumerate(itertools.chain((first,),frames)):
                    if cancel.is_set() or (calibration and time.monotonic()-media_start>=20): break
                    if c!=config: raise Reject('Video format changed. Restart the stream.')
                    if not calibration and monitors()!=layout: raise Reject('Display layout changed. Sharing stopped.')
                    service_io()
                    if i%fps==0: sock.sendall(packet(2,b'',0,WIDTH,HEIGHT))
                    now=time.monotonic()
                    max_late=max(max_late,now-deadline)
                    target,reset=pace(deadline,last_sent,now,period)
                    if reset: resyncs+=1
                    if cancel.wait(max(0,target-time.monotonic())): break
                    if not calibration and monitors()!=layout: raise Reject('Display layout changed. Sharing stopped.')
                    last_sent=time.monotonic()
                    push_frame(f,max(target,last_sent)-start)
                    count+=1
                    deadline=target+period
            finally:
                print(f'Frames: {count}; clock replies: {timing}; resyncs: {resyncs}; max sender lateness: {max_late*1000:.1f} ms.',flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--host',required=True)
    parser.add_argument('--encoder',default='')
    parser.add_argument('--mode',choices=('extend','mirror'),default='extend')
    parser.add_argument('--preset',choices=tuple(profiles),default='smooth')
    parser.add_argument('--fit',choices=('fit','fill','stretch'),default='fit')
    kind=parser.add_mutually_exclusive_group()
    kind.add_argument('--check',action='store_true')
    kind.add_argument('--calibrate',action='store_true')
    args=parser.parse_args()
    cancel=threading.Event()
    def listen():
        if sys.stdin is not None:
            try: sys.stdin.buffer.raw.read(1)
            except (AttributeError,OSError): return
            cancel.set()
    if not args.check: threading.Thread(target=listen,daemon=True).start()
    try: run(args,cancel)
    except Reject as err: print(f'Error: {err}',flush=True); return 2
    except (OSError,ValueError,EOFError,plistlib.InvalidFileException):
        if cancel.is_set(): return 0
        print('Error: connection, receiver response, or capture failed. Check network and Apple TV settings.',flush=True)
        return 2
    return 0

if __name__=='__main__': raise SystemExit(main())

