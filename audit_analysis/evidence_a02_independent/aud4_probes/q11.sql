select family, billing_engine, state, count(*) from fix_contract group by 1,2,3 order by 1;
select key,value from ir_config_parameter where key in ('cd_msp_contract.entitlement_required','cd_subscription.suspended_service_policy','cd_msp_contract.recording_required','cd_data_case.retention_days');
