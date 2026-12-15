# AWS ECS Fargate pilot

This deployment follows the hosting architecture in [architecture.md](architecture.md): React on private S3 behind CloudFront; FastAPI, Celery worker, and Celery scheduler on ECS Fargate; private RDS PostgreSQL and ElastiCache Redis; S3 for application objects; and Terraform for infrastructure. The EC2/Compose pilot is retained temporarily for rollback and data reference.

## Live pilot

- Region: `ap-southeast-2`
- Application: <https://d3q3ho74gvlkmi.cloudfront.net>
- ECS cluster: `marketflow-pilot-ecs` (`api`, `worker`, and `scheduler` services)
- RDS and Redis are private, encrypted managed services. The API health endpoint reports PostgreSQL and Redis status.
- Static web assets are in the private bucket `marketflow-pilot-web-223258934601-ap-southeast-2` and CloudFront uses Origin Access Control.
- Existing synthetic pipeline/reference objects remain in `marketflow-pilot-data-223258934601-ap-southeast-2`.
- Terraform state is remote in the existing state bucket under `marketflow/ecs-pilot/terraform.tfstate`.
- The EC2 Compose pilot remains available until the database/configuration migration decision is made. Do not destroy it yet.

The Fargate RDS database is a new database initialized by the application. The old EC2 database has not been migrated, so users, partner configuration, rules, published pipelines, and run history in EC2 are not automatically present here. The S3 fixture objects were reused. Recreate demo configuration in Fargate or migrate the database before relying on old configuration.

## Terraform

Run from `infra/terraform/ecs-pilot` in PowerShell. The `marketflow` AWS profile must be configured and authorized to manage this pilot's resources.

```powershell
$env:AWS_PROFILE = "marketflow"
terraform init
terraform plan `
  -var "data_bucket=marketflow-pilot-data-223258934601-ap-southeast-2" `
  -var "web_bucket_name=marketflow-pilot-web-223258934601-ap-southeast-2" `
  -var "image_tag=manual-163a410cf530-20261215175118"
terraform apply `
  -var "data_bucket=marketflow-pilot-data-223258934601-ap-southeast-2" `
  -var "web_bucket_name=marketflow-pilot-web-223258934601-ap-southeast-2" `
  -var "image_tag=manual-163a410cf530-20261215175118"
```

Do not remove `infra/terraform/pilot`; it owns the existing EC2 pilot and shared S3/ECR resources. Do not run `terraform destroy` against either stack while the demo data or old database is needed.

## GitHub Actions

`.github/workflows/ci-deploy.yml` runs backend lint and integration tests plus a frontend build on pull requests. A push to `main` that passes verification builds and publishes an immutable backend image, rolls the three ECS services to it, builds the React app, syncs the static files to S3, invalidates CloudFront, and checks the public health endpoint.

Terraform provisions GitHub OIDC and the narrowly scoped role `arn:aws:iam::223258934601:role/marketflow-pilot-github-deploy`. Its trust policy matches GitHub's immutable subject for owner `204752844`, repository `1488320583`, and branch `main`. The workflow uses short-lived OIDC credentials; do not add AWS access keys as GitHub secrets. GitHub Actions will deploy after this workflow file and Terraform changes are committed and pushed to `main`.

## Runtime checks and recovery

```powershell
$env:AWS_PROFILE = "marketflow"
aws ecs describe-services --cluster marketflow-pilot-ecs --services api worker scheduler --region ap-southeast-2
aws logs tail /ecs/marketflow-pilot/api --since 15m --region ap-southeast-2
curl.exe -fsS https://d3q3ho74gvlkmi.cloudfront.net/health
```

For a failed deploy, inspect the corresponding CloudWatch log group and ECS service events. Re-register the last known-good task definition revision and update that ECS service. Static frontend rollbacks use the previous S3 object version and a CloudFront invalidation. Keep logs free of PII.

## Cost and teardown

This is a short-lived demo-sized deployment, not a claim of Free Tier eligibility. Fargate tasks, ALB, RDS, ElastiCache, CloudFront, logs, and storage can incur charges; verify the account's current Free Tier eligibility and billing dashboard. Stop the ECS services and remove the stack when the 3–4 day demo ends, but retain the protected data bucket and EC2 database until data migration/retention is resolved. Check for remaining RDS snapshots, log groups, ECR images, S3 object versions, and public IPv4 charges after teardown.
