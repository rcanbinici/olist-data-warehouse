terraform {
  required_version = "~> 1.17.0"

  required_providers {
    google = {
      source = "hashicorp/google"
      # An exact version: a provider upgrade is always a deliberate change.
      version = "8.12.0"
    }
  }
}
