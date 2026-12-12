-- A day with workload but no staffing row would make utilisation null and hide overload.
select day, team from {{ ref('fct_ops_daily') }} where scheduled_hours is null and cases_created > 0
