with report as (

    select
        month_end,
        sum(open_cents) as open_cents
    from {{ ref('rpt_ap_aging') }}
    group by month_end

),

items as (

    select
        month_end,
        sum(open_cents) as open_cents
    from {{ ref('fct_ap_open_item') }}
    group by month_end

)

select
    coalesce(report.month_end, items.month_end) as month_end,
    coalesce(report.open_cents, 0) as report_cents,
    coalesce(items.open_cents, 0) as item_cents
from report
full outer join items on report.month_end = items.month_end
where coalesce(report.open_cents, 0) <> coalesce(items.open_cents, 0)
