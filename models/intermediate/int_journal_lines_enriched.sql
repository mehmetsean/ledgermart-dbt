with lines as (

    select * from {{ ref('stg_journal_lines') }}

),

accounts as (

    select * from {{ ref('stg_chart_of_accounts') }}

)

select
    lines.line_id,
    lines.je_id,
    lines.line_no,
    lines.posting_date,
    lines.period,
    cast(last_day(cast(lines.period || '-01' as date)) as date) as period_end,
    cast(last_day(lines.posting_date) as date) as posting_month_end,
    lines.account_id,
    accounts.account_name,
    accounts.account_type,
    accounts.normal_balance,
    accounts.role,
    lines.debit_cents,
    lines.credit_cents,
    lines.debit_cents - lines.credit_cents as net_debit_cents,
    case accounts.normal_balance
        when 'DEBIT' then lines.debit_cents - lines.credit_cents
        when 'CREDIT' then lines.credit_cents - lines.debit_cents
    end as signed_amount_cents,
    lines.memo,
    lines.source_type,
    lines.source_id
from lines
left join accounts on lines.account_id = accounts.account_id
