select day, team, backlog_end_of_day from {{ ref('fct_ops_daily') }} where backlog_end_of_day < 0
