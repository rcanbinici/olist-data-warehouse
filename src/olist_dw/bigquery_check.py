"""Check the access to the BigQuery sandbox without creating anything."""

from dataclasses import dataclass

from google.api_core.exceptions import GoogleAPICallError
from google.auth.exceptions import DefaultCredentialsError, RefreshError, TransportError
from google.cloud import bigquery

PROJECT_HELP = (
    "BQ_PROJECT is not set. Copy .env.example to .env and fill in your project id.\n"
    "To list your projects: gcloud projects list"
)
CREDENTIALS_HELP = (
    "Google Cloud credentials are missing or have expired. Run:\n"
    "  gcloud auth application-default login\n"
    "  gcloud auth application-default set-quota-project {project}"
)


class BigQueryCheckError(Exception):
    """A failed check, with a message that says how to fix it."""


@dataclass(frozen=True)
class BigQueryAccess:
    project: str
    location: str
    dataset_count: int


def check_bigquery(project: str | None, location: str) -> BigQueryAccess:
    if not project:
        raise BigQueryCheckError(PROJECT_HELP)
    try:
        client = bigquery.Client(project=project, location=location)
        client.query_and_wait("SELECT 1")
        dataset_count = sum(1 for _ in client.list_datasets())
    except (DefaultCredentialsError, RefreshError):
        raise BigQueryCheckError(CREDENTIALS_HELP.format(project=project)) from None
    except TransportError:
        raise BigQueryCheckError("Could not reach Google Cloud. Check the network connection.") from None
    except GoogleAPICallError as error:
        raise BigQueryCheckError(f"BigQuery refused the request for project {project}: {error.message}") from None
    return BigQueryAccess(project, location, dataset_count)
