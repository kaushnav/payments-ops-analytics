select
    *,
    case when is_closed then resolution_hours <= sla_hours end as met_sla
from {{ ref('stg_ops_cases') }}
