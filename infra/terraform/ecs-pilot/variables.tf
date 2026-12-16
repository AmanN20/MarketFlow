variable "aws_region" {
  type        = string
  description = "AWS region containing the pilot data and ECR repositories."
  default     = "ap-southeast-2"
}

variable "data_bucket" {
  type        = string
  description = "Existing private application data bucket."
}

variable "name_prefix" {
  type    = string
  default = "marketflow-pilot"
}

variable "image_tag" {
  type        = string
  description = "Immutable image tag already pushed to the existing ECR repositories."
}

variable "web_bucket_name" {
  type        = string
  description = "Globally unique private bucket for the built React application."
}

variable "db_instance_class" {
  type        = string
  default     = "db.t4g.micro"
  description = "Single-AZ RDS size for the demo; confirm account eligibility and capacity."
}

variable "cache_node_type" {
  type        = string
  default     = "cache.t4g.micro"
  description = "Single-node ElastiCache size for the demo; confirm account eligibility and capacity."
}

variable "worker_cpu" {
  type    = number
  default = 4096
}

variable "worker_memory" {
  type    = number
  default = 16384
}

variable "worker_concurrency" {
  type        = number
  default     = 3
  description = "Maximum number of pipeline jobs processed concurrently by the worker service."
}

variable "api_cpu" {
  type    = number
  default = 512
}

variable "api_memory" {
  type    = number
  default = 1024
}

variable "retention_days" {
  type    = number
  default = 7
}

variable "github_repository" {
  type        = string
  description = "GitHub owner/repository allowed to deploy this pilot, e.g. AmanN20/MarketFlow."
  default     = "AmanN20/MarketFlow"
}

variable "github_owner_id" {
  type        = string
  description = "Immutable GitHub owner ID used by the OIDC trust subject."
  default     = "204752844"
}

variable "github_repository_id" {
  type        = string
  description = "Immutable GitHub repository ID used by the OIDC trust subject."
  default     = "1488320583"
}

variable "github_branch" {
  type        = string
  description = "Branch allowed to deploy to this pilot."
  default     = "main"
}
