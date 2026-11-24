with bounds as (

    select
        date_trunc('month', min(posting_date)) as first_month,
        date_trunc('month', max(posting_date)) as last_month
    from {{ ref('stg_journal_lines') }}

)

select cast(last_day(cast(month_start as date)) as date) as month_end
from bounds,
    unnest(generate_series(first_month, last_month, interval 1 month)) as t (month_start)
