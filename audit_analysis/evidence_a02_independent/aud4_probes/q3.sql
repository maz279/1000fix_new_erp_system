select status, relayed_at is null as unrelayed, count(*) from fix_event_outbox group by 1,2 order by 1;
select event_type, status, count(*), min(create_date), max(create_date) from fix_event_outbox where relayed_at is null group by 1,2 order by 3 desc limit 40;
\d fix_event_consumer_delivery
select id, name, cron_name ->> 'en_US', active, interval_number, interval_type, nextcall, lastcall from ir_cron c join ir_act_server s on s.id=c.ir_actions_server_id where (cron_name->>'en_US') ilike '%event%' or (cron_name->>'en_US') ilike '%relay%' or (cron_name->>'en_US') ilike '%outbox%';
