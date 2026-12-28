output "datasets" {
  description = "The datasets and their locations."
  value       = { for name, dataset in google_bigquery_dataset.warehouse : name => dataset.location }
}
