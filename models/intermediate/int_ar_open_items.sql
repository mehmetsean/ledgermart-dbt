with month_ends as (

    select month_end from {{ ref('int_month_ends') }}

),

invoices as (

    select * from {{ ref('stg_ar_invoices') }}

),

settlements as (

    select * from {{ ref('stg_ar_receipts') }}

),

billed as (

    select
        month_ends.month_end,
        invoices.*
    from month_ends
    inner join invoices on month_ends.month_end >= invoices.invoice_date

),

settled as (

    select
        billed.month_end,
        billed.invoice_id,
        billed.customer_id,
        billed.invoice_number,
        billed.invoice_date,
        billed.due_date,
        billed.amount_cents as invoice_cents,
        cast(coalesce(sum(settlements.amount_cents), 0) as bigint) as receipt_cents
    from billed
    left join settlements
        on
            billed.invoice_id = settlements.invoice_id
            and billed.month_end >= settlements.receipt_date
    group by all

)

select
    *,
    invoice_cents - receipt_cents as open_cents
from settled
where invoice_cents - receipt_cents <> 0
