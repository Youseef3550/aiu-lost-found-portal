#!/usr/bin/env bash
# Creates the custom VPC from the proposal: public + private subnet, IGW, route tables, security group.
# Run from your LAPTOP with the temporary Learner Lab credentials exported (never commit them).
#
# Inputs (env):  MY_IP   your public IP, used for SSH      (required, e.g. MY_IP=41.35.1.2)
#                AWS_REGION  default us-east-1
#                AZ          default ${AWS_REGION}a
# Output:        .aws-resources.env with the IDs (no secrets, but git-ignored anyway)
# Expected:      public subnet has 0.0.0.0/0 -> IGW; private subnet has NO default route.
set -euo pipefail
: "${MY_IP:?Set MY_IP to your public IP (curl https://checkip.amazonaws.com)}"
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}"
AZ="${AZ:-${AWS_DEFAULT_REGION}a}"
OUT="${RESOURCES_FILE:-.aws-resources.env}"
command -v aws >/dev/null || { echo "aws CLI not found"; exit 1; }
aws sts get-caller-identity >/dev/null || { echo "No valid AWS credentials (Learner Lab session expired?)"; exit 1; }
[[ -e "$OUT" ]] && { echo "$OUT already exists - delete it (or run cleanup.sh) first"; exit 1; }

tag() { aws ec2 create-tags --resources "$1" --tags "Key=Name,Value=$2" Key=Project,Value=lost-found; }

VPC_ID=$(aws ec2 create-vpc --cidr-block 10.0.0.0/16 --query Vpc.VpcId --output text)
tag "$VPC_ID" lf-vpc
aws ec2 modify-vpc-attribute --vpc-id "$VPC_ID" --enable-dns-hostnames

PUBLIC_SUBNET_ID=$(aws ec2 create-subnet --vpc-id "$VPC_ID" --cidr-block 10.0.1.0/24 --availability-zone "$AZ" --query Subnet.SubnetId --output text)
tag "$PUBLIC_SUBNET_ID" lf-public
aws ec2 modify-subnet-attribute --subnet-id "$PUBLIC_SUBNET_ID" --map-public-ip-on-launch

PRIVATE_SUBNET_ID=$(aws ec2 create-subnet --vpc-id "$VPC_ID" --cidr-block 10.0.2.0/24 --availability-zone "$AZ" --query Subnet.SubnetId --output text)
tag "$PRIVATE_SUBNET_ID" lf-private

IGW_ID=$(aws ec2 create-internet-gateway --query InternetGateway.InternetGatewayId --output text)
tag "$IGW_ID" lf-igw
aws ec2 attach-internet-gateway --internet-gateway-id "$IGW_ID" --vpc-id "$VPC_ID"

PUBLIC_RT_ID=$(aws ec2 create-route-table --vpc-id "$VPC_ID" --query RouteTable.RouteTableId --output text)
tag "$PUBLIC_RT_ID" lf-public-rt
aws ec2 create-route --route-table-id "$PUBLIC_RT_ID" --destination-cidr-block 0.0.0.0/0 --gateway-id "$IGW_ID" >/dev/null
aws ec2 associate-route-table --route-table-id "$PUBLIC_RT_ID" --subnet-id "$PUBLIC_SUBNET_ID" >/dev/null

PRIVATE_RT_ID=$(aws ec2 create-route-table --vpc-id "$VPC_ID" --query RouteTable.RouteTableId --output text)
tag "$PRIVATE_RT_ID" lf-private-rt          # local route only: no IGW, no NAT
aws ec2 associate-route-table --route-table-id "$PRIVATE_RT_ID" --subnet-id "$PRIVATE_SUBNET_ID" >/dev/null

SG_ID=$(aws ec2 create-security-group --group-name lf-app-sg --description "Lost and Found app" --vpc-id "$VPC_ID" --query GroupId --output text)
tag "$SG_ID" lf-app-sg
aws ec2 authorize-security-group-ingress --group-id "$SG_ID" --protocol tcp --port 8000 --cidr 0.0.0.0/0 >/dev/null  # web
aws ec2 authorize-security-group-ingress --group-id "$SG_ID" --protocol tcp --port 22 --cidr "${MY_IP}/32" >/dev/null # admin only
# Deliberately NO rule for 5432.

cat > "$OUT" <<EOT
AWS_REGION=$AWS_DEFAULT_REGION
AZ=$AZ
VPC_ID=$VPC_ID
PUBLIC_SUBNET_ID=$PUBLIC_SUBNET_ID
PRIVATE_SUBNET_ID=$PRIVATE_SUBNET_ID
IGW_ID=$IGW_ID
PUBLIC_RT_ID=$PUBLIC_RT_ID
PRIVATE_RT_ID=$PRIVATE_RT_ID
SG_ID=$SG_ID
EOT
echo "Created network. IDs saved to $OUT"; cat "$OUT"
