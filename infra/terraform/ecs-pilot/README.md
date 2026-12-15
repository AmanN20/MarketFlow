# ECS Fargate pilot stack

Terraform deployment for the architecture in `docs/architecture.md`:

- CloudFront + private S3 web bucket for the React app.
- ECS Fargate API, Celery worker, and scheduler services.
- Private PostgreSQL RDS and Redis ElastiCache.
- Existing private S3 comparison-data bucket and ECR images are reused.
- Secrets Manager credentials, CloudWatch logs, and GitHub Actions OIDC deployment role.

See [docs/aws-pilot-deployment.md](../../../docs/aws-pilot-deployment.md) for current deployed outputs, deployment commands, recovery, cost notes, and the EC2 data migration caveat.

This is a single-AZ/small-task demo stack without NAT gateways. Fargate tasks get public IPs for outbound AWS API/ECR connectivity, but task ingress is limited to the ALB security group. RDS and Redis remain in private subnets. Review all costs before extending the demo.
