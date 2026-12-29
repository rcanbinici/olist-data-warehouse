"""The tables of the bronze layer: the source file of each one and the columns it must have.

olist_geolocation_dataset.csv is downloaded but not ingested: it lists many coordinates per zip code prefix, and no
planned model needs them.
"""

from dataclasses import dataclass

# The loads into the raw tables add this column: the UTC instant of the load run. Bronze does not have it.
INGESTED_AT = "_ingested_at"


@dataclass(frozen=True)
class Table:
    name: str
    source_file: str
    columns: tuple[str, ...]


SELLERS = Table(
    "sellers",
    "olist_sellers_dataset.csv",
    ("seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"),
)

TABLES = (
    Table(
        "customers",
        "olist_customers_dataset.csv",
        ("customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city", "customer_state"),
    ),
    Table(
        "orders",
        "olist_orders_dataset.csv",
        (
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ),
    ),
    Table(
        "order_items",
        "olist_order_items_dataset.csv",
        (
            "order_id",
            "order_item_id",
            "product_id",
            "seller_id",
            "shipping_limit_date",
            "price",
            "freight_value",
        ),
    ),
    Table(
        "order_payments",
        "olist_order_payments_dataset.csv",
        ("order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"),
    ),
    Table(
        "order_reviews",
        "olist_order_reviews_dataset.csv",
        (
            "review_id",
            "order_id",
            "review_score",
            "review_comment_title",
            "review_comment_message",
            "review_creation_date",
            "review_answer_timestamp",
        ),
    ),
    Table(
        "products",
        "olist_products_dataset.csv",
        (
            "product_id",
            "product_category_name",
            # "lenght" is the spelling of the source; bronze keeps it and staging renames it.
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ),
    ),
    SELLERS,
    Table(
        "category_translation",
        "product_category_name_translation.csv",
        ("product_category_name", "product_category_name_english"),
    ),
)
