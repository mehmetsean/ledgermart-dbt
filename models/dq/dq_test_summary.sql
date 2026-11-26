with results as (

    select
        result,
        failures
    from {{ source('dq_failures', 'dq_test_results') }}

),

all_results as (

    select 'pass' as result
    union all
    select 'fail' as result
    union all
    select 'warn' as result
    union all
    select 'error' as result
    union all
    select 'skipped' as result

)

select
    all_results.result,
    cast(count(results.result) as bigint) as test_count,
    cast(coalesce(sum(results.failures), 0) as bigint) as failed_rows
from all_results
left join results on all_results.result = results.result
group by all_results.result
