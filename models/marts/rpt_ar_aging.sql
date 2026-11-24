with month_ends as (

    select month_end from {{ ref('int_month_ends') }}

),

buckets as (

    select
        'CURRENT' as aging_bucket,
        1 as bucket_order
    union all
    select
        'DAYS_1_30' as aging_bucket,
        2 as bucket_order
    union all
    select
        'DAYS_31_60' as aging_bucket,
        3 as bucket_order
    union all
    select
        'DAYS_61_90' as aging_bucket,
        4 as bucket_order
    union all
    select
        'OVER_90' as aging_bucket,
        5 as bucket_order
    union all
    select
        'NO_DUE_DATE' as aging_bucket,
        6 as bucket_order

),

totals as (

    select
        month_end,
        aging_bucket,
        count(*) as invoice_count,
        sum(open_cents) as open_cents
    from {{ ref('fct_ar_open_item') }}
    group by month_end, aging_bucket

)

select
    month_ends.month_end,
    buckets.aging_bucket,
    buckets.bucket_order,
    cast(coalesce(totals.invoice_count, 0) as bigint) as invoice_count,
    cast(coalesce(totals.open_cents, 0) as bigint) as open_cents
from month_ends
cross join buckets
left join totals
    on
        month_ends.month_end = totals.month_end
        and buckets.aging_bucket = totals.aging_bucket
