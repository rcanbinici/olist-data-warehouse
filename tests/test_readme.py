"""The numbers in the README are those of the committed files that the dashboard reads."""

import csv
from pathlib import Path

ROOT = Path(__file__).parents[1]


def read(table: str) -> list[dict[str, str]]:
    with (ROOT / f"dashboard/data/{table}.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_the_results_in_the_readme_match_the_dashboard() -> None:
    kpis = read("rpt_kpis")[0]
    expected = [
        f"**{int(kpis['valid_orders']):,} orders**",
        f"**R$ {float(kpis['gmv']) / 1e6:.1f} million**",
        f"**{float(kpis['on_time_rate']):.1%} arrived on time.**",
        f"took {float(kpis['median_delivery_days']):.0f} days or less",
        f"**{float(kpis['repeat_customer_rate']):.1%} of the customers came back**",
        f"**{len(read('dq_findings'))} known problems**",
    ]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert [text for text in expected if text not in readme] == []
