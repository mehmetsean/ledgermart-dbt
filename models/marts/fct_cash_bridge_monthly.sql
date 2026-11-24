with bridge as (

    select * from {{ ref('int_cash_bank_bridge') }}

)

select
    month_end,
    cast(gl_cash_cents as bigint) as gl_cash_cents,
    cast(bank_balance_cents as bigint) as bank_balance_cents,
    cast(reconciling_item_count as bigint) as reconciling_item_count,
    cast(reconciling_cents as bigint) as reconciling_cents,
    cast(difference_cents as bigint) as difference_cents,
    difference_cents = 0 as ties_to_bank
from bridge
