with bounds as (

    select
        min(period) as first_period,
        max(period) as last_period
    from {{ ref('stg_journal_lines') }}

),

marts as (

    select
        'fct_gl_line' as mart,
        period
    from {{ ref('fct_gl_line') }}

    union all

    select
        'fct_trial_balance_monthly' as mart,
        period
    from {{ ref('fct_trial_balance_monthly') }}

    union all

    select
        'rpt_income_statement_monthly' as mart,
        period
    from {{ ref('rpt_income_statement_monthly') }}

    union all

    select
        'rpt_balance_sheet_monthly' as mart,
        period
    from {{ ref('rpt_balance_sheet_monthly') }}

    union all

    select
        'fct_cash_bridge_monthly' as mart,
        strftime(month_end, '%Y-%m') as period
    from {{ ref('fct_cash_bridge_monthly') }}

    union all

    select
        'fct_ar_open_item' as mart,
        strftime(month_end, '%Y-%m') as period
    from {{ ref('fct_ar_open_item') }}

    union all

    select
        'fct_ap_open_item' as mart,
        strftime(month_end, '%Y-%m') as period
    from {{ ref('fct_ap_open_item') }}

    union all

    select
        'rpt_ar_aging' as mart,
        strftime(month_end, '%Y-%m') as period
    from {{ ref('rpt_ar_aging') }}

    union all

    select
        'rpt_ap_aging' as mart,
        strftime(month_end, '%Y-%m') as period
    from {{ ref('rpt_ap_aging') }}

)

select
    marts.mart,
    marts.period
from marts
cross join bounds
where
    marts.period is null
    or marts.period < bounds.first_period
    or marts.period > bounds.last_period
group by marts.mart, marts.period
