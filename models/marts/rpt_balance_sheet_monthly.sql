with accounts as (

    select
        accounts.account_id,
        trial.period,
        trial.period_end,
        accounts.report_section,
        cast(
            case accounts.account_type
                when 'ASSET' then trial.closing_net_debit_cents
                else -trial.closing_net_debit_cents
            end as bigint
        ) as amount_cents
    from {{ ref('fct_trial_balance_monthly') }} as trial
    inner join {{ ref('dim_account') }} as accounts
        on trial.account_id = accounts.account_id
    where accounts.statement = 'BALANCE_SHEET'

),

earnings as (

    select
        'NET_INCOME_TO_DATE' as account_id,
        trial.period,
        trial.period_end,
        'EQUITY' as report_section,
        cast(-sum(trial.closing_net_debit_cents) as bigint) as amount_cents
    from {{ ref('fct_trial_balance_monthly') }} as trial
    inner join {{ ref('dim_account') }} as accounts
        on trial.account_id = accounts.account_id
    where accounts.statement = 'INCOME_STATEMENT'
    group by trial.period, trial.period_end

)

select * from accounts
union all
select * from earnings
