select cast(work_date as date) as work_date, team, scheduled_hours, agents_scheduled
from {{ source('raw', 'synthetic_ops_staffing') }}
