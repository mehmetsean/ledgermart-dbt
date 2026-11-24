select
    accounts.account_id,
    trial.period,
    trial.period_end,
    accounts.report_section,
    cast(
        case accounts.account_type
            when 'REVENUE' then trial.credit_cents - trial.debit_cents
            else trial.debit_cents - trial.credit_cents
        end as bigint
    ) as amount_cents
from {{ ref('fct_trial_balance_monthly') }} as trial
inner join {{ ref('dim_account') }} as accounts
    on trial.account_id = accounts.account_id
where accounts.statement = 'INCOME_STATEMENT'
