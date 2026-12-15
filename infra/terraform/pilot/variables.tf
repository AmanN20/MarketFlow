variable "aws_region" {
  description = "Single AWS region for the pilot. Keep EC2, ECR, and S3 in the same region."
  type        = string
  default     = "ap-southeast-2"
}

variable "name_prefix" {
  description = "Short prefix used for globally unique S3 bucket names and resource names."
  type        = string
  default     = "marketflow-pilot"
  validation {
    condition     = can(regex("^[a-z0-9-]{3,20}$", var.name_prefix))
    error_message = "Use 3-20 lowercase letters, numbers, or hyphens."
  }
}

variable "instance_type" {
  description = "Check Free Tier eligibility for this account before applying. t3.small is the pilot default."
  type        = string
  default     = "t3.small"
}

variable "root_volume_size_gib" {
  description = "Encrypted EBS volume for Docker, PostgreSQL, and Redis pilot data."
  type        = number
  default     = 30
}
