from pathlib import Path
from unittest.mock import Mock

import pytest
from google.api_core.exceptions import Forbidden
from google.auth.exceptions import DefaultCredentialsError, RefreshError, TransportError

from olist_dw import cli
from olist_dw.bigquery_check import bigquery


@pytest.fixture
def client_class(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Replace the BigQuery client, so that no test can reach the network."""
    mock = Mock(spec=bigquery.Client)
    mock.return_value.list_datasets.return_value = ["first", "second"]
    monkeypatch.setattr(bigquery, "Client", mock)
    return mock


def test_reports_the_dataset_count(
    client_class: Mock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("BQ_PROJECT", "my-project")

    assert cli.main(["check-bigquery"]) == 0

    client_class.assert_called_once_with(project="my-project", location="EU")
    client_class.return_value.query_and_wait.assert_called_once_with("SELECT 1")
    assert "Datasets in the project: 2" in capsys.readouterr().out


def test_reads_the_env_file_but_the_environment_wins(client_class: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    Path(".env").write_text("\n".join(["BQ_PROJECT=from-file", "BQ_LOCATION=from-file"]), encoding="utf-8")
    monkeypatch.setenv("BQ_LOCATION", "US")

    assert cli.main(["check-bigquery"]) == 0

    client_class.assert_called_once_with(project="from-file", location="US")


def test_missing_project_is_explained(client_class: Mock, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["check-bigquery"]) == 1

    client_class.assert_not_called()
    message = capsys.readouterr().err
    assert "BQ_PROJECT" in message
    assert "gcloud projects list" in message


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (DefaultCredentialsError(), "gcloud auth application-default login"),
        (RefreshError(), "gcloud auth application-default login"),
        (TransportError(), "network"),
        (Forbidden("Access Denied"), "Access Denied"),
    ],
)
def test_failures_are_explained(
    error: Exception,
    expected: str,
    client_class: Mock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("BQ_PROJECT", "my-project")
    client_class.return_value.query_and_wait.side_effect = error

    assert cli.main(["check-bigquery"]) == 1
    assert expected in capsys.readouterr().err
