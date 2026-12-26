import socket
import time
from pathlib import Path

HOST = '0.0.0.0'
PORT = 9876

s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind((HOST, PORT))
s.listen(16)
_log_dir = Path.home() / 'Desktop' / 'FPGA'
_log_dir.mkdir(parents=True, exist_ok=True)
sysout = open(_log_dir / 'time_server.log', 'a', buffering=1)
sysout.write('listening on %d at %s\n' % (PORT, time.strftime('%Y-%m-%d %H:%M:%S')))
while True:
    try:
        c, a = s.accept()
        c.sendall((str(int(time.time())) + '\n').encode())
        c.close()
        sysout.write('served %s -> %d\n' % (a[0], int(time.time())))
    except Exception as e:
        sysout.write('err %r\n' % (e,))

