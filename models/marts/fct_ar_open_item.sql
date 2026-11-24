with items as (

    select * from {{ ref('int_ar_open_items') }}

)

select
    month_end,
    invoice_id,
    customer_id,
    invoice_number,
    invoice_date,
    due_date,
    invoice_cents,
    receipt_cents,
    open_cents,
    cast(month_end - due_date as integer) as days_past_due,
    cast(
        case
            when due_date is null then 'NO_DUE_DATE'
            when month_end - due_date <= 0 then 'CURRENT'
            when month_end - due_date <= 30 then 'DAYS_1_30'
            when month_end - due_date <= 60 then 'DAYS_31_60'
            when month_end - due_date <= 90 then 'DAYS_61_90'
            else 'OVER_90'
        end as varchar
    ) as aging_bucket
from items
