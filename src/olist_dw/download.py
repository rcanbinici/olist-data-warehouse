"""Bring the Olist CSV files into the raw data folder, verified against a manifest."""

import hashlib
import json
import shutil
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from http import HTTPStatus
from importlib import resources
from pathlib import Path

import requests

KAGGLE_DATASET = "olistbr/brazilian-ecommerce"

CREDENTIALS_HELP = (
    "Kaggle refused the download: the credentials are missing or not valid.\n"
    "See docs/running.md#kaggle-access, or copy the files from a local folder with: olist-dw download --from-dir PATH"
)


class DownloadError(Exception):
    """A download that failed for a reason the user can act on."""


@dataclass(frozen=True)
class ExpectedFile:
    name: str
    size: int
    sha256: str


def load_manifest(path: Path | None = None) -> list[ExpectedFile]:
    """Read the given manifest, or the one of the full dataset."""
    file = path or resources.files("olist_dw").joinpath("olist_manifest.json")
    try:
        return [ExpectedFile(**entry) for entry in json.loads(file.read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError) as error:
        raise DownloadError(f"{file}: not a readable manifest ({error})") from error


def file_sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def find_mismatch(folder: Path, expected: ExpectedFile) -> str | None:
    """Describe what is wrong with one file, or return None if it matches the manifest."""
    path = folder / expected.name
    if not path.is_file():
        return f"{expected.name}: missing"
    actual_sha256 = file_sha256(path)
    actual_size = path.stat().st_size
    if (actual_size, actual_sha256) == (expected.size, expected.sha256):
        return None
    return (
        f"{expected.name}: does not match the manifest\n"
        f"  expected sha256 {expected.sha256} ({expected.size} bytes)\n"
        f"  actual   sha256 {actual_sha256} ({actual_size} bytes)"
    )


def verify(folder: Path, manifest: Sequence[ExpectedFile]) -> None:
    """Raise DownloadError unless the folder holds exactly the CSV files of the manifest."""
    problems = [problem for expected in manifest if (problem := find_mismatch(folder, expected))]
    unexpected = {path.name for path in folder.glob("*.csv")} - {expected.name for expected in manifest}
    problems += [f"{name}: not part of the dataset" for name in sorted(unexpected)]
    if problems:
        raise DownloadError("Verification failed, nothing was changed.\n" + "\n".join(problems))


def copy_from_folder(source: Path, destination: Path) -> None:
    if not source.is_dir():
        raise DownloadError(f"Not a folder: {source}")
    for path in source.glob("*.csv"):
        shutil.copyfile(path, destination / path.name)


def fetch_from_kaggle(destination: Path) -> None:
    # Imported here because the import alone sets up a log folder in the user's home directory.
    import kagglehub
    from kagglehub.exceptions import CredentialError, UnauthenticatedError

    # Only the kind of error is shown: the full text can contain signed download URLs.
    try:
        kagglehub.dataset_download(KAGGLE_DATASET, output_dir=str(destination))
    except (CredentialError, UnauthenticatedError):
        raise DownloadError(CREDENTIALS_HELP) from None
    except requests.HTTPError as error:
        status = error.response.status_code if error.response is not None else None
        if status in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
            raise DownloadError(CREDENTIALS_HELP) from None
        raise DownloadError(f"Kaggle answered with HTTP status {status}.") from None
    except requests.RequestException as error:
        raise DownloadError(f"Could not reach Kaggle ({type(error).__name__}).") from None


def download(target: Path, manifest: Sequence[ExpectedFile], fetch: Callable[[Path], None]) -> bool:
    """Fill the target folder and return True, or return False if it was already up to date.

    `fetch` writes the CSV files into the folder it is given.
    """
    if all(find_mismatch(target, expected) is None for expected in manifest):
        return False

    # Next to the target, so that it is inside the git-ignored data folder and a move is a rename on the same disk.
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".download-") as temporary:
        staging = Path(temporary)
        fetch(staging)
        verify(staging, manifest)
        target.mkdir(exist_ok=True)
        for expected in manifest:
            (staging / expected.name).replace(target / expected.name)
    return True
