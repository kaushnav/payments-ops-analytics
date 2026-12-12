-- One row per team per day: workload, capacity, utilisation, backlog and service level.
-- This is the table the capacity forecast and the ops dashboard read.
with flows as (
    select
        f.*,
        sum(cases_created - cases_closed) over (partition by team order by day
            rows between unbounded preceding and current row)   as backlog_end_of_day
    from {{ ref('int_ops_daily_flows') }} f
)
select
    f.day,
    f.team,
    f.cases_created,
    f.cases_closed,
    f.closed_within_sla,
    f.backlog_end_of_day,
    f.workload_hours,
    s.scheduled_hours,
    s.agents_scheduled,
    s.scheduled_hours * 0.85                                    as productive_hours,
    f.workload_hours / nullif(s.scheduled_hours * 0.85, 0)      as utilisation
from flows f
left join {{ ref('stg_ops_staffing') }} s
    on s.work_date = f.day and s.team = f.team
