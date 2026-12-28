provider "google" {
  project = var.project
  # Without this, the provider adds a label of its own to every dataset.
  add_terraform_attribution_label = false
}

locals {
  # The sandbox applies these limits to every dataset. They are declared so that the configuration matches what the
  # API reports.
  sandbox_expiration_ms = 60 * 24 * 60 * 60 * 1000

  datasets = {
    olist_raw          = "Bronze partitions as loaded: every source column is a string."
    olist_staging      = "Staging views: typed and renamed columns."
    olist_intermediate = "Intermediate views: joins and business logic."
    olist_marts        = "Star schema tables for analysis."
  }
}

resource "google_bigquery_dataset" "warehouse" {
  for_each = local.datasets

  dataset_id  = each.key
  description = each.value
  location    = var.location

  default_table_expiration_ms     = local.sandbox_expiration_ms
  default_partition_expiration_ms = local.sandbox_expiration_ms
  delete_contents_on_destroy      = false

  labels = {
    managed_by = "terraform"
    project    = "olist-data-warehouse"
  }

  # On the sandbox, recreating a dataset with data costs lifetime storage, which deletion never refunds. Any plan that
  # would destroy or replace a dataset must fail.
  lifecycle {
    prevent_destroy = true
  }
}
