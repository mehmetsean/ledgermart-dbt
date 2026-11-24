with bridge as (

    select
        month_end,
        gl_cash_cents,
        ties_to_bank,
        bank_balance_cents + reconciling_cents as explained_cents
    from {{ ref('fct_cash_bridge_monthly') }}

),

trial_balance as (

    select
        balances.period_end as month_end,
        sum(balances.closing_net_debit_cents) as closing_cents
    from {{ ref('fct_trial_balance_monthly') }} as balances
    inner join {{ ref('dim_account') }} as accounts
        on balances.account_id = accounts.account_id
    where accounts.role = 'CASH'
    group by balances.period_end

)

select
    bridge.month_end,
    bridge.gl_cash_cents,
    bridge.explained_cents,
    bridge.ties_to_bank,
    trial_balance.closing_cents
from bridge
left join trial_balance on bridge.month_end = trial_balance.month_end
where
    bridge.gl_cash_cents <> bridge.explained_cents
    or bridge.ties_to_bank <> (bridge.gl_cash_cents = bridge.explained_cents)
    or bridge.gl_cash_cents <> coalesce(trial_balance.closing_cents, 0)
