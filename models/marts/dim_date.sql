with bounds as (

    select
        min(least(posting_date, cast(period || '-01' as date))) as first_day,
        max(greatest(posting_date, cast(period || '-01' as date))) as last_day
    from {{ ref('stg_journal_lines') }}

),

days as (

    select cast(day_value as date) as date_day
    from bounds,
        unnest(
            generate_series(
                date_trunc('month', first_day),
                last_day(last_day),
                interval 1 day
            )
        ) as t (day_value)

)

select
    date_day,
    strftime(date_day, '%Y-%m') as period,
    cast(date_trunc('month', date_day) as date) as month_start,
    cast(last_day(date_day) as date) as month_end,
    cast(year(date_day) as varchar) || '-Q' || cast(quarter(date_day) as varchar) as quarter_label,
    cast(quarter(date_day) as integer) as quarter_number,
    cast(year(date_day) as integer) as year_number,
    date_day = last_day(date_day) as is_month_end
from days
