"""Make the small sample of the real Olist rows that CI builds the warehouse from.

The rows are copied byte for byte. A CSV writer would change the quotes and the line endings of the source.
"""

import csv
import hashlib
import io
import json
import random
import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from olist_dw.download import DownloadError, ExpectedFile, verify
from olist_dw.schemas import TABLES

GEOLOCATION_FILE = "olist_geolocation_dataset.csv"
MANIFEST_FILE = "manifest.json"
README_FILE = "README.md"

RANDOM_ORDERS = 1000
SELLERS = 5
# rpt_seller_ranking needs 30 valid orders. The upper limit keeps one very large seller from filling the sample.
SELLER_VALID_ORDERS = 30
SELLER_ALL_ORDERS = 40
CUSTOMERS_PER_BUCKET = 5
# The reporting window of dbt/dbt_project.yml.
REPORTING_START = "2017-01-01"
REPORTING_END = "2018-08-31"

# The limit of the hook check-added-large-files, and a limit for the whole folder.
MAX_FILE_BYTES = 500 * 1024
MAX_FOLDER_BYTES = 2 * 1024 * 1024

# The characters of the macro dq_malformed_seller_cities.
MALFORMED_CITY = re.compile("[0-9@,/\\\\\u00b4\ufffd]")
SIZE_COLUMNS = ("product_weight_g", "product_length_cm", "product_height_cm", "product_width_cm")

README = """\
# Sample of the Olist dataset

A small part of the
[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce). CI builds
the warehouse from it.

- **These are real rows of the dataset, not synthetic data.** They were selected and copied without any change.
- **Licence:** the dataset was published by Olist under
  [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The same licence applies to this sample.
- **Made with** `uv run olist-dw make-sample --seed {seed}`, from the complete files. Do not edit the files by hand:
  `manifest.json` has the size and the SHA-256 of each one.

[ADR-0008](../../../docs/adr/0008-continuous-integration.md) explains how the rows are selected.
"""

type Row = dict[str, str]
type Tables = Mapping[str, list[tuple[Row, bytes]]]


class SampleError(Exception):
    """A sample that cannot be made, for a reason the user can act on."""


@dataclass(frozen=True)
class SampleFile:
    name: str
    rows: int
    content: bytes


def split_records(name: str, data: bytes) -> Iterator[bytes]:
    """Split a CSV file into its records, with their line endings. A quoted field can contain line breaks."""
    record = b""
    for line in io.BytesIO(data):
        record += line
        # Inside a quoted field the number of quotes so far is odd. An escaped quote counts as two.
        if record.count(b'"') % 2 == 0:
            yield record
            record = b""
    if record:
        raise SampleError(f"{name}: the file ends inside a quoted field. Nothing was written.")


def read_rows(name: str, data: bytes) -> Iterator[tuple[Row, bytes]]:
    """Return every row as parsed values together with its original bytes."""
    records = split_records(name, data)
    next(records)  # The header, which DictReader takes for the column names.
    # utf-8-sig drops the byte order mark, if there is one. strict: both ways of reading must find the same rows.
    parsed = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    # The records come first, so that their error message is the one for a file that ends too early.
    return ((row, record) for record, row in zip(records, parsed, strict=True))


def find_problem_orders(tables: Tables) -> dict[str, set[str]]:
    """Return the orders behind the findings of every data-quality check: the macros in dbt/macros/quality."""
    orders = {row["order_id"]: row for row, _ in tables["orders"]}
    products = {row["product_id"]: row for row, _ in tables["products"]}
    sellers = {row["seller_id"]: row for row, _ in tables["sellers"]}
    translated = {row["product_category_name"] for row, _ in tables["category_translation"]}
    items = [row for row, _ in tables["order_items"]]
    payments = [row for row, _ in tables["order_payments"]]
    reviews = [row for row, _ in tables["order_reviews"]]

    found: dict[str, set[str]] = defaultdict(set)

    def check(name: str, order_id: str, problem: object) -> None:
        if problem:
            found[name].add(order_id)

    with_items = {item["order_id"] for item in items}
    with_payment = {payment["order_id"] for payment in payments}
    for order_id, order in orders.items():
        status = order["order_status"]
        # Text in the form YYYY-MM-DD HH:MM:SS sorts like the time it stands for. A missing time is empty.
        purchase, approval = order["order_purchase_timestamp"], order["order_approved_at"]
        carrier, delivery = order["order_delivered_carrier_date"], order["order_delivered_customer_date"]
        delivered = status == "delivered"
        without_items = order_id not in with_items and status not in ("unavailable", "canceled")
        check("orders_without_items", order_id, without_items)
        check("orders_without_payment", order_id, order_id not in with_payment)
        check("delivered_orders_without_delivery_date", order_id, delivered and not delivery)
        check("delivered_orders_without_approval", order_id, delivered and not approval)
        check("delivered_orders_without_carrier_date", order_id, delivered and not carrier)
        check("canceled_orders_with_delivery_date", order_id, status == "canceled" and delivery)
        check("carrier_before_purchase", order_id, carrier and carrier < purchase)
        check("carrier_before_approval", order_id, carrier and purchase <= carrier < approval)
        check("delivered_before_carrier", order_id, delivery and delivery < carrier)

    for item in items:
        order_id = item["order_id"]
        product, seller = products[item["product_id"]], sellers[item["seller_id"]]
        category = product["product_category_name"]
        purchase_day = day(orders[order_id]["order_purchase_timestamp"])
        limit_is_far = (day(item["shipping_limit_date"]) - purchase_day).days > 180
        check("shipping_limit_far_after_purchase", order_id, limit_is_far)
        check("products_without_category", order_id, not category)
        check("products_without_weight_or_size", order_id, any(int(product[name] or 0) == 0 for name in SIZE_COLUMNS))
        check("categories_without_translation", order_id, category and category not in translated)
        check("malformed_seller_cities", order_id, MALFORMED_CITY.search(seller["seller_city"]))

    for payment in payments:
        order_id, undefined = payment["order_id"], payment["payment_type"] == "not_defined"
        check("payments_with_zero_value", order_id, float(payment["payment_value"]) == 0 and not undefined)
        check("payments_with_zero_installments", order_id, int(payment["payment_installments"]) == 0)
        check("payments_with_undefined_type", order_id, undefined)

    for review in reviews:
        order_id = review["order_id"]
        purchase_day = day(orders[order_id]["order_purchase_timestamp"])
        check("reviews_before_purchase", order_id, day(review["review_creation_date"]) < purchase_day)

    return dict(found)


def day(timestamp: str) -> date:
    return date.fromisoformat(timestamp[:10])


def is_reported(order: Row) -> bool:
    """Say whether the reporting layer counts the order: the macro is_reported_order."""
    in_window = REPORTING_START <= order["order_purchase_timestamp"][:10] <= REPORTING_END
    return in_window and order["order_status"] not in ("canceled", "unavailable")


def select_orders(tables: Tables, seed: int, random_orders: int = RANDOM_ORDERS) -> set[str]:
    """Choose the orders of the sample. The rules are in ADR-0008."""
    generator = random.Random(seed)

    def pick(candidates: Collection[str], count: int) -> list[str]:
        # Sorted first: the iteration order of a set of strings changes between runs.
        return generator.sample(sorted(candidates), min(count, len(candidates)))

    orders = {row["order_id"]: row for row, _ in tables["orders"]}
    reported = {order_id for order_id, order in orders.items() if is_reported(order)}
    selected = set(pick(orders, random_orders))

    for _, order_ids in sorted(find_problem_orders(tables).items()):
        selected.update(pick(order_ids, 1))

    orders_of_seller = group((row["seller_id"], row["order_id"]) for row, _ in tables["order_items"])
    ranked_sellers = {
        seller
        for seller, order_ids in orders_of_seller.items()
        if len(order_ids & reported) >= SELLER_VALID_ORDERS and len(order_ids) <= SELLER_ALL_ORDERS
    }
    for seller in pick(ranked_sellers, SELLERS):
        selected |= orders_of_seller[seller]

    # customer_unique_id is the person. Every order has its own customer_id.
    person = {row["customer_id"]: row["customer_unique_id"] for row, _ in tables["customers"]}
    orders_of_person = group((person[order["customer_id"]], order_id) for order_id, order in orders.items())
    # The buckets of rpt_repeat_customers; the largest one is "4+".
    buckets = group((min(len(order_ids & reported), 4), name) for name, order_ids in orders_of_person.items())
    for size in (2, 3, 4):
        for name in pick(buckets.get(size, set()), CUSTOMERS_PER_BUCKET):
            selected |= orders_of_person[name]
    return selected


def group[K](pairs: Iterable[tuple[K, str]]) -> dict[K, set[str]]:
    groups: dict[K, set[str]] = defaultdict(set)
    for key, value in pairs:
        groups[key].add(value)
    return dict(groups)


def make_sample(raw: Path, manifest: Iterable[ExpectedFile], seed: int) -> list[SampleFile]:
    """Build the files of the sample from the verified source files."""
    try:
        verify(raw, list(manifest))
    except DownloadError as error:
        raise SampleError(f"{error}\nGet the files with: olist-dw download") from error

    sources = {table.name: (raw / table.source_file).read_bytes() for table in TABLES}
    tables = {table.name: list(read_rows(table.source_file, sources[table.name])) for table in TABLES}

    order_ids = select_orders(tables, seed)
    kept = {"orders": keep(tables["orders"], "order_id", order_ids)}
    for name in ("order_items", "order_payments", "order_reviews"):
        kept[name] = keep(tables[name], "order_id", order_ids)
    for name, column, referring in (
        ("customers", "customer_id", "orders"),
        ("products", "product_id", "order_items"),
        ("sellers", "seller_id", "order_items"),
    ):
        kept[name] = keep(tables[name], column, {row[column] for row, _ in kept[referring]})
    kept["category_translation"] = tables["category_translation"]

    files = [sample_file(table.source_file, sources[table.name], kept[table.name]) for table in TABLES]
    prefixes = {row["customer_zip_code_prefix"] for row, _ in kept["customers"]}
    prefixes |= {row["seller_zip_code_prefix"] for row, _ in kept["sellers"]}
    geolocation = (raw / GEOLOCATION_FILE).read_bytes()
    files.append(
        sample_file(GEOLOCATION_FILE, geolocation, first_per_prefix(read_rows(GEOLOCATION_FILE, geolocation), prefixes))
    )
    return sorted(files, key=lambda file: file.name)


def keep(rows: Iterable[tuple[Row, bytes]], column: str, values: Collection[str]) -> list[tuple[Row, bytes]]:
    return [(row, record) for row, record in rows if row[column] in values]


def first_per_prefix(rows: Iterable[tuple[Row, bytes]], prefixes: Collection[str]) -> list[tuple[Row, bytes]]:
    """Return the first row of every zip code prefix. No model reads this file, and all rows would be too large."""
    missing = set(prefixes)
    first = []
    for row, record in rows:
        if (prefix := row["geolocation_zip_code_prefix"]) in missing:
            missing.remove(prefix)
            first.append((row, record))
    return first


def sample_file(name: str, source: bytes, rows: list[tuple[Row, bytes]]) -> SampleFile:
    header = next(split_records(name, source))
    return SampleFile(name, len(rows), header + b"".join(record for _, record in rows))


def write_sample(files: Iterable[SampleFile], folder: Path, seed: int) -> None:
    """Write the files with their manifest and a README, unless they are too large for the repository."""
    contents = {file.name: file.content for file in files}
    manifest = [
        {"name": name, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        for name, content in contents.items()
    ]
    contents[MANIFEST_FILE] = (json.dumps(manifest, indent=2) + "\n").encode()
    contents[README_FILE] = README.format(seed=seed).encode()

    problems = [
        f"{name}: {len(content)} bytes, more than {MAX_FILE_BYTES}"
        for name, content in contents.items()
        if len(content) > MAX_FILE_BYTES
    ]
    total = sum(map(len, contents.values()))
    if total > MAX_FOLDER_BYTES:
        problems.append(f"The whole sample: {total} bytes, more than {MAX_FOLDER_BYTES}")
    if problems:
        raise SampleError("\n".join([*problems, "The sample is too large for the repository. Nothing was written."]))

    folder.mkdir(parents=True, exist_ok=True)
    for name, content in contents.items():
        (folder / name).write_bytes(content)
