select
    period,
    sum(debit_cents) as debit_cents,
    sum(credit_cents) as credit_cents,
    sum(opening_net_debit_cents) as opening_net_debit_cents,
    sum(closing_net_debit_cents) as closing_net_debit_cents
from {{ ref('fct_trial_balance_monthly') }}
group by period
having
    sum(debit_cents) <> sum(credit_cents)
    or sum(opening_net_debit_cents) <> 0
    or sum(closing_net_debit_cents) <> 0
