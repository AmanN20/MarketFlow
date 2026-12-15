output "aws_region" { value = var.aws_region }
output "instance_id" { value = aws_instance.pilot.id }
output "application_bucket" { value = aws_s3_bucket.application_data.bucket }
output "terraform_state_bucket" { value = aws_s3_bucket.terraform_state.bucket }
output "backend_ecr_repository_url" { value = aws_ecr_repository.backend.repository_url }
output "frontend_ecr_repository_url" { value = aws_ecr_repository.frontend.repository_url }
output "ssm_port_forward_command" {
  value = "aws ssm start-session --target ${aws_instance.pilot.id} --document-name AWS-StartPortForwardingSession --parameters '{\"portNumber\":[\"5180\"],\"localPortNumber\":[\"5180\"]}' --region ${var.aws_region}"
}
