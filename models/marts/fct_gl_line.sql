{{
    config(
        materialized='incremental',
        unique_key='line_id',
        incremental_strategy='delete+insert',
        on_schema_change='fail'
    )
}}

select
    lines.line_id,
    lines.je_id,
    lines.line_no,
    lines.posting_date,
    lines.period,
    lines.period_end,
    lines.account_id,
    lines.debit_cents,
    lines.credit_cents,
    lines.net_debit_cents,
    lines.signed_amount_cents,
    lines.memo,
    lines.source_type,
    lines.source_id
from {{ ref('int_journal_lines_enriched') }} as lines
{% if is_incremental() %}
    where lines.period >= (
        select
            strftime(
                cast(coalesce(max(existing.period), '0000-01') || '-01' as date)
                - interval 1 month,
                '%Y-%m'
            )
        from {{ this }} as existing
    )
{% endif %}
