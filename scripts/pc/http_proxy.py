import socket
import threading
import urllib.parse
import time
from pathlib import Path

BIND = '10.4.2.2'
PORT = 3128
_LOG_DIR = Path.home() / 'Desktop' / 'FPGA'
_LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG = str(_LOG_DIR / 'proxy.log')
lock = threading.Lock()


def log(msg):
    with lock:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write('%s %s\n' % (time.strftime('%H:%M:%S'), msg))


def handle(conn):
    try:
        conn.settimeout(60)
        data = b''
        while b'\r\n\r\n' not in data:
            chunk = conn.recv(8192)
            if not chunk:
                return
            data += chunk
            if len(data) > 64 * 1024:
                return
        head, _, rest = data.partition(b'\r\n\r\n')
        lines = head.decode('latin1').split('\r\n')
        parts = lines[0].split(' ')
        if len(parts) < 3:
            return
        method, url, ver = parts[0], parts[1], parts[2]
        headers = lines[1:]

        if not url.lower().startswith('http://'):
            conn.sendall(b'HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n')
            return

        u = urllib.parse.urlsplit(url)
        host = u.hostname
        port = u.port or 80
        path = u.path or '/'
        if u.query:
            path += '?' + u.query

        out = ['%s %s %s' % (method, path, ver)]
        for h in headers:
            low = h.lower()
            if low.startswith('proxy-') or low.startswith('connection:') or low.startswith('keep-alive:'):
                continue
            out.append(h)
        out.append('Connection: close')
        req = ('\r\n'.join(out)).encode('latin1') + b'\r\n\r\n' + rest

        s = socket.create_connection((host, port), timeout=30)
        s.sendall(req)
        total = 0
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            conn.sendall(chunk)
            total += len(chunk)
        s.close()
        log('%s %s%s -> %d bytes OK' % (method, host, path, total))
    except Exception as e:
        log('ERR %r' % (e,))
        try:
            conn.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n')
        except Exception:
            pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind((BIND, PORT))
srv.listen(64)
log('proxy listening on %s:%d' % (BIND, PORT))
while True:
    try:
        c, a = srv.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()
    except Exception as e:
        log('accept err %r' % (e,))

