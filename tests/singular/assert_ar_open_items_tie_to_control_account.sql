with ledger as (

    select
        month_ends.month_end,
        coalesce(sum(lines.signed_amount_cents), 0) as ledger_cents
    from {{ ref('int_month_ends') }} as month_ends
    left join {{ ref('int_journal_lines_enriched') }} as lines
        on
            month_ends.month_end >= lines.posting_date
            and lines.role = 'AR_CONTROL'
    group by month_ends.month_end

),

items as (

    select
        month_end,
        sum(open_cents) as open_cents
    from {{ ref('fct_ar_open_item') }}
    group by month_end

)

select
    ledger.month_end,
    ledger.ledger_cents,
    coalesce(items.open_cents, 0) as open_cents
from ledger
left join items on ledger.month_end = items.month_end
where ledger.ledger_cents <> coalesce(items.open_cents, 0)
