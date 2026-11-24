select
    je_id,
    sum(debit_cents) as debit_cents,
    sum(credit_cents) as credit_cents
from {{ ref('fct_gl_line') }}
group by je_id
having sum(debit_cents) <> sum(credit_cents)
