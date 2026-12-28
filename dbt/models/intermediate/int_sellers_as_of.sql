{{ config(materialized='ephemeral', enabled=target.type == 'duckdb') }}

{#
    Ephemeral, because dbt snapshot does not build views: a view would keep the as_of of an earlier run.

    A load date older than the newest version in the snapshot returns no rows. Without this guard, repeating the first
    load date after the second one would record every moved seller as moving back.

    Without as_of, a new snapshot starts with the earliest load date, so that the later ones can still follow. An
    existing snapshot takes the latest one.
#}
{%- set newest_version = "date '1900-01-01'" -%}
{%- set default_load = 'min' -%}
{%- if execute -%}
    {%- set snapshot = adapter.get_relation(
        database=target.database, schema='snapshots', identifier='snap_sellers'
    ) -%}
    {%- if snapshot -%}
        {%- set newest_version = '(select max(history.dbt_valid_from) from ' ~ snapshot ~ ' as history)' -%}
        {%- set default_load = 'max' -%}
    {%- endif -%}
{%- endif -%}

select
    seller_id,
    seller_zip_code_prefix,
    seller_city,
    seller_state,
    _load_date,
    _source_file
from {{ ref('stg_sellers') }}
where
    _load_date >= {{ newest_version }}
    {% if var('as_of', none) -%}
        and _load_date = cast('{{ var("as_of") }}' as date)
    {%- else -%}
        and _load_date = (select {{ default_load }}(loads._load_date) from {{ ref('stg_sellers') }} as loads)
    {%- endif %}
