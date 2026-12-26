#!/bin/sh
# v7 init: minimal launcher. Mounts the FAT boot partition and runs
# /mnt/boot/main.sh from there, so no raw ext4 patching is ever needed again.
# Fallback path below still brings up static IP + sshd if main.sh is missing.
mount -t proc proc /proc 2>/dev/null
mount -t sysfs sysfs /sys 2>/dev/null
mount -t devtmpfs devtmpfs /dev 2>/dev/null
mkdir -p /dev/pts /dev/shm /tmp /var/run /mnt/boot
mount -t devpts devpts /dev/pts 2>/dev/null
mount -t tmpfs tmpfs /dev/shm 2>/dev/null
mount -t tmpfs tmpfs /run 2>/dev/null
mount -t tmpfs tmpfs /tmp 2>/dev/null
mkdir -p /run/sshd /run/lock
chmod 0755 /run/sshd

if mount -t vfat /dev/mmcblk0p1 /mnt/boot 2>/dev/null; then
  if [ -f /mnt/boot/main.sh ]; then
    exec /bin/sh /mnt/boot/main.sh
  fi
fi

# ---- fallback: no main.sh found, do the minimum to stay reachable ----
LOG=/var/log/myinit.log
exec > "$LOG" 2>&1
echo "=== v7 fallback boot ==="
hostname astra-s9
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
/usr/sbin/sshd -D &
sleep 3
echo "=== v7 fallback ready ==="
while :; do sleep 3600; done
