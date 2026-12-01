select 'msp_contract', count(*) from fix_msp_contract union all
select 'msp_alert', count(*) from fix_msp_alert union all
select 'remote_session', count(*) from fix_remote_session union all
select 'sla_credit', count(*) from fix_msp_sla_credit union all
select 'data_case', count(*) from fix_data_recovery_case union all
select 'data_quote', count(*) from fix_data_quote union all
select 'wipe_cert', count(*) from fix_data_wipe_certificate union all
select 'subscription', count(*) from fix_subscription union all
select 'res_company', count(*) from res_company;
select table_name from information_schema.tables where table_schema='public' and (table_name like 'fix_event%' or table_name like '%outbox%') order by 1;
