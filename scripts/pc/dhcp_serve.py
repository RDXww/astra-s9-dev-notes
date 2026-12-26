import socket
import struct
import datetime
import os
import re
import sys

# ---- 最小可用 DHCP 服务器：给直连的 Astra S9 板子分配 10.4.2.50 ----
IFACE_IP   = '10.4.2.2'
OFFER_IP   = '10.4.2.50'
NETMASK    = '255.255.255.0'
ROUTER     = '10.4.2.2'
DNS        = '10.4.2.2'
LEASE      = 86400
LOG        = os.path.join(os.environ.get('TEMP', '.'), 'dhcp_server.log')

# 本机各网卡 MAC：看到这些一律忽略，防止误应答本机自己的 DHCP 续租。
# 不再内置任何真实 MAC：默认空集合。如需忽略本机网卡，用环境变量
# DHCP_LOCAL_MACS（逗号分隔；冒号/横杠/点分/无分隔符写法都接受，如
# 02:00:00:00:00:01,02-00-00-00-00-02,0200.0000.0003），或在脚本同目录
# 放置未跟踪文件 dhcp_local_macs.txt（每行一个 MAC，# 开头为注释）。
def norm_mac(s):
    """把任意常见书写形式的 MAC 归一化为小写冒号形式。

    接受冒号、横杠、Cisco 点分或无分隔符写法，例如：
      02:00:00:00:00:01 / 02-00-00-00-00-01 /
      0200.0000.0001 / 020000000001
    去掉非十六进制字符后必须正好是 12 位，否则抛 ValueError。
    """
    h = re.sub(r'[^0-9a-fA-F]', '', str(s)).lower()
    if len(h) != 12:
        raise ValueError('invalid MAC (need 12 hex digits): %r' % (s,))
    return ':'.join(h[i:i + 2] for i in range(0, 12, 2))


def _add_mac(macs, raw, source):
    raw = (raw or '').strip()
    if not raw or raw.startswith('#'):
        return
    try:
        macs.add(norm_mac(raw))
    except ValueError as e:
        print('WARN: skip %s MAC entry: %s' % (source, e), file=sys.stderr)


def _load_local_macs():
    macs = set()
    env_macs = os.environ.get('DHCP_LOCAL_MACS', '')
    for item in env_macs.split(','):
        _add_mac(macs, item, 'DHCP_LOCAL_MACS')
    extra = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         'dhcp_local_macs.txt')
    try:
        with open(extra, encoding='utf-8') as f:
            for lineno, line in enumerate(f, 1):
                _add_mac(macs, line,
                         '%s:%d' % (os.path.basename(extra), lineno))
    except FileNotFoundError:
        pass
    return macs


LOCAL_MACS = _load_local_macs()

MAGIC = b'\x63\x82\x53\x63'


def log(msg):
    line = '%s %s' % (datetime.datetime.now().strftime('%H:%M:%S'), msg)
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def opt(code, data):
    return bytes([code, len(data)]) + data


def parse(pkt):
    if len(pkt) < 240:
        return None
    (op, htype, hlen, hops, xid, secs, flags,
     ciaddr, yiaddr, siaddr, giaddr, chaddr) = struct.unpack('!BBBBIHH4s4s4s4s16s', pkt[:44])
    if pkt[236:240] != MAGIC:
        return None
    i, opts = 240, {}
    while i < len(pkt):
        code = pkt[i]
        if code == 255:
            break
        if code == 0:
            i += 1
            continue
        ln = pkt[i + 1]
        opts[code] = pkt[i + 2:i + 2 + ln]
        i += 2 + ln
    return dict(op=op, xid=xid, flags=flags, ciaddr=ciaddr,
                chaddr=chaddr, opts=opts)


def mac_str(b):
    return ':'.join('%02x' % x for x in b[:6])


def build_reply(xid, chaddr, msgtype, flags):
    yi = socket.inet_aton(OFFER_IP)
    si = socket.inet_aton(IFACE_IP)
    pkt = struct.pack('!BBBBIHH4s4s4s4s16s',
                      2, 1, 6, 0, xid, 0,
                      flags | 0x8000,
                      b'\x00' * 4, yi, si, b'\x00' * 4, chaddr)
    pkt += b'\x00' * 64 + b'\x00' * 128 + MAGIC
    pkt += opt(53, bytes([msgtype]))
    pkt += opt(54, si)
    pkt += opt(51, struct.pack('!I', LEASE))
    pkt += opt(1, socket.inet_aton(NETMASK))
    pkt += opt(3, socket.inet_aton(ROUTER))
    pkt += opt(6, socket.inet_aton(DNS))
    pkt += opt(28, socket.inet_aton(OFFER_IP))
    pkt += b'\xff'
    return pkt


def main():
    import time
    log('=== DHCP server starting, offer=%s, pc=%s ===' % (OFFER_IP, IFACE_IP))
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    # 网线未插时 10.4.2.2 不参与绑定(OSError 10049)，插上后链路 Up 才能绑，故循环重试
    while True:
        try:
            s.bind((IFACE_IP, 67))
            break
        except OSError as e:
            log('bind waiting for %s:67 ... (%s)' % (IFACE_IP, e))
            time.sleep(2)
    log('bound %s:67 OK, ready' % IFACE_IP)
    s.settimeout(2.0)
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    out.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    while True:
        try:
            out.bind((IFACE_IP, 0))
            break
        except OSError:
            time.sleep(1)
    last_hb = 0
    while True:
        try:
            data, addr = s.recvfrom(2048)
        except socket.timeout:
            if time.time() - last_hb > 30:
                log('heartbeat: listening, no dhcp packet yet')
                last_hb = time.time()
            continue
        p = parse(data)
        if not p:
            log('unknown packet from %s len=%d' % (addr, len(data)))
            continue
        mac = norm_mac(mac_str(p['chaddr']))
        if mac in LOCAL_MACS:
            continue  # 本机自己的网卡在续租，绝不回应，避免干扰 WLAN
        mt = p['opts'].get(53, b'\x00')[0]
        name = {1: 'DISCOVER', 3: 'REQUEST', 4: 'DECLINE', 7: 'RELEASE', 8: 'INFORM'}.get(mt, str(mt))
        log('RX %s from %s mac=%s len=%d' % (name, addr, mac_str(p['chaddr']), len(data)))
        if mt == 1:
            out.sendto(build_reply(p['xid'], p['chaddr'], 2, p['flags']), ('255.255.255.255', 68))
            log('TX OFFER %s -> %s' % (OFFER_IP, mac_str(p['chaddr'])))
        elif mt == 3:
            out.sendto(build_reply(p['xid'], p['chaddr'], 5, p['flags']), ('255.255.255.255', 68))
            log('TX ACK %s -> %s  <== 板子已启动并拿到 IP' % (OFFER_IP, mac_str(p['chaddr'])))


def _selftest():
    # 离线等价性用例：冒号/横杠/点分/紧凑四种写法必须归一化到同一值
    cases = [
        ('02:00:00:00:00:01', '02:00:00:00:00:01'),
        ('02-00-00-00-00-01', '02:00:00:00:00:01'),
        ('0200.0000.0001', '02:00:00:00:00:01'),
        ('020000000001', '02:00:00:00:00:01'),
        ('02:00:00:00:00:0A', '02:00:00:00:00:0a'),
    ]
    for raw, want in cases:
        got = norm_mac(raw)
        assert got == want, (raw, got, want)
    for bad in ('02:00:00:00:00', 'zz:00:00:00:00:01',
                '02-00-00-00-00-01-02', '0200.0000.000'):
        try:
            norm_mac(bad)
        except ValueError:
            pass
        else:
            raise AssertionError('should reject bad MAC: %r' % (bad,))
    macs = set()
    for item in ('02-00-00-00-00-01', '0200.0000.0002', '020000000003'):
        _add_mac(macs, item, 'selftest')
    assert macs == {'02:00:00:00:00:01', '02:00:00:00:00:02',
                    '02:00:00:00:00:03'}, macs
    skipped = set()
    _add_mac(skipped, 'not-a-mac', 'selftest')
    assert skipped == set()
    print('selftest OK: colon/dash/dotted/flat MACs equivalent; invalid skipped')


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        _selftest()
    else:
        main()
