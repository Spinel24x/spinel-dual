import os, socket, threading, hashlib, base64, struct, json, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote
UUID='a3f8c2e1-9b4d-4e7a-8c1f-2d5b6a9e0f34'
PATH='/ws-a3f8'
PORT=int(os.environ.get('PORT','8080'))
UDP={'bound':False,'packets':0,'error':''}
def udp_probe():
    # Hysteria2 needs public UDP/QUIC ingress. Bind UDP on PORT as an attempt;
    # MoorHost documents only one HTTP PORT behind its TLS edge, no UDP ingress.
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        s.bind(('0.0.0.0',PORT)); UDP['bound']=True
        print(f'UDP probe bound on {PORT} (no public UDP ingress expected on MoorHost)',flush=True)
        while True:
            d,a=s.recvfrom(65535); UDP['packets']+=1
    except Exception as e:
        UDP['error']=str(e); print('UDP probe failed',e,flush=True)
def ws_send(conn,data,opcode=2):
    h=bytearray([0x80|opcode]); n=len(data)
    if n<126: h.append(n)
    elif n<65536: h.append(126); h+=struct.pack('>H',n)
    else: h.append(127); h+=struct.pack('>Q',n)
    conn.sendall(bytes(h)+data)
def read_exact(conn,n,buf):
    while len(buf)<n:
        d=conn.recv(65536)
        if not d: raise ConnectionError('closed')
        buf+=d
    return buf[:n],buf[n:]
class WS:
    def __init__(s,conn): s.c=conn; s.buf=b''; s.lock=threading.Lock()
    def recv_msg(s):
        payload=b''
        while True:
            hdr,s.buf=read_exact(s.c,2,s.buf); fin=hdr[0]&0x80; op=hdr[0]&0x0f; masked=hdr[1]&0x80; ln=hdr[1]&0x7f
            if ln==126:
                x,s.buf=read_exact(s.c,2,s.buf); ln=struct.unpack('>H',x)[0]
            elif ln==127:
                x,s.buf=read_exact(s.c,8,s.buf); ln=struct.unpack('>Q',x)[0]
            mask=b''
            if masked: mask,s.buf=read_exact(s.c,4,s.buf)
            data,s.buf=read_exact(s.c,ln,s.buf) if ln else (b'',s.buf)
            if masked: data=bytes(b^mask[i%4] for i,b in enumerate(data))
            if op==8: raise ConnectionError('ws close')
            if op==9:
                with s.lock: ws_send(s.c,data,10)
                continue
            if op in (1,2,0): payload+=data
            if fin: return payload
    def send(s,data):
        with s.lock: ws_send(s.c,data,2)
def handle_vless(conn):
    ws=WS(conn); data=ws.recv_msg()
    # VLESS: ver(1) uuid(16) addonlen(1) addon cmd(1) port(2) atyp(1) addr payload
    while len(data)<22: data+=ws.recv_msg()
    if data[0]!=0 or data[1:17]!=uuid.UUID(UUID).bytes: raise ValueError('bad vless auth')
    i=17; addon=data[i]; i+=1+addon; cmd=data[i]; i+=1
    port=struct.unpack('>H',data[i:i+2])[0]; i+=2; atyp=data[i]; i+=1
    if cmd!=1: raise ValueError('only tcp')
    if atyp==1: host=socket.inet_ntoa(data[i:i+4]); i+=4
    elif atyp==2:
        ln=data[i]; i+=1; host=data[i:i+ln].decode(); i+=ln
    elif atyp==3: host=socket.inet_ntop(socket.AF_INET6,data[i:i+16]); i+=16
    else: raise ValueError('bad atyp')
    payload=data[i:]
    remote=socket.create_connection((host,port),timeout=15); remote.settimeout(None)
    ws.send(b'\x00\x00')
    if payload: remote.sendall(payload)
    def r2w():
        try:
            while True:
                d=remote.recv(65536)
                if not d: break
                ws.send(d)
        except Exception: pass
        finally:
            try: conn.shutdown(socket.SHUT_RDWR)
            except Exception: pass
    threading.Thread(target=r2w,daemon=True).start()
    try:
        while True:
            d=ws.recv_msg()
            if d: remote.sendall(d)
    finally:
        try: remote.close()
        except Exception: pass
class H(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(s,*a): print(s.command,s.path,flush=True)
    def do_GET(s):
        host=s.headers.get('Host','localhost')
        if s.path.split('?')[0]==PATH and s.headers.get('Upgrade','').lower()=='websocket':
            key=s.headers.get('Sec-WebSocket-Key','')
            accept=base64.b64encode(hashlib.sha1((key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
            s.send_response(101); s.send_header('Upgrade','websocket'); s.send_header('Connection','Upgrade'); s.send_header('Sec-WebSocket-Accept',accept); s.end_headers()
            try: handle_vless(s.connection)
            except Exception as e: print('vless error',e,flush=True)
            s.close_connection=True; return
        vless=f"vless://{UUID}@{host}:443?encryption=none&security=tls&type=ws&host={host}&path={quote(PATH,safe='')}#spinel-dual-moorhost"
        hy2=f"hysteria2://{UUID}@{host}:443?insecure=1&sni={host}#spinel-dual-hy2-NOT-REACHABLE-no-udp"
        info={'status':'ok','service':'spinel-dual','port':PORT,'vless_ws':{'path':PATH,'uuid':UUID,'config':vless},'hysteria2':{'attempted':True,'udp_bound_locally':UDP['bound'],'udp_packets_seen':UDP['packets'],'udp_error':UDP['error'],'publicly_reachable':False,'reason':'MoorHost exposes one HTTP PORT behind TLS edge (websockets pass); no public UDP/QUIC ingress documented, so Hysteria2 cannot be reached externally here.','config_if_udp_existed':hy2}}
        if s.path.startswith('/health'):
            body=json.dumps(info,indent=2).encode(); ct='application/json'
        else:
            body=f"<html><head><title>spinel-dual</title></head><body><h1>spinel-dual OK</h1><p>VLESS-WS (working):</p><pre>{vless}</pre><p>Hysteria2: attempted UDP bind locally={UDP['bound']}, but NOT publicly reachable on MoorHost (single HTTP PORT/TLS edge, no UDP ingress).</p><pre>{hy2}</pre><p><a href='/health'>/health</a></p></body></html>".encode(); ct='text/html'
        s.send_response(200); s.send_header('Content-Type',ct); s.send_header('Content-Length',str(len(body))); s.end_headers(); s.wfile.write(body)
if __name__=='__main__':
    threading.Thread(target=udp_probe,daemon=True).start()
    print(f'spinel-dual listening on 0.0.0.0:{PORT} path={PATH}',flush=True)
    ThreadingHTTPServer(('0.0.0.0',PORT),H).serve_forever()
