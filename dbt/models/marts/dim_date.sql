with days as (
    {{ dbt_utils.date_spine(
        datepart="day",
        start_date="cast('2016-01-01' as date)",
        end_date="cast('2021-01-01' as date)"
    ) }}
),

dates as (
    select cast(date_day as date) as date_key
    from days
),

-- The databases number the days of the week differently, so they are counted from a Monday: 1900-01-01.
weekdays as (
    select
        date_key,
        mod({{ dbt.datediff("cast('1900-01-01' as date)", "date_key", "day") }}, 7) + 1 as day_of_week
    from dates
)

select
    date_key,
    day_of_week,
    extract(year from date_key) as year_number,
    extract(quarter from date_key) as quarter_number,
    extract(month from date_key) as month_number,
    extract(day from date_key) as day_of_month,
    day_of_week >= 6 as is_weekend
from weekdays
