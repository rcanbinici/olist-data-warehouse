"""Every data-quality check has a dbt test and a threshold. dbt compares the thresholds with the dq_findings table."""

from pathlib import Path

import yaml

DBT = Path(__file__).parents[1] / "dbt"


def test_every_threshold_has_a_test_file_and_every_test_file_a_threshold() -> None:
    project = yaml.safe_load((DBT / "dbt_project.yml").read_text(encoding="utf-8"))
    test_files = {file.stem for file in (DBT / "tests/quality").glob("*.sql")}

    assert test_files == project["vars"]["dq_thresholds"].keys()
