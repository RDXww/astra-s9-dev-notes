#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在 Astra S9 板子上执行一条命令并回显输出。

用法：
  python ssh_run.py [host] [command] [timeout_seconds]

主机默认取环境变量 BOARD_HOST，再缺省为 10.4.2.50。
凭据只从环境变量 BOARD_USER / BOARD_PASS 读取，仓库不内置默认口令：
  PowerShell:
    $env:BOARD_USER = "root"
    $env:BOARD_PASS = "******"
    python scripts/pc/ssh_run.py 10.4.2.50 "uname -a"
  cmd:
    set BOARD_USER=root && set BOARD_PASS=******
    python scripts/pc/ssh_run.py 10.4.2.50 "uname -a"
"""
import os
import sys

import paramiko


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('BOARD_HOST', '10.4.2.50')
    cmd = sys.argv[2] if len(sys.argv) > 2 else 'id'
    timeout = int(sys.argv[3]) if len(sys.argv) > 3 else 120

    user = os.environ.get('BOARD_USER', '').strip()
    password = os.environ.get('BOARD_PASS', '')
    if not user or not password:
        print('ERROR: 请先设置 BOARD_USER 与 BOARD_PASS 环境变量，例如：')
        print('  PowerShell: $env:BOARD_USER="root"; $env:BOARD_PASS="<口令>"')
        print('  cmd:        set BOARD_USER=root && set BOARD_PASS=<口令>')
        print('  然后: python scripts/pc/ssh_run.py [host] ["命令"] [超时秒]')
        return 2

    client = paramiko.SSHClient()
    # 实验室直连、主机指纹未预置，沿用 AutoAddPolicy；
    # 不可信网络下应改用 RejectPolicy 并核对 known_hosts。
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(host, port=22, username=user, password=password, timeout=20,
                    look_for_keys=False, allow_agent=False,
                    banner_timeout=30, auth_timeout=30)
    stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode('utf-8', 'replace')
    err = stderr.read().decode('utf-8', 'replace')
    rc = stdout.channel.recv_exit_status()
    sys.stdout.write(out)
    if err.strip():
        sys.stdout.write('\n[stderr]\n' + err)
    sys.stdout.write('\n[RC=%d]\n' % rc)
    client.close()
    return rc


if __name__ == '__main__':
    sys.exit(main())
