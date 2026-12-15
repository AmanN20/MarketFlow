# MarketFlow AWS pilot

This is a short-lived, single-instance pilot for small synthetic files. It uses one EC2 host for the API, worker, scheduler, PostgreSQL, and Redis; S3 stores landing/reference/run objects; ECR stores immutable application images. It is not the multi-AZ ECS/RDS production architecture described in `docs/architecture.md`.

## Before applying

1. Confirm AWS account plan, Free Tier eligibility, region, available quota, and cost alerts. `t3.small` is the default and may not qualify for every account. Do not apply until the instance type and projected charges are acceptable.
2. Install AWS CLI, Terraform 1.10+, and Docker locally. Configure AWS CLI using an MFA-protected identity; do not put access keys in Terraform variables.
3. The stack creates a small public subnet with no inbound security-group rules. The host uses outbound HTTPS for Systems Manager, ECR, S3, and package updates. Operator access is through Systems Manager.

## Bootstrap and apply

The S3 backend bucket must exist before Terraform can initialize. Create the private state bucket first, then initialize Terraform and import the bucket into state:

```powershell
Set-Location infra/terraform/pilot
$Region = "ap-southeast-2"
$AccountId = aws sts get-caller-identity --query Account --output text
$StateBucket = "marketflow-pilot-tfstate-$AccountId-$Region"

aws s3api create-bucket --bucket $StateBucket --region $Region --create-bucket-configuration LocationConstraint=$Region
aws s3api put-public-access-block --bucket $StateBucket --region $Region --public-access-block-configuration "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"
aws s3api put-bucket-versioning --bucket $StateBucket --region $Region --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption --bucket $StateBucket --region $Region --server-side-encryption-configuration 'Rules=[{ApplyServerSideEncryptionByDefault={SSEAlgorithm=AES256}}]'

terraform init -reconfigure -backend-config="bucket=$StateBucket" -backend-config="region=$Region"
terraform import aws_s3_bucket.terraform_state $StateBucket
terraform import aws_s3_bucket_public_access_block.terraform_state $StateBucket
terraform import aws_s3_bucket_versioning.terraform_state $StateBucket
terraform import aws_s3_bucket_server_side_encryption_configuration.terraform_state $StateBucket
terraform plan -var="aws_region=$Region" -out=pilot.tfplan
terraform apply pilot.tfplan
```

Terraform then creates the application bucket, VPC/subnet, EC2 host, IAM profile, and ECR repositories. Review the plan and account-specific Free Tier eligibility before applying it.

## Runtime secrets and deployment

Create three unique 32-byte random values locally for a database password, JWT signing key, and PII encryption key. In Systems Manager **Parameter Store** in the selected region, create a **Standard / SecureString** parameter named `/marketflow/pilot/secrets`, use the AWS managed `alias/aws/ssm` key, and store JSON with exactly these properties:

```json
{"db_password":"<random hex>","jwt_secret":"<random hex>","pii_key":"<random hex>"}
```

The EC2 role can read only this parameter and decrypt it only through Systems Manager. Do not commit the values, print them in workflow logs, pass them as Terraform variables, or put them in image layers.

Build and push backend and frontend images to the two ECR repository URLs from `terraform output` with `scripts/push-aws-pilot-images.ps1`. Its default tag includes the current commit plus a timestamp so a dirty working tree cannot accidentally overwrite an immutable image tag. Upload `compose.aws.yml` and `scripts/start-aws-pilot.sh` to the app bucket under `deployment/compose.yml` and `deployment/start-aws-pilot.sh`. In an SSM shell, set the non-secret environment values `AWS_REGION`, `AWS_ACCOUNT_ID`, `S3_BUCKET_NAME`, and `IMAGE_TAG`, then run the startup script as root. It reads the SecureString without printing it, creates `/opt/marketflow/.env` with mode `0600`, pulls the images, starts Compose, and checks `/health`. The instance role grants ECR pull and app-bucket access; it does not grant broad account access.

Start a port-forward session using `terraform output -raw ssm_port_forward_command`, then open `http://localhost:5180`. Register the first Admin through the Admin portal, publish partner configuration and a pipeline, and run a synthetic input. Verify `/health`, that the run advances beyond `QUEUED`/`INTAKE`, and that output and lineage are present before treating the deployment as ready.

## Data and cleanup

Use `docs/s3-comparison-data-inventory.md` as the dataset manifest. Upload only synthetic files selected for the demo. Keep published reference keys versioned and immutable. Never copy the entire local `storage/` tree. The application data bucket has `prevent_destroy` and `force_destroy=false`; this protects comparison data during `terraform destroy`. Remove compute resources after the demo and retain or explicitly clean the data bucket in a separate reviewed step.

GitHub Actions OIDC/ECR/SSM deployment is a follow-up after the first manual deployment and smoke test. See `docs/aws-pilot-deployment.md` for the staged workflow plan.
