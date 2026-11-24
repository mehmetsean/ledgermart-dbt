with month_ends as (

    select month_end from {{ ref('int_month_ends') }}

),

invoices as (

    select * from {{ ref('stg_ap_invoices') }}

),

settlements as (

    select * from {{ ref('stg_ap_payments') }}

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
        billed.vendor_id,
        billed.invoice_number,
        billed.invoice_date,
        billed.due_date,
        billed.amount_cents as invoice_cents,
        cast(coalesce(sum(settlements.amount_cents), 0) as bigint) as payment_cents
    from billed
    left join settlements
        on
            billed.invoice_id = settlements.invoice_id
            and billed.month_end >= settlements.payment_date
    group by all

)

select
    *,
    invoice_cents - payment_cents as open_cents
from settled
where invoice_cents - payment_cents <> 0
