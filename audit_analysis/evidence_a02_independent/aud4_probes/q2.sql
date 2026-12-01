\d fix_event_outbox
\d fix_event_consumer
select state, count(*) from fix_event_outbox group by 1;
select count(*) from fix_event_consumer;
select count(*), state from fix_event_consumer_delivery group by 2;
select count(*) from fix_event_dlq;
