#!/usr/bin/env bash
# Reusable AWS CLI operations (requirement R7): 3+ operations across EC2, EBS and S3.
# Usage:  INSTANCE_ID=i-... BUCKET=lf-photos-... ./scripts/aws-ops.sh [instance|volumes|snapshots|bucket|all]
# Inputs (env): INSTANCE_ID, BUCKET, AWS_REGION (default us-east-1). Credentials: instance profile on EC2,
#               temporary Learner Lab credentials on a laptop. Nothing is hard-coded.
# Expected:     tables for the chosen resources; non-zero exit and a clear message on any failure.
set -euo pipefail
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}"
command -v aws >/dev/null || { echo "aws CLI not installed" >&2; exit 1; }
aws sts get-caller-identity --query Arn --output text >/dev/null 2>&1 || { echo "No valid credentials (expired lab session?)" >&2; exit 1; }
need() { [[ -n "${!1:-}" ]] || { echo "Set $1 first" >&2; exit 2; }; }

op_instance()  { need INSTANCE_ID
  aws ec2 describe-instances --instance-ids "$INSTANCE_ID" --output table \
    --query 'Reservations[0].Instances[0].{State:State.Name,Type:InstanceType,AZ:Placement.AvailabilityZone,PublicIP:PublicIpAddress,Profile:IamInstanceProfile.Arn}'; }
op_volumes()   { need INSTANCE_ID
  aws ec2 describe-volumes --filters "Name=attachment.instance-id,Values=$INSTANCE_ID" --output table \
    --query 'Volumes[].{Id:VolumeId,SizeGiB:Size,Type:VolumeType,State:State,Device:Attachments[0].Device}'; }
op_snapshots() { need INSTANCE_ID
  local vols; vols=$(aws ec2 describe-volumes --filters "Name=attachment.instance-id,Values=$INSTANCE_ID" --query 'Volumes[].VolumeId' --output text)
  [[ -n "$vols" ]] || { echo "No volumes attached"; return 0; }
  aws ec2 describe-snapshots --owner-ids self --filters "Name=volume-id,Values=${vols// /,}" --output table \
    --query 'Snapshots[].{Id:SnapshotId,Volume:VolumeId,State:State,Progress:Progress,Started:StartTime}'; }
op_bucket()    { need BUCKET
  aws s3api get-bucket-versioning --bucket "$BUCKET"
  aws s3api get-public-access-block --bucket "$BUCKET" --output table
  aws s3api list-object-versions --bucket "$BUCKET" --max-items 20 --output table \
    --query 'Versions[].{Key:Key,VersionId:VersionId,Latest:IsLatest,Size:Size}'; }

case "${1:-all}" in
  instance) op_instance;; volumes) op_volumes;; snapshots) op_snapshots;; bucket) op_bucket;;
  all) op_instance; op_volumes; op_snapshots; op_bucket;;
  *) echo "Usage: $0 [instance|volumes|snapshots|bucket|all]"; exit 2;;
esac
