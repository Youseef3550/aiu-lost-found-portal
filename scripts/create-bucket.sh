#!/usr/bin/env bash
# Creates the private, versioned S3 bucket for item photos.
# Inputs (env): AWS_REGION (default us-east-1), BUCKET (optional; default lf-photos-<account-id>)
# Expected:     Block Public Access = all four ON, versioning = Enabled. Prints the bucket name for .env.
set -euo pipefail
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
BUCKET="${BUCKET:-lf-photos-${ACCOUNT_ID}}"
if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then echo "Bucket $BUCKET already exists"; else
  aws s3api create-bucket --bucket "$BUCKET"        # us-east-1 needs no LocationConstraint
fi
aws s3api put-public-access-block --bucket "$BUCKET" \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled
echo "S3_BUCKET=$BUCKET   <- put this in .env on the EC2 instance"
