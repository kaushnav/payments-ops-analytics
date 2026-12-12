-- Case arrivals and closures per team per calendar day, on a complete date spine,
-- so days with zero arrivals still appear (needed for backlog and forecasting).
with spine as (
    select cast(d as date) as day
    from generate_series(
        (select min(created_date) from {{ ref('stg_ops_cases') }}),
        (select max(created_date) from {{ ref('stg_ops_cases') }}),
        interval 1 day) as t(d)
),
teams as (select distinct team from {{ ref('stg_ops_cases') }}),
arrivals as (
    select created_date as day, team,
           count(*)                     as cases_created,
           sum(handling_minutes) / 60.0 as workload_hours
    from {{ ref('stg_ops_cases') }} group by 1, 2
),
closures as (
    select closed_date as day, team,
           count(*)                                              as cases_closed,
           count(*) filter (where resolution_hours <= sla_hours) as closed_within_sla
    from {{ ref('stg_ops_cases') }} where is_closed group by 1, 2
)
select
    s.day, t.team,
    coalesce(a.cases_created, 0)      as cases_created,
    coalesce(a.workload_hours, 0)     as workload_hours,
    coalesce(c.cases_closed, 0)       as cases_closed,
    coalesce(c.closed_within_sla, 0)  as closed_within_sla
from spine s
cross join teams t
left join arrivals a on a.day = s.day and a.team = t.team
left join closures c on c.day = s.day and c.team = t.team
