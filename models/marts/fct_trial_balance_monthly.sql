with periods as (

    select
        period,
        month_end as period_end
    from {{ ref('dim_date') }}
    where is_month_end

),

grid as (

    select
        accounts.account_id,
        periods.period,
        periods.period_end
    from {{ ref('dim_account') }} as accounts
    cross join periods

),

activity as (

    select
        account_id,
        period,
        sum(debit_cents) as debit_cents,
        sum(credit_cents) as credit_cents
    from {{ ref('fct_gl_line') }}
    group by account_id, period

),

moves as (

    select
        grid.account_id,
        grid.period,
        grid.period_end,
        coalesce(activity.debit_cents, 0) as debit_cents,
        coalesce(activity.credit_cents, 0) as credit_cents
    from grid
    left join activity
        on
            grid.account_id = activity.account_id
            and grid.period = activity.period

),

running as (

    select
        *,
        sum(debit_cents - credit_cents) over (
            partition by account_id
            order by period
        ) as closing_net_debit_cents
    from moves

)

select
    account_id,
    period,
    period_end,
    cast(closing_net_debit_cents - debit_cents + credit_cents as bigint) as opening_net_debit_cents,
    cast(debit_cents as bigint) as debit_cents,
    cast(credit_cents as bigint) as credit_cents,
    cast(closing_net_debit_cents as bigint) as closing_net_debit_cents
from running
