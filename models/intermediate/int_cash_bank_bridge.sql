with month_ends as (

    select month_end from {{ ref('int_month_ends') }}

),

cash_lines as (

    select
        posting_date,
        signed_amount_cents
    from {{ ref('int_journal_lines_enriched') }}
    where role = 'CASH'

),

bank as (

    select * from {{ ref('stg_bank_transactions') }}

),

items as (

    select * from {{ ref('stg_reconciling_items') }}

),

gl_cash as (

    select
        month_ends.month_end,
        cast(coalesce(sum(cash_lines.signed_amount_cents), 0) as bigint) as gl_cash_cents
    from month_ends
    left join cash_lines on month_ends.month_end >= cash_lines.posting_date
    group by month_ends.month_end

),

bank_balance as (

    select
        month_ends.month_end,
        cast(coalesce(sum(bank.amount_cents), 0) as bigint) as bank_balance_cents
    from month_ends
    left join bank on month_ends.month_end >= bank.bank_date
    group by month_ends.month_end

),

reconciling as (

    select
        month_ends.month_end,
        count(items.ref_id) as reconciling_item_count,
        cast(coalesce(sum(items.amount_cents), 0) as bigint) as reconciling_cents
    from month_ends
    left join items on month_ends.month_end = items.month_end
    group by month_ends.month_end

)

select
    gl_cash.month_end,
    gl_cash.gl_cash_cents,
    bank_balance.bank_balance_cents,
    reconciling.reconciling_item_count,
    reconciling.reconciling_cents,
    gl_cash.gl_cash_cents
    - (bank_balance.bank_balance_cents + reconciling.reconciling_cents) as difference_cents
from gl_cash
inner join bank_balance on gl_cash.month_end = bank_balance.month_end
inner join reconciling on gl_cash.month_end = reconciling.month_end
