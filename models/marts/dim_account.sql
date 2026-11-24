select
    account_id,
    account_name,
    account_type,
    normal_balance,
    role,
    case
        when account_type in ('ASSET', 'LIABILITY', 'EQUITY') then 'BALANCE_SHEET'
        else 'INCOME_STATEMENT'
    end as statement,
    case account_type
        when 'ASSET' then 'ASSETS'
        when 'LIABILITY' then 'LIABILITIES'
        when 'EQUITY' then 'EQUITY'
        when 'REVENUE' then 'REVENUE'
        when 'EXPENSE' then 'EXPENSES'
    end as report_section
from {{ ref('stg_chart_of_accounts') }}
