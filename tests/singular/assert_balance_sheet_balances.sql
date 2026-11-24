select
    period,
    sum(case when report_section = 'ASSETS' then amount_cents else 0 end) as assets_cents,
    sum(case when report_section <> 'ASSETS' then amount_cents else 0 end) as claims_cents
from {{ ref('rpt_balance_sheet_monthly') }}
group by period
having
    sum(case when report_section = 'ASSETS' then amount_cents else 0 end)
    <> sum(case when report_section <> 'ASSETS' then amount_cents else 0 end)
