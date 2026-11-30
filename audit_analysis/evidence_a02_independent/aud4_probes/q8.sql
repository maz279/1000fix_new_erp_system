select coalesce(p.tz,'<none>'), count(*) from res_users u join res_partner p on p.id=u.partner_id where u.active and not u.share group by 1 order by 2 desc;
select count(*) from fix_service_order;
select min(create_date), max(create_date) from fix_service_order;
