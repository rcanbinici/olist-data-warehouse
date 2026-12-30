import csv
import io
import json
from pathlib import Path

import polars as pl
import pytest
import yaml

from olist_dw import cli, sample
from olist_dw.download import ExpectedFile, file_sha256
from olist_dw.sample import (
    GEOLOCATION_FILE,
    Row,
    SampleError,
    SampleFile,
    find_problem_orders,
    read_rows,
    select_orders,
    split_records,
    write_sample,
)
from olist_dw.schemas import TABLES

RAW = Path("data/raw/olist")
OUTPUT = Path("sample")
PROJECT = yaml.safe_load((Path(__file__).parents[1] / "dbt/dbt_project.yml").read_text(encoding="utf-8"))

type Dataset = dict[str, list[tuple[Row, bytes]]]

REVIEWS = "olist_order_reviews_dataset.csv"
TRANSLATION = "product_category_name_translation.csv"
# One record with line breaks, an escaped quote and a comma inside its quotes.
REVIEW_RECORD = b'"r1","o1",5,"","line one\r\nline ""two"", end\r\n","2018-01-20 00:00:00","2018-01-21 00:00:00"\r\n'


def empty_dataset() -> Dataset:
    dataset: Dataset = {table.name: [] for table in TABLES}
    dataset["category_translation"].append(
        ({"product_category_name": "pet", "product_category_name_english": "pets"}, b"")
    )
    return dataset


def add_order(dataset: Dataset, order_id: str, *, person: str | None = None, seller: str = "s", **order: str) -> None:
    """Add an order without any problem, with its own customer, product, item, payment and review."""
    rows: dict[str, Row] = {
        "orders": {
            "order_id": order_id,
            "customer_id": f"c-{order_id}",
            "order_status": "delivered",
            "order_purchase_timestamp": "2018-01-10 10:00:00",
            "order_approved_at": "2018-01-10 11:00:00",
            "order_delivered_carrier_date": "2018-01-11 10:00:00",
            "order_delivered_customer_date": "2018-01-15 10:00:00",
            "order_estimated_delivery_date": "2018-01-20 00:00:00",
            **order,
        },
        "customers": {
            "customer_id": f"c-{order_id}",
            "customer_unique_id": person or f"person-{order_id}",
            "customer_zip_code_prefix": "01310",
            "customer_city": "sao paulo",
            "customer_state": "SP",
        },
        "order_items": {
            "order_id": order_id,
            "order_item_id": "1",
            "product_id": f"p-{order_id}",
            "seller_id": seller,
            "shipping_limit_date": "2018-01-12 10:00:00",
            "price": "10.00",
            "freight_value": "1.00",
        },
        "order_payments": {
            "order_id": order_id,
            "payment_sequential": "1",
            "payment_type": "credit_card",
            "payment_installments": "1",
            "payment_value": "11.00",
        },
        "order_reviews": {
            "review_id": f"r-{order_id}",
            "order_id": order_id,
            "review_score": "5",
            "review_comment_title": "",
            "review_comment_message": "",
            "review_creation_date": "2018-01-16 00:00:00",
            "review_answer_timestamp": "2018-01-17 10:00:00",
        },
        "products": {
            "product_id": f"p-{order_id}",
            "product_category_name": "pet",
            "product_name_lenght": "10",
            "product_description_lenght": "10",
            "product_photos_qty": "1",
            "product_weight_g": "100",
            "product_length_cm": "10",
            "product_height_cm": "10",
            "product_width_cm": "10",
        },
    }
    for table, row in rows.items():
        dataset[table].append((row, b""))
    if all(row["seller_id"] != seller for row, _ in dataset["sellers"]):
        location = {"seller_zip_code_prefix": "20031", "seller_city": "rio de janeiro", "seller_state": "RJ"}
        dataset["sellers"].append(({"seller_id": seller, **location}, b""))


# Every check with a change that makes it find the order. None removes the row.
PROBLEMS: dict[str, tuple[str, Row | None]] = {
    "orders_without_items": ("order_items", None),
    "orders_without_payment": ("order_payments", None),
    "delivered_orders_without_delivery_date": ("orders", {"order_delivered_customer_date": ""}),
    "delivered_orders_without_approval": ("orders", {"order_approved_at": ""}),
    "delivered_orders_without_carrier_date": ("orders", {"order_delivered_carrier_date": ""}),
    "canceled_orders_with_delivery_date": ("orders", {"order_status": "canceled"}),
    "carrier_before_purchase": ("orders", {"order_delivered_carrier_date": "2018-01-10 09:59:59"}),
    "carrier_before_approval": ("orders", {"order_delivered_carrier_date": "2018-01-10 10:00:00"}),
    "delivered_before_carrier": ("orders", {"order_delivered_customer_date": "2018-01-11 09:59:59"}),
    "shipping_limit_far_after_purchase": ("order_items", {"shipping_limit_date": "2018-07-10 00:00:00"}),
    "payments_with_zero_value": ("order_payments", {"payment_value": "0.00"}),
    "payments_with_zero_installments": ("order_payments", {"payment_installments": "0"}),
    "payments_with_undefined_type": ("order_payments", {"payment_type": "not_defined", "payment_value": "0.00"}),
    "reviews_before_purchase": ("order_reviews", {"review_creation_date": "2018-01-09 00:00:00"}),
    "products_without_category": ("products", {"product_category_name": ""}),
    "products_without_weight_or_size": ("products", {"product_height_cm": ""}),
    "categories_without_translation": ("products", {"product_category_name": "pc_gamer"}),
    "malformed_seller_cities": ("sellers", {"seller_city": "sp / sp"}),
}

NO_PROBLEMS: list[tuple[str, Row | None]] = [
    ("orders", {"order_delivered_carrier_date": "2018-01-10 11:00:00"}),
    ("order_items", {"shipping_limit_date": "2018-07-09 23:59:59"}),  # 180 days
    ("order_reviews", {"review_creation_date": "2018-01-10 00:00:00"}),  # The day of the purchase
    ("sellers", {"seller_city": "são joão d'oeste"}),
]


def change_last_row(dataset: Dataset, table: str, change: Row | None) -> None:
    row, record = dataset[table].pop()
    if change is not None:
        dataset[table].append(({**row, **change}, record))


def test_every_known_problem_has_a_rule() -> None:
    assert PROBLEMS.keys() == PROJECT["vars"]["dq_thresholds"].keys()


def test_the_reporting_window_is_that_of_dbt() -> None:
    window = PROJECT["vars"]["reporting_start"], PROJECT["vars"]["reporting_end"]

    assert window == (sample.REPORTING_START, sample.REPORTING_END)


@pytest.mark.parametrize("check", PROBLEMS)
def test_each_check_finds_its_order_and_selects_it(check: str) -> None:
    dataset = empty_dataset()
    add_order(dataset, "clean", seller="clean-seller")
    add_order(dataset, "problem")
    change_last_row(dataset, *PROBLEMS[check])

    assert find_problem_orders(dataset) == {check: {"problem"}}
    assert select_orders(dataset, 42, random_orders=0) == {"problem"}


@pytest.mark.parametrize(("table", "change"), NO_PROBLEMS)
def test_values_at_the_limit_are_not_a_problem(table: str, change: Row) -> None:
    dataset = empty_dataset()
    add_order(dataset, "clean")
    change_last_row(dataset, table, change)

    assert find_problem_orders(dataset) == {}


def test_all_orders_of_sellers_for_the_ranking_are_selected() -> None:
    dataset = empty_dataset()
    for number in range(30):
        add_order(dataset, f"ranked-{number}", seller="ranked")
    add_order(dataset, "ranked-outside-the-window", seller="ranked", order_purchase_timestamp="2016-12-31 23:59:59")
    for number in range(29):
        add_order(dataset, f"small-{number}", seller="small")
    add_order(dataset, "small-unavailable", seller="small", order_status="unavailable")
    for number in range(41):
        add_order(dataset, f"large-{number}", seller="large")

    selected = select_orders(dataset, 42, random_orders=0)

    assert selected == {f"ranked-{number}" for number in range(30)} | {"ranked-outside-the-window"}


def test_all_orders_of_repeat_customers_are_selected() -> None:
    dataset = empty_dataset()
    for person, count in {"one": 1, "two": 2, "three": 3, "five": 5}.items():
        for number in range(count):
            add_order(dataset, f"{person}-{number}", person=person)
    add_order(dataset, "two-unavailable", person="two", order_status="unavailable")
    add_order(dataset, "one-unavailable", person="one", order_status="unavailable")

    selected = select_orders(dataset, 42, random_orders=0)

    assert {order_id.split("-")[0] for order_id in selected} == {"two", "three", "five"}
    assert len(selected) == 2 + 3 + 5 + 1


def test_the_choice_depends_on_the_seed_and_not_on_the_order_of_the_rows() -> None:
    dataset = empty_dataset()
    for number in range(50):
        add_order(dataset, f"o{number}")
    turned = {name: rows[::-1] for name, rows in dataset.items()}

    assert select_orders(dataset, 42, random_orders=10) == select_orders(turned, 42, random_orders=10)
    assert select_orders(dataset, 42, random_orders=10) != select_orders(dataset, 43, random_orders=10)


def test_records_with_line_breaks_crlf_and_a_byte_order_mark_keep_their_bytes() -> None:
    header = b'\xef\xbb\xbf"id","text"\r\n'
    records = [b'1,"a\r\nb ""c""\r\n\r\nd"\r\n', b"2,plain\r\n", b'3,"no newline at the end"']
    data = header + b"".join(records)

    assert list(split_records("file.csv", data)) == [header, *records]
    rows = list(read_rows("file.csv", data))
    assert [record for _, record in rows] == records
    assert rows[0][0] == {"id": "1", "text": 'a\r\nb "c"\r\n\r\nd'}


@pytest.mark.parametrize("last_record", [b'2,"never closed\r\n', b'2,"never closed'])
def test_a_file_that_ends_inside_a_quoted_field_is_refused(last_record: bytes) -> None:
    rows = read_rows("file.csv", b'id,text\r\n1,"closed"\r\n' + last_record)

    assert next(rows)[0] == {"id": "1", "text": "closed"}
    with pytest.raises(SampleError, match="file.csv: the file ends inside a quoted field"):
        next(rows)


@pytest.fixture
def raw_files(monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    """The nine source files with three orders, one of them without a problem, and a manifest that matches them."""
    dataset = empty_dataset()
    add_order(dataset, "o0", seller="s0")
    add_order(dataset, "o1", seller="s1")
    add_order(dataset, "o2", seller="s2")
    contents = {}
    for table in TABLES:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, table.columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(row for row, _ in dataset[table.name])
        contents[table.source_file] = buffer.getvalue().encode()
    contents[REVIEWS] = contents[REVIEWS].split(b"\n")[0] + b"\r\n" + REVIEW_RECORD
    contents[TRANSLATION] = b"\xef\xbb\xbfproduct_category_name,product_category_name_english\r\npet,pets\r\nbebes,baby"
    contents[GEOLOCATION_FILE] = (
        b'"geolocation_zip_code_prefix",geolocation_lat\n"01310",1\n"01310",2\n"99999",3\n"20031",4\n'
    )
    RAW.mkdir(parents=True)
    for name, content in contents.items():
        (RAW / name).write_bytes(content)
    manifest = [ExpectedFile(name, len(content), file_sha256(RAW / name)) for name, content in contents.items()]
    monkeypatch.setattr(cli, "load_manifest", lambda path=None: read_manifest(path) if path else manifest)
    # A fixed choice, because these tests are about the rows that follow the orders and not about the rules.
    monkeypatch.setattr(sample, "select_orders", lambda _tables, seed: {"o1"} if seed == 42 else {"o0", "o1"})
    return contents


def read_manifest(path: Path) -> list[ExpectedFile]:
    return [ExpectedFile(**entry) for entry in json.loads(path.read_text(encoding="utf-8"))]


def read_folder(folder: Path) -> dict[str, bytes]:
    return {file.name: file.read_bytes() for file in folder.iterdir()}


def test_command_writes_the_rows_that_belong_to_the_orders(raw_files: dict[str, bytes]) -> None:
    assert cli.main(["make-sample", "--output-dir", str(OUTPUT)]) == 0

    files = read_folder(OUTPUT)
    assert files.keys() == raw_files.keys() | {"manifest.json", "README.md"}
    for name, column, expected in (
        ("olist_orders_dataset.csv", "order_id", "o1"),
        ("olist_order_items_dataset.csv", "order_id", "o1"),
        ("olist_order_payments_dataset.csv", "order_id", "o1"),
        ("olist_customers_dataset.csv", "customer_id", "c-o1"),
        ("olist_products_dataset.csv", "product_id", "p-o1"),
        ("olist_sellers_dataset.csv", "seller_id", "s1"),
    ):
        assert [row[column] for row, _ in read_rows(name, files[name])] == [expected], name
        assert files[name].splitlines()[0] == raw_files[name].splitlines()[0]
    # Every review here belongs to the order, and the translation is always copied whole.
    assert files[REVIEWS] == raw_files[REVIEWS]
    assert files[TRANSLATION] == raw_files[TRANSLATION]
    assert files[GEOLOCATION_FILE] == b'"geolocation_zip_code_prefix",geolocation_lat\n"01310",1\n"20031",4\n'


def test_the_manifest_matches_the_files(raw_files: dict[str, bytes]) -> None:
    cli.main(["make-sample", "--output-dir", str(OUTPUT)])

    manifest = read_manifest(OUTPUT / "manifest.json")
    assert {file.name for file in manifest} == raw_files.keys()
    for file in manifest:
        assert (file.size, file.sha256) == ((OUTPUT / file.name).stat().st_size, file_sha256(OUTPUT / file.name))


def test_the_same_seed_gives_the_same_bytes(raw_files: dict[str, bytes]) -> None:
    for folder, seed in (("first", "42"), ("second", "42"), ("other", "43")):
        assert cli.main(["make-sample", "--output-dir", folder, "--seed", seed]) == 0

    assert read_folder(Path("first")) == read_folder(Path("second"))
    assert read_folder(Path("first")) != read_folder(Path("other"))
    assert "--seed 43" in Path("other/README.md").read_text(encoding="utf-8")


def test_the_sample_goes_through_download_and_ingest(
    raw_files: dict[str, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    cli.main(["make-sample", "--output-dir", str(OUTPUT)])
    monkeypatch.setenv("OLIST_MANIFEST", str(OUTPUT / "manifest.json"))
    monkeypatch.setenv("OLIST_DATA_DIR", "run")

    assert cli.main(["download", "--from-dir", str(OUTPUT)]) == 0
    assert cli.main(["ingest", "--load-date", "2018-10-18"]) == 0

    reviews = pl.read_parquet("run/bronze/order_reviews/load_date=2018-10-18/part-0.parquet", hive_partitioning=False)
    assert reviews["review_comment_message"].to_list() == ['line one\r\nline "two", end\r\n']
    assert read_folder(RAW) == raw_files
    assert not Path("data/bronze").exists()


def test_damaged_source_files_are_refused(raw_files: dict[str, bytes], capsys: pytest.CaptureFixture[str]) -> None:
    (RAW / REVIEWS).write_bytes(b"damaged")

    assert cli.main(["make-sample", "--output-dir", str(OUTPUT)]) == 1

    message = capsys.readouterr().err
    assert REVIEWS in message
    assert "olist-dw download" in message
    assert not OUTPUT.exists()


@pytest.mark.parametrize(
    ("sizes", "message"),
    [([500 * 1024 + 1], "0.csv: 512001 bytes, more than 512000"), ([500 * 1024] * 5, "The whole sample: ")],
)
def test_a_sample_that_is_too_large_is_not_written(sizes: list[int], message: str) -> None:
    files = [SampleFile(f"{number}.csv", 1, b"x" * size) for number, size in enumerate(sizes)]

    with pytest.raises(SampleError, match=message):
        write_sample(files, OUTPUT, 42)

    assert not OUTPUT.exists()
