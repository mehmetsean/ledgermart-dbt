{% test validity_windows_are_clean(model, key) %}
with ordered as (
    select
        {{ key }} as key_value,
        dbt_valid_from,
        dbt_valid_to,
        lead(dbt_valid_from) over (partition by {{ key }} order by dbt_valid_from) as next_from
    from {{ model }}
)

select
    key_value,
    dbt_valid_from,
    dbt_valid_to,
    next_from
from ordered
where
    (next_from is not null and dbt_valid_to is distinct from next_from)
    or (next_from is null and dbt_valid_to is not null)
{% endtest %}
