import hashlib
import os
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest

from olist_dw.download import ExpectedFile

FILES = {"orders.csv": b"order_id\n1\n2\n", "sellers.csv": b"seller_id\n7\n"}


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test in an empty folder, without the developer's settings and .env file."""
    monkeypatch.chdir(tmp_path)
    with patch.dict(os.environ):
        for name in ("BQ_PROJECT", "BQ_LOCATION", "KAGGLE_API_TOKEN", "KAGGLE_USERNAME", "KAGGLE_KEY"):
            os.environ.pop(name, None)
        yield


@pytest.fixture
def manifest() -> list[ExpectedFile]:
    return [ExpectedFile(name, len(data), hashlib.sha256(data).hexdigest()) for name, data in FILES.items()]


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """A local folder that holds the complete, correct dataset."""
    folder = tmp_path / "source"
    folder.mkdir()
    for name, data in FILES.items():
        (folder / name).write_bytes(data)
    return folder
