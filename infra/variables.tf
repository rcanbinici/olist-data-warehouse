variable "project" {
  description = "ID of the Google Cloud project, the same as BQ_PROJECT in .env."
  type        = string
}

variable "location" {
  description = "Location of the datasets, the same as BQ_LOCATION in .env. It cannot be changed later."
  type        = string
  default     = "EU"
}
