#!/bin/sh
# Grow the rootfs partition (p2) to fill the whole TF card, then grow ext4 online.
# Only touches partition 2; p1 (BOOT) is left alone.
DISK=/dev/mmcblk0
PART=2
set -e

BAK=/root/pt.bak.$(date +%Y%m%d-%H%M%S)
sfdisk -d $DISK > $BAK
echo "[1] partition table backed up to $BAK"

START=$(sfdisk -d $DISK | sed -n "s|^${DISK}p${PART} *:.*start= *\\([0-9][0-9]*\\).*|\\1|p")
[ -z "$START" ] && START=524288
TOTAL=$(blockdev --getsz $DISK)
SIZE=$((TOTAL - START))
echo "[2] ${DISK}p${PART} start=$START total=$TOTAL new_size=$SIZE"

printf 'start=%s, size=%s, type=83\n' "$START" "$SIZE" | sfdisk --force --no-reread -N $PART $DISK
echo "[3] partition table rewritten"

partx -u $DISK 2>/dev/null || partprobe $DISK 2>/dev/null || true
sleep 1
echo "[4] kernel view:"; grep "mmcblk0p${PART}" /proc/partitions

resize2fs ${DISK}p${PART}
echo "[5] filesystem grown"
df -h /
echo "DONE"
