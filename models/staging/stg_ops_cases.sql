-- One row per operations case. SLA: 48h for financial-crime alerts, 24h otherwise.
select
    case_id,
    case_type,
    team,
    customer_id,
    transfer_id,
    created_at,
    cast(created_at as date)                                    as created_date,
    closed_at,
    cast(closed_at as date)                                     as closed_date,
    closed_at is not null                                       as is_closed,
    handling_minutes,
    case when team = 'fincrime' then 48 else 24 end             as sla_hours,
    date_diff('minute', created_at, closed_at) / 60.0           as resolution_hours,
    outcome,
    qa_score,
    agent_id
from {{ source('raw', 'synthetic_ops_cases') }}
