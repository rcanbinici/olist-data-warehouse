"""Searches every file of the rendered site for paths and names of the computer that built it.

    uv run python scripts/check_paths.py [SITE]

Before the search, every pattern has to find a planted example. The value of BQ_PROJECT is never printed.
"""

import argparse
import getpass
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

SITE = Path("dashboard/_site")
MASK = "<BQ_PROJECT>"
CONTEXT_BEFORE, CONTEXT = 10, 30


@dataclass(frozen=True)
class Pattern:
    name: str
    regex: re.Pattern[str]
    example: str


@dataclass(frozen=True)
class Hit:
    file: str
    pattern: str
    context: str


def literal(name: str, value: str, *, ignore_case: bool = False) -> Pattern:
    return Pattern(name, re.compile(re.escape(value), re.IGNORECASE if ignore_case else 0), f"x {value} x")


def build_patterns(user: str | None, workspace: str | None) -> list[Pattern]:
    patterns = [
        # In JSON and JavaScript the backslash of a path is doubled.
        Pattern(
            "Windows drive path",
            re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:(?:/|\\{1,2})[\w.~-]"),
            r'{"path": "D:\\work\\site"}',
        ),
        literal("\\Users\\", "\\Users\\"),
        literal("/Users/", "/Users/"),
        literal("/home/", "/home/"),
    ]
    if workspace:
        patterns.append(literal("GITHUB_WORKSPACE", workspace))
    if user and len(user) > 3:
        patterns.append(literal("user name", user, ignore_case=True))
    return patterns


def project_pattern(project: str) -> Pattern:
    return literal("BQ_PROJECT", project, ignore_case=True)


def failed_controls(patterns: Sequence[Pattern]) -> list[str]:
    """The names of the patterns that do not find their own example."""
    return [pattern.name for pattern in patterns if not pattern.regex.search(pattern.example)]


def search(content: str, file: str, patterns: Sequence[Pattern], project: Pattern | None) -> list[Hit]:
    """All hits in one file. The project ID is masked first, so no context can show it, not even a part of it."""
    if project:
        content = project.regex.sub(MASK, content)
        file = project.regex.sub(MASK, file)
        patterns = [*patterns, Pattern(project.name, re.compile(re.escape(MASK)), MASK)]
    hits = []
    for pattern in patterns:
        for match in pattern.regex.finditer(content):
            start = max(0, match.start() - CONTEXT_BEFORE)
            hits.append(Hit(file, pattern.name, content[start : start + CONTEXT]))
    return hits


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search the rendered site for local paths.")
    parser.add_argument("site", nargs="?", type=Path, default=SITE)
    site: Path = parser.parse_args(argv).site

    # The user of a GitHub runner is "runner", which is also a word in the JavaScript of the site.
    in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    user = None if in_actions else getpass.getuser()
    workspace = os.environ.get("GITHUB_WORKSPACE")
    project_id = os.environ.get("BQ_PROJECT") or dotenv_values(".env").get("BQ_PROJECT")
    patterns = build_patterns(user, workspace)
    project = project_pattern(project_id) if project_id else None

    everything = [*patterns, project] if project else patterns
    if failed := failed_controls(everything):
        print(f"These patterns do not find their own example: {', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"Controls passed: {', '.join(pattern.name for pattern in everything)}")
    if in_actions:
        print("Skipped: the user name, because this is a GitHub runner")
    elif not user or len(user) <= 3:
        print("Skipped: the user name, because it has 3 characters or fewer")
    if not workspace:
        print("Skipped: GITHUB_WORKSPACE, because it is not set")
    if not project:
        print("Skipped: BQ_PROJECT, because it is not set")

    files = sorted(path for path in site.rglob("*") if path.is_file())
    if not files:
        print(f"There are no files in {site.as_posix()}.", file=sys.stderr)
        return 1
    hits = []
    for path in files:
        # Fonts are no valid UTF-8. The replaced bytes are no path characters, so they cannot look like a path.
        content = path.read_text(encoding="utf-8", errors="replace")
        hits += search(content, path.as_posix(), patterns, project)
    for hit in hits:
        print(f"{hit.file}: {hit.pattern}: {hit.context!r}")
    print(f"{len(files)} files searched, {len(hits)} hits")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
