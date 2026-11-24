select
    lines.line_id,
    lines.account_id
from {{ ref('fct_gl_line') }} as lines
left join {{ ref('dim_account') }} as accounts
    on lines.account_id = accounts.account_id
where accounts.account_id is null
