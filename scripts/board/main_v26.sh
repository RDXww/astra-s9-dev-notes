#!/bin/sh
# main.sh v26 - set static IP then hand off to systemd.
# NOTE: this script must NEVER touch /usr/sbin/init. The v7 dash launcher has to
# stay in place, otherwise the next boot goes straight to systemd and this
# script never runs again (that was the v22 bug).
LOG=/mnt/boot/myinit.log
exec > "$LOG" 2>&1
echo "=== v26 boot: static ip, keep v7 init ==="

hostname astra-s9
mkdir -p /run /run/sshd /var/run
ip link set lo up
for d in /sys/class/net/*; do
  n=${d##*/}
  [ "$n" = "lo" ] && continue
  ip link set "$n" up
  ip addr add 10.4.2.50/24 dev "$n" 2>/dev/null
  ip route add default via 10.4.2.2 dev "$n" 2>/dev/null
  echo "net on $n"
  break
done

echo "--- /usr/sbin/init (must stay a 1263-byte v7 script) ---"
ls -l /usr/sbin/init 2>&1

echo "--- exec systemd ---"
sync
exec /lib/systemd/systemd --system --unit=multi-user.target
