#!/usr/bin/env bash
# EBS backup / recovery helper (requirement R4 / test T5).
#   ./ebs-snapshot-restore.sh snapshot  <volume-id>                 -> creates a snapshot, waits until completed
#   ./ebs-snapshot-restore.sh restore   <snapshot-id> <az>          -> creates a NEW volume from the snapshot
# After "restore": attach it as /dev/sdg, run `sudo mount` on it at /mnt/restore-test (do NOT format it),
# and check that your sample record/file is there. Then detach and delete the test volume.
set -euo pipefail
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}"
case "${1:-}" in
  snapshot)
    VOL="${2:?volume id}"
    SNAP=$(aws ec2 create-snapshot --volume-id "$VOL" --description "lost-found $(date -u +%FT%TZ)" \
      --tag-specifications 'ResourceType=snapshot,Tags=[{Key=Project,Value=lost-found}]' --query SnapshotId --output text)
    echo "Snapshot $SNAP started"; aws ec2 wait snapshot-completed --snapshot-ids "$SNAP"; echo "Snapshot $SNAP completed";;
  restore)
    SNAP="${2:?snapshot id}"; AZ="${3:?availability zone, same as the instance}"
    NEW=$(aws ec2 create-volume --snapshot-id "$SNAP" --availability-zone "$AZ" --volume-type gp3 \
      --tag-specifications 'ResourceType=volume,Tags=[{Key=Name,Value=lf-restore-test},{Key=Project,Value=lost-found}]' --query VolumeId --output text)
    aws ec2 wait volume-available --volume-ids "$NEW"; echo "Restored volume: $NEW";;
  *) echo "Usage: $0 snapshot <volume-id> | restore <snapshot-id> <az>"; exit 2;;
esac
