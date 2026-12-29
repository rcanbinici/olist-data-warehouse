# Data quality

What the Olist source data gets wrong, how much of it, and what guards it. All counts were measured on 2026-12-29 on the
load of 2018-10-18. The reasons for this design are in [ADR-0005](adr/0005-data-quality.md).

## How it works

Every known problem is a **check**: a query that returns the problem rows, and a threshold, which is today's number of
them. The rows stay in the models. A check has four parts with the same name:

- the query, a macro in `dbt/macros/quality/` (with the prefix `dq_`)
- the test in `dbt/tests/quality/`, which runs the query
- the threshold in the variable `dq_thresholds` in `dbt/dbt_project.yml`
- one row in the table `dq_findings`, which counts the same query

| Findings | Status in `dq_findings` | Test | `dbt build` |
|---|---|---|---|
| above the threshold | `new` | fails | ends with exit code 1 |
| equal to the threshold | `known` | warns | passes |
| below the threshold, also 0 | `improved` | warns, or passes with 0 | passes |
| 0, and the threshold is 0 | `ok` | passes | passes |

When a check fails, the marts and `dq_findings` are still built, with the new problem rows in them. The exit code says
that something is wrong, and `dq_findings` says what.

A threshold is a number, not a list of rows: if one known row is corrected and a new one appears, the count stays the
same and the check does not notice.

## The checks

| Check | Threshold | One finding is | Why the rows stay |
|---|---|---|---|
| `orders_without_items` | 8 | an order that is neither unavailable nor canceled and has no items (5 created, 2 invoiced, 1 shipped) | The orders are real. `fact_orders` gives them an `item_count` and totals of 0. |
| `orders_without_payment` | 1 | an order without a payment, delivered in 2016 | The sale is real. Its `payment_total` is null, not 0. |
| `delivered_orders_without_delivery_date` | 8 | a delivered order without a delivery date | The sale is real. `delivery_days` is null, so averages leave it out. |
| `delivered_orders_without_approval` | 14 | a delivered order without an approval time | No measure uses the approval time. |
| `delivered_orders_without_carrier_date` | 2 | a delivered order without the date of the handover to the carrier | No measure uses the carrier date. |
| `canceled_orders_with_delivery_date` | 6 | a canceled order with a delivery date | The source does not say which of the two is wrong. Filter on `order_status` to leave them out. |
| `carrier_before_purchase` | 166 | an order handed to the carrier before it was placed | `delivery_days` counts from the purchase to the delivery and is not affected. |
| `carrier_before_approval` | 1,193 | an order handed to the carrier after the purchase, but before the approval | As above. |
| `delivered_before_carrier` | 23 | an order delivered before it was handed to the carrier | As above. |
| `shipping_limit_far_after_purchase` | 4 | an item with a shipping limit more than 180 days after the purchase; all 4 are almost 3 years later | The items were ordered. `dim_date` reaches to the end of 2020 so that these dates have a match. |
| `payments_with_zero_value` | 6 | a payment of 0, all of them vouchers | They add nothing to `payment_total`. |
| `payments_with_zero_installments` | 2 | a credit card payment with 0 installments | The value is there, and the marts do not use the installments. |
| `payments_with_undefined_type` | 3 | a payment of the type `not_defined`; all 3 have the value 0 and belong to canceled orders | They add nothing to `payment_total`. |
| `reviews_before_purchase` | 64 | a review created before the day of the purchase; 57 belong to canceled orders | The score is there. The latest review of an order is chosen by its answer time, not by this date. |
| `products_without_category` | 610 | a product without a category; the same products have no name length, description length and number of photos | They were sold. `dim_product` shows the category as `unknown`. |
| `products_without_weight_or_size` | 6 | a product whose weight or a dimension is missing (2) or 0 (4) | They were sold, and no measure uses weight or size. |
| `categories_without_translation` | 2 | a category without an English name (`pc_gamer` and `portateis_cozinha_e_preparadores_de_alimentos`), used by 13 products | `dim_product` keeps the Portuguese name. |
| `malformed_seller_cities` | 22 | a seller whose city has a digit, one of `@ , / \ ´` or the replacement character U+FFFD, such as `sp / sp` or `04482255` | The state is always valid. Group by state rather than by city. |

No row is counted for two reasons where one explains the other: `carrier_before_approval` leaves out the orders of
`carrier_before_purchase`, and `payments_with_zero_value` leaves out the payments of undefined type. The synthetic day-2
sellers are not checked for malformed cities, because their cities are copies of real ones.

Problems that do not exist today have an ordinary test that fails with the first row: for example a review score outside
1 to 5, a negative price, a payment for an unknown order, or a delivery before the purchase.

## Measured, but not a problem

- **Unavailable and canceled orders without items: 767.** 603 are unavailable and 164 canceled. An order that was never
  fulfilled can be without items, so `orders_without_items` leaves these two statuses out.
- **Free freight: 383 items.** A freight value of 0 is plausible as an offer of the seller.
- **Freight above the price: 4,124 items.** This is plausible for cheap items; the lowest price is 0.85.
- **Orders without a review: 768.** A review is optional.
- **Payment numbers that start at 2: 80 orders.** 79 of them have items, and there the payments match the price plus
  freight to the cent or within one cent. No payment seems to be missing; only the numbering has a gap.
- **People with orders in several states: 39.** This is plausible: people move or send gifts. `dim_customer` has the
  location of the latest order.
- **Review IDs used for several orders: 789 IDs in 1,603 rows.** The key of a review is `review_id` with `order_id`.

### Payments compared with price plus freight

98,665 orders have both items and payments. For 98,089 of them the two totals are equal, and for 273 they differ by
exactly 0.01. The other 303 (0.31%) differ by more:

| | Orders | Median | 95th percentile | Largest |
|---|---|---|---|---|
| Paid more | 264 | 6.48 | 34.67 | 182.81 |
| Paid less | 39 | 0.04 | 17.03 | 51.62 |

- **Paid more looks like interest.** 246 of the 264 are credit card payments in several installments, and the difference
  grows with their number: a median of 3.5% with 2 installments and 13% with 10. The source has no column for interest,
  so this is an interpretation.
- **Paid less is mostly small.** 20 of the 39 are short by 0.05 or less, and 2 by up to 1.00. The other **17 are short
  by more than 1.00, and nothing in the data explains them.**

A difference can be legitimate, so there is no check. `fact_orders` has both totals. Use `items_total` and
`freight_total` for the value of the goods and `payment_total` for what was paid.

## Reading `dq_findings`

```bash
uv run python -c "import duckdb; duckdb.connect('data/warehouse.duckdb', read_only=True).sql('select status, check_name, finding_count, threshold from marts.dq_findings order by status, check_name').show(max_rows=50)"
```

On Windows, run `export PYTHONUTF8=1` first: the table is drawn with characters that many consoles cannot encode. Look
at `new` first, then at `improved`. On BigQuery the table is `olist_marts.dq_findings`.

## When a check fails

1. Read the number of findings and the threshold in `dq_findings` or in the message of the test.
2. Look at the rows. The message names the compiled query of the test, which returns them.
3. Decide what they are:
   - An error in the pipeline, such as a load or a model that lost rows: correct it. The threshold stays.
   - A new problem in the source that has to be accepted: raise the threshold, as described below.

## Changing a threshold

The thresholds are in `dq_thresholds` in `dbt/dbt_project.yml`.

- **Lower it after `improved`.** Set it to the new count. Until then there is headroom: new problem rows up to the old
  threshold would pass unnoticed. A check whose problem is gone stays `improved` as well. It reaches `ok` only when its
  threshold is lowered to 0.
- **Raise it only with a reason and the date.** Write both as a comment next to the number, and update the table above.

## The guards

A check has parts in several places, so two tests make sure that none is forgotten:

- `tests/test_dbt_quality_checks.py` compares the files in `dbt/tests/quality/` with the names in `dq_thresholds`. It is
  a pytest, so it needs no database and runs in CI.
- `dbt/tests/dq_findings_match_thresholds.sql` compares the names in the table `dq_findings` with those in
  `dq_thresholds`. It runs with `dbt build`.

A test or a row in `dq_findings` without a threshold does not even compile: dbt stops and names the missing entry.
