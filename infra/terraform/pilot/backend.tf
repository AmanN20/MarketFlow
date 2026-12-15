terraform {
  # Supply the state bucket with `terraform init -backend-config=...`.
  # Keeping state outside this stack avoids a chicken-and-egg resource.
  backend "s3" {
    key          = "marketflow/pilot/terraform.tfstate"
    use_lockfile = true
    encrypt      = true
  }
}
