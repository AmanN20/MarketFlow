terraform {
  backend "s3" {
    key          = "marketflow/ecs-pilot/terraform.tfstate"
    use_lockfile = true
    encrypt      = true
  }
}
