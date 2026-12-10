#!/usr/bin/env bash
# Deletes everything this project created, in dependency order. DESTRUCTIVE - requires --yes.
# Inputs: .aws-resources.env (from provision/launch scripts), BUCKET (env, optional - also empties+deletes the bucket)
# Expected: describe-* commands afterwards return nothing for the project tag. Re-run is safe (errors are reported, not fatal).
set -uo pipefail
[[ "${1:-}" == "--yes" ]] || { echo "This deletes the instance, volumes, snapshots, network$( [[ -n "${BUCKET:-}" ]] && echo ' and bucket'). Re-run with --yes"; exit 1; }
OUT="${RESOURCES_FILE:-.aws-resources.env}"; [[ -f "$OUT" ]] && source "$OUT"
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}"
step() { echo "-> $*"; }

if [[ -n "${INSTANCE_ID:-}" ]]; then step "terminate $INSTANCE_ID"; aws ec2 terminate-instances --instance-ids "$INSTANCE_ID" >/dev/null && aws ec2 wait instance-terminated --instance-ids "$INSTANCE_ID"; fi
VOLS=$(aws ec2 describe-volumes --filters Name=tag:Project,Values=lost-found --query 'Volumes[].VolumeId' --output text)
for v in $VOLS; do step "delete volume $v"; aws ec2 delete-volume --volume-id "$v"; done
SNAPS=$(aws ec2 describe-snapshots --owner-ids self --filters Name=tag:Project,Values=lost-found --query 'Snapshots[].SnapshotId' --output text)
for s in $SNAPS; do step "delete snapshot $s"; aws ec2 delete-snapshot --snapshot-id "$s"; done

if [[ -n "${SG_ID:-}" ]]; then step "delete security group"; aws ec2 delete-security-group --group-id "$SG_ID"; fi
for s in ${PUBLIC_SUBNET_ID:-} ${PRIVATE_SUBNET_ID:-}; do step "delete subnet $s"; aws ec2 delete-subnet --subnet-id "$s"; done
for rt in ${PUBLIC_RT_ID:-} ${PRIVATE_RT_ID:-}; do
  for assoc in $(aws ec2 describe-route-tables --route-table-ids "$rt" --query 'RouteTables[0].Associations[?!Main].RouteTableAssociationId' --output text 2>/dev/null); do
    aws ec2 disassociate-route-table --association-id "$assoc"; done
  step "delete route table $rt"; aws ec2 delete-route-table --route-table-id "$rt"
done
if [[ -n "${IGW_ID:-}" ]]; then step "detach + delete IGW"; aws ec2 detach-internet-gateway --internet-gateway-id "$IGW_ID" --vpc-id "${VPC_ID:-}"; aws ec2 delete-internet-gateway --internet-gateway-id "$IGW_ID"; fi
if [[ -n "${VPC_ID:-}" ]]; then step "delete VPC"; aws ec2 delete-vpc --vpc-id "$VPC_ID"; fi

if [[ -n "${BUCKET:-}" ]]; then
  step "empty versioned bucket $BUCKET"
  for kind in Versions DeleteMarkers; do
    aws s3api list-object-versions --bucket "$BUCKET" --query "${kind}[].[Key,VersionId]" --output text | while read -r key vid; do
      [[ -z "$key" || "$key" == "None" ]] && continue
      aws s3api delete-object --bucket "$BUCKET" --key "$key" --version-id "$vid" >/dev/null
    done
  done
  step "delete bucket"; aws s3api delete-bucket --bucket "$BUCKET"
fi
rm -f "$OUT"; echo "Cleanup finished. Verify in the console: no running instances, volumes, snapshots, Elastic IPs."
