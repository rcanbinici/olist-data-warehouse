# Data of the dashboard

The dashboard reads only these CSV files. They are aggregates of the
[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce).

- **Licence:** the dataset was published by Olist under
  [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The same licence applies to these files, not
  the MIT licence of the code.
- **Changes:** the rows of the dataset were filtered, joined and aggregated by the models in `dbt/models/`.
- **Partly synthetic:** in `rpt_seller_ranking.csv`, `is_synthetic` marks the sellers whose city and state come from the
  synthetic day-2 file. Their orders and revenue are real.
- **Made with** `uv run olist-dw export-reporting`, from the full dataset. Do not edit the files by hand.
