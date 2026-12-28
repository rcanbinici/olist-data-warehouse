{#
    Reads the given columns of every row, so that a value that does not fit fails the build. A view casts nothing until a
    query reads the column, and no other model reads all of them. min > max is never true: the test fails only through
    the error of a cast.
#}
{% test casts_every_row(model, columns) %}

with extremes as (
    select
        {% for column in columns -%}
            min({{ column }}) as min_{{ loop.index }},
            max({{ column }}) as max_{{ loop.index }}{{ ',' if not loop.last }}
        {% endfor %}
    from {{ model }}
)

select *
from extremes
where
    {% for column in columns -%}
        {{ 'or ' if not loop.first }}min_{{ loop.index }} > max_{{ loop.index }}
    {% endfor %}

{% endtest %}
