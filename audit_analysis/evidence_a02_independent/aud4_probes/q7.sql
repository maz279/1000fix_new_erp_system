select d.module||'.'||d.name as xmlid, count(distinct u.id) filter (where u.active) as active_users, string_agg(distinct u.login, ',') filter (where u.active)
from ir_model_data d join res_groups g on g.id=d.res_id and d.model='res.groups'
left join res_groups_users_rel r on r.gid=g.id left join res_users u on u.id=r.uid
where d.module in ('cd_msp_contract','cd_data_case') or (d.module='account' and d.name='group_account_manager') or (d.module='cd_entity_config' and d.name like 'group_dofa_tier_%')
group by 1 order by 1;
