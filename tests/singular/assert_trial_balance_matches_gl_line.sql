with gl as (

    select
        period,
        sum(debit_cents) as debit_cents,
        sum(credit_cents) as credit_cents
    from {{ ref('fct_gl_line') }}
    group by period

),

tb as (

    select
        period,
        sum(debit_cents) as debit_cents,
        sum(credit_cents) as credit_cents
    from {{ ref('fct_trial_balance_monthly') }}
    group by period

)

select
    coalesce(gl.period, tb.period) as period,
    gl.debit_cents as gl_debit_cents,
    tb.debit_cents as tb_debit_cents,
    gl.credit_cents as gl_credit_cents,
    tb.credit_cents as tb_credit_cents
from gl
full outer join tb on gl.period = tb.period
where
    coalesce(gl.debit_cents, 0) <> coalesce(tb.debit_cents, 0)
    or coalesce(gl.credit_cents, 0) <> coalesce(tb.credit_cents, 0)
