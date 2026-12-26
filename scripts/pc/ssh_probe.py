#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通过 SSH 登录 Astra S9 板子并采集基础信息。

凭据不再硬编码在仓库中，按以下优先级读取：
  1. 环境变量 BOARD_USER + BOARD_PASS（单一用户，最常用）
  2. 环境变量 BOARD_USERS（逗号分隔的候选用户，如 root,astra），
     密码统一取 BOARD_PASS，按顺序尝试
  3. 交互式终端下从键盘读取（getpass，不回显）

主机地址可用 BOARD_HOST 覆盖，默认 10.4.2.50。

PowerShell 示例：
  $env:BOARD_USER = "root"
  $env:BOARD_PASS = "******"
  python scripts/pc/ssh_probe.py

cmd 示例：
  set BOARD_USER=root
  set BOARD_PASS=******
  python scripts/pc/ssh_probe.py

注意：厂商镜像自带的默认账号与出厂口令仅是出厂默认值（具体口令值不写入本仓库），
只适用于实验室直连；联网前必须修改，本脚本不会保存任何口令。
"""
import getpass
import os
import sys

import paramiko

HOST = os.environ.get('BOARD_HOST', '10.4.2.50')

CMDS = [
    'id',
    'uname -a',
    'cat /proc/version',
    'ip -o addr',
    'cat /var/log/myinit.log',
    'df -h /',
    'free -m',
    'ls /',
]


def resolve_credentials():
    """返回 (users, password)；无法获得凭据时返回 (None, None)。"""
    users = []
    if os.environ.get('BOARD_USER'):
        users.append(os.environ['BOARD_USER'].strip())
    if os.environ.get('BOARD_USERS'):
        for item in os.environ['BOARD_USERS'].split(','):
            item = item.strip()
            if item and item not in users:
                users.append(item)

    password = os.environ.get('BOARD_PASS', '')

    if not users:
        if sys.stdin.isatty():
            name = input('board user [root]: ').strip() or 'root'
            users = [name]
        else:
            return None, None

    if not password and sys.stdin.isatty():
        password = getpass.getpass('password for %s: ' % users[0])

    if not password:
        return users, None
    return users, password


def main():
    users, password = resolve_credentials()
    if not users or not password:
        print('ERROR: 未提供凭据。请先设置 BOARD_USER 与 BOARD_PASS，例如：')
        print('  PowerShell: $env:BOARD_USER="root"; $env:BOARD_PASS="<口令>"')
        print('  cmd:        set BOARD_USER=root && set BOARD_PASS=<口令>')
        print('  多用户尝试: $env:BOARD_USERS="root,astra"; '
              '$env:BOARD_PASS="<口令>"')
        print('  （交互终端直接运行也会提示输入；脚本不内置任何默认口令）')
        return 2

    ok = False
    for user in users:
        try:
            client = paramiko.SSHClient()
            # 实验室直连、主机指纹未预置，沿用 AutoAddPolicy；
            # 若在不可信网络使用，应改用 RejectPolicy 并核对 known_hosts。
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(HOST, port=22, username=user, password=password,
                           timeout=15, look_for_keys=False, allow_agent=False,
                           banner_timeout=25, auth_timeout=25)
            print('LOGIN_OK as', user)
            ok = True
            for cmd in CMDS:
                stdin, stdout, stderr = client.exec_command(cmd, timeout=25)
                out = stdout.read().decode('utf-8', 'replace').strip()
                err = stderr.read().decode('utf-8', 'replace').strip()
                print('=== $ ' + cmd)
                print(out)
                if err:
                    print('[stderr] ' + err)
            client.close()
            break
        except Exception as exc:
            print('FAIL', user, type(exc).__name__, str(exc)[:150])

    if not ok:
        print('ALL_LOGIN_FAILED')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
