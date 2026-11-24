with income as (

    select
        period,
        sum(
            sum(case when report_section = 'REVENUE' then amount_cents else -amount_cents end)
        ) over (order by period) as cumulative_net_income_cents
    from {{ ref('rpt_income_statement_monthly') }}
    group by period

),

sheet as (

    select
        period,
        amount_cents
    from {{ ref('rpt_balance_sheet_monthly') }}
    where account_id = 'NET_INCOME_TO_DATE'

)

select
    income.period,
    income.cumulative_net_income_cents,
    sheet.amount_cents
from income
full outer join sheet on income.period = sheet.period
where
    income.period is null
    or sheet.period is null
    or income.cumulative_net_income_cents <> sheet.amount_cents
