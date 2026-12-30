# ADR-0009: Publishing

Date: 2026-12-30 · Status: accepted

## Context
The dashboard and the dbt docs are static files ([ADR-0007](0007-serving.md)) and should be readable without a login. On
this GitHub plan a Pages site is public even while the repository is private, so everything in it is published at once.
A rendered page can contain paths of the computer that built it, and Quarto's timing can leave out a label without any
error.

## Decision
- **GitHub Actions builds the site, and nothing rendered is committed.** The page of the dbt docs has 3 MB and the
  dashboard almost 5 MB, and the hooks refuse files over 500 KB. Committed copies would also drift from the models and
  from the CSV files, and nobody could review them in a diff.
- **The dashboard is rendered from the committed CSV files,** so its numbers are those of the full dataset.
- **The dbt docs are built in CI on the committed sample** ([ADR-0008](0008-continuous-integration.md)). For a reader the
  descriptions, columns, tests and lineage are the real ones. Only the database behind them is the sample, and no page
  shows that: dbt has no row counts or sizes for DuckDB. The published docs contain no value from a developer's computer,
  and dbt sends no usage statistics.
- **One script has the sample sequence,** `scripts/run-sample.sh`. CI, the publishing workflow and the README use it.
- **Two checks run before every deploy,** in the same run and on the same files:
  - `scripts/check_paths.py` searches every file for drive paths, home folders, the workspace of the runner, the user
    name and the BigQuery project ID. Every pattern first has to find a planted example, so a broken pattern cannot pass
    as a clean site. The project ID is never printed, and it is not known in CI, so that part runs only locally. The user
    name is skipped on GitHub: it is `runner` there, a word in the JavaScript of the site. `/home/` still finds the home
    folder of the runner.
  - `scripts/check_page.py` loads the dashboard 10 times in headless Chromium, because the missing labels of ADR-0007
    depended on timing. Every load needs all 4 charts, all 12 category names with their share, every axis text inside its
    chart, no overlapping legend entries and no error in the console. It also opens the dbt docs once. Two errors are
    accepted there, by their exact addresses: dbt's own page asks for two icons that do not exist.
- **The page loads nothing from other servers.** The check blocks every request to another address, and each one is a
  failure. So the check sees the same page as a visitor, and it does not need a second run with some addresses allowed.
  This needed two changes:
  - Quarto adds RequireJS and jQuery from a CDN as soon as a cell outputs `text/html`, and Plotly's notebook renderer adds
    MathJax. With RequireJS blocked, the page had a JavaScript error. Two statements in `index.qmd` put every chart into
    Markdown as raw HTML instead, and all three are gone.
  - The theme loaded a font from Google, which would give Google the address of every visitor. `fonts.scss` turns it off,
    and the page uses the font of the system.
- **Only `main` is deployed.** Pull requests build and check the site, and deploy nothing. The site is uploaded only after
  both checks, and only the deploy job can write to Pages. A deploy that is running is never cancelled.
- **The workflow runs only when an input of the site changes:** the dashboard, the dbt project, the package, the sample,
  the scripts, the lock file or the workflow itself. It can also be started by hand.

## Consequences
- **A merge to `main` is a publication.** There is no approval step between them.
- The workflow is skipped when none of its files change. As a required check it would block such a pull request forever,
  so it must not be one.
- The page links to `docs/data-quality.md` on GitHub. Visitors get a 404 there until the repository is public.
- From disk the page looks the same, but browsers do not load JavaScript modules from files. The button that enlarges a
  card then has no tooltip and cannot be reached with the keyboard.
- An update of Quarto or Plotly can bring an external file back. The page check then fails.
- **Not checked:** other browsers, narrow screens, whether the numbers are right, whether the committed CSV files are as
  new as the models, links to other sites, and the site after the deploy.

## Rejected alternatives
- Committing the rendered site, or a `gh-pages` branch with it: large files in the history, and drift.
- The dbt docs on the full dataset: CI would have to download it, and the descriptions would be the same.
- An allowlist for the external scripts: the check would then test a page that no visitor sees.
- A fixed pause before the page is measured: too short on a slow runner and wasted time on a fast one. The check waits
  until the charts are drawn and have stopped moving.
- Opening the page from disk for the check: its modules load only with a browser flag that no visitor has set.
