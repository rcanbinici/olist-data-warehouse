# Pictures

| File | Shows | Made with | Licence |
|---|---|---|---|
| `dashboard.png` | the top of the dashboard | `scripts/take_screenshots.py` | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) |
| `lineage-fact-orders.png` | the lineage of `fact_orders` in the dbt docs | `scripts/take_screenshots.py` | [MIT](../../LICENSE) |
| `airflow-dag.png` | a run of the DAG in Airflow | by hand | [MIT](../../LICENSE) |

`dashboard.png` shows aggregates of the
[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), so it has
the licence of the dataset.

To take the two screenshots again, build the site and install the browser as described in
[Check the site locally](../running.md#check-the-site-locally). Then:

```bash
uv run --group site-check python scripts/take_screenshots.py
```

The same site gives the same bytes on the same computer. Another computer has other fonts, so its pictures can differ.

After replacing `airflow-dag.png`, remove its metadata. The pixels stay the same:

```bash
uv run python scripts/strip_png.py docs/images/airflow-dag.png
```
