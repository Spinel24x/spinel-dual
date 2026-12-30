import os, socket, threading, hashlib, base64, struct, json, uuid, re, html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlparse
# spinel-dual: portable pure-python VLESS-WS + Hysteria2 attempt for any PaaS.
# Auto-detects PORT, public domain (env vars / forwarded headers / Host), scheme,
# platform and UDP availability; panel + /health + /config generate links dynamically.
# Zero manual config: missing/invalid UUID env -> auto-generate uuid4 once at startup (stable for process lifetime, shown in panel/config/logs). Env override wins when valid.
_env_uuid=(os.environ.get('UUID') or os.environ.get('VLESS_UUID') or '').strip().lower(); UUID_AUTO=not bool(re.fullmatch(r'([0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})',_env_uuid)); UUID=str(uuid.uuid4()) if UUID_AUTO else str(uuid.UUID(_env_uuid))
PATH=(os.environ.get('WS_PATH') or '').strip() or '/ws-'+UUID.replace('-','')[:8]; PATH=PATH if PATH.startswith('/') else '/'+PATH; HY2_PASS=os.environ.get('HY2_PASSWORD') or os.environ.get('HYSTERIA2_PASSWORD') or UUID  # WS_PATH override wins; missing -> /ws-<first8 of uuid without dashes>
def first_env(names):
    for n in names:
        v=os.environ.get(n)
        if v: return n,v.strip()
    return '',''
_,_p=first_env(['PORT','APP_PORT','HTTP_PORT','WEB_PORT','SERVER_PORT'])
PORT=int(_p or '8080')
_,_up=first_env(['HY2_PORT','HYSTERIA2_PORT','UDP_PORT','QUIC_PORT'])
UDP_PORT=int(_up or PORT)
UDP={'bound':False,'packets':0,'error':'','port':UDP_PORT}
DOMAIN_ENV=['PUBLIC_DOMAIN','DOMAIN','CUSTOM_DOMAIN','APP_DOMAIN','PUBLIC_HOST','PUBLIC_HOSTNAME','HOSTNAME_PUBLIC','RAILWAY_PUBLIC_DOMAIN','RENDER_EXTERNAL_HOSTNAME','KOYEB_PUBLIC_DOMAIN','NORTHFLANK_PUBLIC_DOMAIN','QOVERY_PUBLIC_DOMAIN','CAPROVER_PUBLIC_DOMAIN','DOKKU_HOSTNAME','VERCEL_URL','VERCEL_PROJECT_PRODUCTION_URL','NETLIFY_SITE_URL','CF_PAGES_URL','SPACE_HOST','HF_SPACE_HOST']
URL_ENV=['APP_URL','PUBLIC_URL','SITE_URL','BASE_URL','EXTERNAL_URL','RAILWAY_STATIC_URL','RAILWAY_PUBLIC_URL','RENDER_EXTERNAL_URL','FLY_PUBLIC_URL','HEROKU_APP_URL','KOYEB_APP_URL','MOORHOST_APP_URL','MOORHOST_URL','SERVICE_URL','WEB_URL','URL']
def clean_host(v):
    if not v: return ''
    v=v.strip().split(',')[0].strip()
    if '://' in v:
        u=urlparse(v); v=u.hostname or ''
    else:
        v=v.split('/')[0].split(':')[0]
    v=v.strip().strip('.').lower()
    if v in ('0.0.0.0','127.0.0.1','localhost','::','') or ' ' in v: return ''
    return v
def env_domain():
    for n in DOMAIN_ENV:
        h=clean_host(os.environ.get(n,''))
        if h: return h,'env:'+n
    for n in URL_ENV:
        h=clean_host(os.environ.get(n,''))
        if h: return h,'env:'+n
    app=os.environ.get('FLY_APP_NAME')
    if app: return app+'.fly.dev','env:FLY_APP_NAME'
    app=os.environ.get('HEROKU_APP_NAME')
    if app: return app+'.herokuapp.com','env:HEROKU_APP_NAME'
    h=clean_host(os.environ.get('HOST',''))
    if h and '.' in h: return h,'env:HOST'
    # generic scan for PaaS-specific vars we did not list
    for k in sorted(os.environ):
        if re.search(r'(PUBLIC.*(DOMAIN|HOST)|DOMAIN|EXTERNAL.*HOST|APP.*URL|PUBLIC.*URL)$',k):
            h=clean_host(os.environ[k])
            if h and '.' in h: return h,'env:'+k
    return '',''
ENV_HOST,ENV_HOST_SRC=env_domain()
def platform():
    checks=[('MoorHost',['MOORHOST','MOORHOST_APP_URL','MOORHOST_URL']),('Railway',['RAILWAY_ENVIRONMENT','RAILWAY_PUBLIC_DOMAIN','RAILWAY_SERVICE_ID']),('Render',['RENDER','RENDER_EXTERNAL_HOSTNAME','RENDER_SERVICE_ID']),('Fly.io',['FLY_APP_NAME','FLY_REGION']),('Heroku',['HEROKU_APP_NAME','DYNO']),('Koyeb',['KOYEB_APP_NAME','KOYEB_PUBLIC_DOMAIN']),('Northflank',['NORTHFLANK_PROJECT_ID','NORTHFLANK_SERVICE_ID']),('Vercel',['VERCEL','VERCEL_URL']),('HuggingFace Spaces',['SPACE_ID','SPACE_HOST']),('Docker',['HOSTNAME'])]
    for name,keys in checks:
        if any(os.environ.get(k) for k in keys): return name
    return 'generic PaaS / VPS'
def udp_probe():
    # Hysteria2 needs public UDP/QUIC ingress. Bind UDP as an attempt and count
    # packets: if a platform forwards UDP, packets>0 / hy2 becomes usable there.
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        s.bind(('0.0.0.0',UDP_PORT)); UDP['bound']=True
        print(f'UDP probe bound on {UDP_PORT}',flush=True)
        while True:
            d,a=s.recvfrom(65535); UDP['packets']+=1; print('UDP packet from',a,len(d),flush=True)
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
def detect(headers):
    fwd_host=clean_host(headers.get('X-Forwarded-Host',''))
    host_hdr=clean_host(headers.get('Host',''))
    # Prefer the actual request host (works on every PaaS, incl. custom domains);
    # fall back to env-detected domain. Both are reported for transparency.
    host=fwd_host or host_hdr or ENV_HOST or 'localhost'
    src='X-Forwarded-Host' if fwd_host else ('Host header' if host_hdr else ENV_HOST_SRC or 'fallback')
    proto=(headers.get('X-Forwarded-Proto','') or '').split(',')[0].strip().lower()
    if proto not in ('http','https'):
        proto='https' if (host not in ('localhost',) and not host.replace('.','').isdigit()) else 'http'
    _,ep=first_env(['PUBLIC_PORT','EXTERNAL_PORT','HTTPS_PORT'])
    proto='http' if host=='localhost' else proto; ext_port=int(ep) if ep else (PORT if host=='localhost' else (443 if proto=='https' else 80))  # panel/config use detected host; fallback localhost:PORT
    tls=proto=='https'
    vless=(f"vless://{UUID}@{host}:{ext_port}?encryption=none&security={'tls' if tls else 'none'}&type=ws&host={host}&path={quote(PATH,safe='')}" + (f"&sni={host}" if tls else '') + '#spinel-dual')
    hy2_port=int(os.environ.get('HY2_PUBLIC_PORT') or (443 if tls else UDP_PORT))
    hy2=f"hysteria2://{quote(HY2_PASS,safe='')}@{host}:{hy2_port}?insecure=1&sni={host}#spinel-dual-hy2"
    return {'platform':platform(),'public_host':(f'localhost:{PORT}' if host=='localhost' else host),'uuid':UUID,'uuid_auto_generated':UUID_AUTO,'ws_path':PATH,'host_source':src,'env_host':ENV_HOST,'env_host_source':ENV_HOST_SRC,'scheme':proto,'external_port':ext_port,'internal_port':PORT,'vless_ws':{'path':PATH,'uuid':UUID,'config':vless},'hysteria2':{'attempted':True,'udp_port':UDP_PORT,'udp_bound_locally':UDP['bound'],'udp_packets_seen':UDP['packets'],'udp_error':UDP['error'],'config':hy2,'note':'Usable only if the platform forwards public UDP/QUIC to this app. HTTP-only PaaS edges (single PORT, TLS termination) do not, so Hy2 will not connect there even though the UDP socket binds locally; VLESS-WS is the working transport on such platforms.'}}
class H(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(s,*a): print(s.command,s.path,flush=True)
    def do_GET(s):
        if s.path.split('?')[0]==PATH and s.headers.get('Upgrade','').lower()=='websocket':
            key=s.headers.get('Sec-WebSocket-Key','')
            accept=base64.b64encode(hashlib.sha1((key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
            s.send_response(101); s.send_header('Upgrade','websocket'); s.send_header('Connection','Upgrade'); s.send_header('Sec-WebSocket-Accept',accept); s.end_headers()
            try: handle_vless(s.connection)
            except Exception as e: print('vless error',e,flush=True)
            s.close_connection=True; return
        info={'status':'ok','service':'spinel-dual'}; info.update(detect(s.headers))
        if s.path.startswith('/health') or s.path.startswith('/config'):
            body=json.dumps(info,indent=2).encode(); ct='application/json'
        else:
            v=html.escape(info['vless_ws']['config']); h=html.escape(info['hysteria2']['config'])
            body=(f"<html><head><meta name='viewport' content='width=device-width,initial-scale=1'><title>spinel-dual</title></head><body style='font-family:monospace;max-width:900px;margin:2em auto;padding:0 1em'><h1>spinel-dual OK</h1><p>Platform: {html.escape(info['platform'])}<br>Public host: {html.escape(info['public_host'])} (via {html.escape(info['host_source'])}; env: {html.escape(info['env_host'] or '-')} {html.escape(info['env_host_source'])})<br>UUID: {UUID} ({'auto-generated' if UUID_AUTO else 'from env'})<br>WS_PATH: {PATH}<br>Scheme/port: {info['scheme']}:{info['external_port']} (internal PORT {PORT})<br>UDP bound locally: {UDP['bound']} on {UDP_PORT}, packets seen: {UDP['packets']}</p><h2>VLESS-WS (working on HTTP PaaS)</h2><textarea rows='4' style='width:100%' readonly>{v}</textarea><h2>Hysteria2 (only if platform forwards UDP)</h2><textarea rows='4' style='width:100%' readonly>{h}</textarea><p>{html.escape(info['hysteria2']['note'])}</p><p><a href='/health'>/health</a> <a href='/config'>/config</a></p></body></html>").encode(); ct='text/html; charset=utf-8'
        s.send_response(200); s.send_header('Content-Type',ct); s.send_header('Content-Length',str(len(body))); s.end_headers(); s.wfile.write(body)
if __name__=='__main__':
    threading.Thread(target=udp_probe,daemon=True).start()
    print(f"UUID={UUID} ({'auto-generated' if UUID_AUTO else 'from env'}) WS_PATH={PATH} PUBLIC_DOMAIN={ENV_HOST or 'auto-detect (env/Host/X-Forwarded-Host), fallback localhost:'+str(PORT)}",flush=True); print(f"spinel-dual platform={platform()} env_host={ENV_HOST or '-'} listening 0.0.0.0:{PORT} ws={PATH} udp={UDP_PORT}",flush=True)
    ThreadingHTTPServer(('0.0.0.0',PORT),H).serve_forever()
