import hashlib
from functools import partial
from pathlib import Path
from unittest.mock import Mock

import kagglehub
import pytest
import requests
from kagglehub.exceptions import KaggleApiHTTPError

from olist_dw import cli
from olist_dw.download import (
    DownloadError,
    ExpectedFile,
    copy_from_folder,
    download,
    fetch_from_kaggle,
    find_mismatch,
    load_manifest,
    verify,
)

TARGET = Path("data/raw/olist")


def contents(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def kaggle_error(status: int) -> KaggleApiHTTPError:
    response = requests.Response()
    response.status_code = status
    return KaggleApiHTTPError("https://example.test/file?signature=secret-value", response=response)


def test_packaged_manifest_lists_the_nine_files() -> None:
    manifest = load_manifest()

    assert len({expected.name for expected in manifest}) == 9
    assert all(expected.name.endswith(".csv") and expected.size > 0 for expected in manifest)
    assert all(len(bytes.fromhex(expected.sha256)) == 32 for expected in manifest)


def test_verify_accepts_matching_files(source: Path, manifest: list[ExpectedFile]) -> None:
    verify(source, manifest)


def test_same_size_but_different_content_is_a_mismatch(source: Path, manifest: list[ExpectedFile]) -> None:
    changed = b"order_id\n1\n3\n"
    (source / "orders.csv").write_bytes(changed)

    problem = find_mismatch(source, manifest[0])

    assert problem is not None
    assert len(changed) == manifest[0].size
    assert "orders.csv" in problem
    assert manifest[0].sha256 in problem
    assert hashlib.sha256(changed).hexdigest() in problem


def test_verify_reports_missing_and_unexpected_files(source: Path, manifest: list[ExpectedFile]) -> None:
    (source / "sellers.csv").rename(source / "other.csv")

    with pytest.raises(DownloadError) as error:
        verify(source, manifest)

    assert "sellers.csv: missing" in str(error.value)
    assert "other.csv: not part of the dataset" in str(error.value)


def test_download_moves_the_files_and_removes_the_temporary_folder(source: Path, manifest: list[ExpectedFile]) -> None:
    assert download(TARGET, manifest, partial(copy_from_folder, source)) is True

    assert contents(TARGET) == contents(source)
    assert list(TARGET.parent.iterdir()) == [TARGET]


def test_temporary_folder_is_inside_the_data_folder(source: Path, manifest: list[ExpectedFile]) -> None:
    used: list[Path] = []

    def fetch(destination: Path) -> None:
        used.append(destination)
        copy_from_folder(source, destination)

    download(TARGET, manifest, fetch)

    assert used[0].resolve().is_relative_to(Path("data").resolve())


def test_second_download_fetches_nothing(source: Path, manifest: list[ExpectedFile]) -> None:
    download(TARGET, manifest, partial(copy_from_folder, source))
    fetch = Mock()

    assert download(TARGET, manifest, fetch) is False
    fetch.assert_not_called()


def test_damaged_target_is_repaired(source: Path, manifest: list[ExpectedFile]) -> None:
    download(TARGET, manifest, partial(copy_from_folder, source))
    (TARGET / "orders.csv").write_bytes(b"damaged")

    assert download(TARGET, manifest, partial(copy_from_folder, source)) is True
    assert contents(TARGET) == contents(source)


def test_mismatch_leaves_the_target_unchanged(source: Path, manifest: list[ExpectedFile]) -> None:
    TARGET.mkdir(parents=True)
    (TARGET / "orders.csv").write_bytes(b"older copy")
    (source / "sellers.csv").write_bytes(b"wrong")

    with pytest.raises(DownloadError, match=r"sellers\.csv"):
        download(TARGET, manifest, partial(copy_from_folder, source))

    assert contents(TARGET) == {"orders.csv": b"older copy"}
    assert list(TARGET.parent.iterdir()) == [TARGET]


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_interrupted_fetch_leaves_nothing_behind(manifest: list[ExpectedFile], error: type[BaseException]) -> None:
    def fetch(destination: Path) -> None:
        (destination / "orders.csv").write_bytes(b"half")
        raise error

    with pytest.raises(error):
        download(TARGET, manifest, fetch)

    assert list(TARGET.parent.iterdir()) == []


def test_command_copies_from_a_folder_and_then_is_up_to_date(
    source: Path,
    manifest: list[ExpectedFile],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "load_manifest", lambda: manifest)

    assert cli.main(["download", "--from-dir", str(source)]) == 0
    assert "2 files verified and saved" in capsys.readouterr().out
    assert cli.main(["download", "--from-dir", str(source)]) == 0
    assert "up to date" in capsys.readouterr().out


def test_from_dir_must_be_a_folder(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["download", "--from-dir", "no-such-folder"]) == 1
    assert "Not a folder: no-such-folder" in capsys.readouterr().err


def test_kaggle_files_are_written_to_the_given_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dataset_download = Mock()
    monkeypatch.setattr(kagglehub, "dataset_download", dataset_download)

    fetch_from_kaggle(tmp_path)

    dataset_download.assert_called_once_with("olistbr/brazilian-ecommerce", output_dir=str(tmp_path))


@pytest.mark.parametrize("status", [401, 403])
def test_missing_kaggle_credentials_point_to_the_alternatives(
    status: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(kagglehub, "dataset_download", Mock(side_effect=kaggle_error(status)))

    assert cli.main(["download"]) == 1

    message = capsys.readouterr().err
    assert "docs/running.md#kaggle-access" in message
    assert "--from-dir" in message


@pytest.mark.parametrize("error", [kaggle_error(500), requests.ConnectionError("signature=secret-value")])
def test_other_kaggle_errors_do_not_show_the_url(
    error: Exception, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(kagglehub, "dataset_download", Mock(side_effect=error))

    assert cli.main(["download"]) == 1

    message = capsys.readouterr().err
    assert "Kaggle" in message
    assert "secret-value" not in message
