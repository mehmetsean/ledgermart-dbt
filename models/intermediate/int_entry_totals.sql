select
    je_id,
    count(*) as line_count,
    cast(sum(debit_cents) as bigint) as debit_cents,
    cast(sum(credit_cents) as bigint) as credit_cents,
    cast(sum(debit_cents) - sum(credit_cents) as bigint) as difference_cents,
    min(posting_date) as first_posting_date,
    max(posting_date) as last_posting_date
from {{ ref('stg_journal_lines') }}
group by je_id
