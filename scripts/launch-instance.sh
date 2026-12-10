#!/usr/bin/env bash
# Launches the EC2 instance (Ubuntu 24.04, t3.micro) in the public subnet and attaches a 10 GB gp3 data volume.
# Run after provision-network.sh. Uses the Learner Lab key pair "vockey" and LabInstanceProfile (LabRole).
# Inputs (env): KEY_NAME (default vockey)   AMI_ID (optional, otherwise looked up from the Ubuntu SSM parameter)
# Expected:     instance running, volume attached as /dev/sdf (appears as /dev/nvme1n1 on t3), IDs appended to the resources file.
set -euo pipefail
OUT="${RESOURCES_FILE:-.aws-resources.env}"
[[ -f "$OUT" ]] || { echo "Run provision-network.sh first"; exit 1; }
# shellcheck disable=SC1090
source "$OUT"
export AWS_DEFAULT_REGION="$AWS_REGION"
KEY_NAME="${KEY_NAME:-vockey}"
AMI_ID="${AMI_ID:-$(aws ssm get-parameter --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id --query Parameter.Value --output text)}"
echo "AMI: $AMI_ID"

# HttpPutResponseHopLimit=2 is REQUIRED: with the default of 1, containers cannot reach the
# instance-profile credentials (the Docker bridge adds a network hop) and S3 calls fail.
INSTANCE_ID=$(aws ec2 run-instances --image-id "$AMI_ID" --instance-type t3.micro --key-name "$KEY_NAME" \
  --subnet-id "$PUBLIC_SUBNET_ID" --security-group-ids "$SG_ID" \
  --iam-instance-profile Name=LabInstanceProfile \
  --metadata-options HttpTokens=required,HttpPutResponseHopLimit=2,HttpEndpoint=enabled \
  --block-device-mappings 'DeviceName=/dev/sda1,Ebs={VolumeSize=8,VolumeType=gp3}' \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=lf-app},{Key=Project,Value=lost-found}]' \
  --query 'Instances[0].InstanceId' --output text)
aws ec2 wait instance-running --instance-ids "$INSTANCE_ID"

VOLUME_ID=$(aws ec2 create-volume --availability-zone "$AZ" --size 10 --volume-type gp3 \
  --tag-specifications 'ResourceType=volume,Tags=[{Key=Name,Value=lf-data},{Key=Project,Value=lost-found}]' \
  --query VolumeId --output text)
aws ec2 wait volume-available --volume-ids "$VOLUME_ID"
aws ec2 attach-volume --volume-id "$VOLUME_ID" --instance-id "$INSTANCE_ID" --device /dev/sdf >/dev/null

PUBLIC_IP=$(aws ec2 describe-instances --instance-ids "$INSTANCE_ID" --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
printf 'INSTANCE_ID=%s\nVOLUME_ID=%s\n' "$INSTANCE_ID" "$VOLUME_ID" >> "$OUT"
echo "Instance $INSTANCE_ID  volume $VOLUME_ID  public IP $PUBLIC_IP"
echo "SSH:  ssh -i labsuser.pem ubuntu@$PUBLIC_IP     (the IP changes after every stop/start)"
