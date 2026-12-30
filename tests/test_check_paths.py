import re
from pathlib import Path

import check_paths
import pytest
from check_paths import Pattern, build_patterns, failed_controls, project_pattern, search

PROJECT = "my-sandbox-4711"


@pytest.fixture(autouse=True)
def fixed_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same user and no GitHub runner, wherever the tests run."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    monkeypatch.setattr(check_paths.getpass, "getuser", lambda: "somebody")


def site_with(content: bytes) -> Path:
    page = Path("site/deep/page.html")
    page.parent.mkdir(parents=True)
    page.write_bytes(content)
    return Path("site")


def names(content: str) -> list[str]:
    return [hit.pattern for hit in search(content, "f", build_patterns("somebody", "/runner/work/repo"), None)]


@pytest.mark.parametrize(
    ("content", "pattern"),
    [
        ("open C:/work/x", "Windows drive path"),
        (r"open d:\work\x", "Windows drive path"),
        (r'{"path": "D:\\work\\x"}', "Windows drive path"),
        ("file:///D:/work/x", "Windows drive path"),
        ("C:/Übung/x", "Windows drive path"),
        (r"\Users\x", "\\Users\\"),
        (r"{\\Users\\x}", "\\Users\\"),
        ("/Users/x", "/Users/"),
        ("/home/x", "/home/"),
        ("in /runner/work/repo/dbt", "GITHUB_WORKSPACE"),
        ("by SomeBody", "user name"),
    ],
)
def test_each_pattern_finds_its_path(content: str, pattern: str) -> None:
    assert names(content) == [pattern]


@pytest.mark.parametrize(
    "content",
    ["https://example.org/x", "abc:/x", "1:/x", r"/\u00A4/g:/\s*x/", "a: /x", "home/x", "Users/x", "C:\ufffd"],
)
def test_other_text_is_no_path(content: str) -> None:
    assert names(content) == []


def test_a_short_user_name_and_an_unset_workspace_are_left_out() -> None:
    assert [pattern.name for pattern in build_patterns("can", None)] == [
        "Windows drive path",
        "\\Users\\",
        "/Users/",
        "/home/",
    ]


def test_every_pattern_finds_its_own_example() -> None:
    assert failed_controls([*build_patterns("somebody", "/runner/work/repo"), project_pattern(PROJECT)]) == []


def test_a_broken_pattern_fails_its_control(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = Pattern("broken", re.compile("never"), "example")
    monkeypatch.setattr(check_paths, "build_patterns", lambda user, workspace: [broken])

    assert check_paths.main([str(site_with(b"clean"))]) == 1
    assert "do not find their own example: broken" in capsys.readouterr().err


def test_a_clean_site_passes(capsys: pytest.CaptureFixture[str]) -> None:
    assert check_paths.main([str(site_with(b"clean"))]) == 0

    output = capsys.readouterr().out
    assert "1 files searched, 0 hits" in output
    assert "Skipped: BQ_PROJECT" in output


def test_a_hit_shows_the_file_the_pattern_and_30_characters(capsys: pytest.CaptureFixture[str]) -> None:
    assert check_paths.main([str(site_with(b"0123456789abcdef/home/somewhere/far/away/from/here"))]) == 1

    assert "site/deep/page.html: /home/: '6789abcdef/home/somewhere/far/'" in capsys.readouterr().out


@pytest.mark.parametrize("from_file", [True, False])
def test_the_project_id_is_found_but_never_printed(
    from_file: bool, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    if from_file:
        Path(".env").write_text(f"BQ_PROJECT={PROJECT}\n", encoding="utf-8")
    else:
        monkeypatch.setenv("BQ_PROJECT", PROJECT)
    # The second path is so close to the ID that its context would contain a part of it.
    site = site_with(f"x {PROJECT.upper()} x /home/a/{PROJECT}".encode())
    (site / f"{PROJECT}.html").write_bytes(b"/home/b")

    assert check_paths.main([str(site)]) == 1

    output = "".join(capsys.readouterr())
    assert output.count(": BQ_PROJECT: ") == 2
    assert output.count(": /home/: ") == 2
    assert "sandbox" not in output.lower()


def test_a_github_runner_skips_its_user_name_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(check_paths.getpass, "getuser", lambda: "runner")

    assert check_paths.main([str(site_with(b"runner=function(r){}"))]) == 0
    assert "Skipped: the user name" in capsys.readouterr().out


def test_a_binary_file_is_searched_without_false_hits() -> None:
    site = site_with(b"\x00G:\\\xef\xbf\x81\xffY:/\xff\xfe")

    assert check_paths.main([str(site)]) == 0


def test_an_empty_site_fails(capsys: pytest.CaptureFixture[str]) -> None:
    Path("site").mkdir()

    assert check_paths.main(["site"]) == 1
    assert "no files" in capsys.readouterr().err
