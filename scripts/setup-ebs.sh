#!/usr/bin/env bash
# Run ON the EC2 instance: formats (only if empty) and mounts the extra EBS volume, then creates the Postgres folder.
# Inputs: $1 device (default /dev/nvme1n1 - check with lsblk)   $2 mount point (default /mnt/ebs-data)
# Safe to re-run: skips mkfs when a filesystem exists (e.g. a volume restored from a snapshot).
set -euo pipefail
DEVICE="${1:-/dev/nvme1n1}"; MOUNT_POINT="${2:-/mnt/ebs-data}"
lsblk
[[ -b "$DEVICE" ]] || { echo "ERROR: $DEVICE is not a block device - pick the 10 GB disk from the lsblk output above"; exit 1; }
if sudo blkid "$DEVICE" >/dev/null 2>&1; then echo "Filesystem already present on $DEVICE - NOT formatting"; else
  sudo mkfs.ext4 -L lf-data "$DEVICE"; fi
sudo mkdir -p "$MOUNT_POINT"
UUID=$(sudo blkid -s UUID -o value "$DEVICE")
grep -q "$UUID" /etc/fstab || echo "UUID=$UUID $MOUNT_POINT ext4 defaults,nofail 0 2" | sudo tee -a /etc/fstab >/dev/null
mountpoint -q "$MOUNT_POINT" || sudo mount "$MOUNT_POINT"
sudo mkdir -p "$MOUNT_POINT/postgres"
df -h "$MOUNT_POINT"
echo "Set DB_DATA_DIR=$MOUNT_POINT/postgres in .env"
