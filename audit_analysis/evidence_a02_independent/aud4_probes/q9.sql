select m.model, coalesce(gd.module||'.'||gd.name, '<all>') grp, concat(a.perm_read::int,a.perm_write::int,a.perm_create::int,a.perm_unlink::int) rwcu
from ir_model_access a join ir_model m on m.id=a.model_id
left join ir_model_data gd on gd.model='res.groups' and gd.res_id=a.group_id
where (m.model like 'fix.msp%' or m.model like 'fix.data.%' or m.model in ('fix.remote.session','fix.monitored.asset','fix.z4.access.audit'))
and (a.group_id is null or gd.name in ('group_user','group_portal','group_public') )
and a.active order by 1,2;
