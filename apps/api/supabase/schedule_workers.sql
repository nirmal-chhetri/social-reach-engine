-- Replace the project origin for other deployments. Apply after a successful
-- manual ticket probe and a review of overdue variants. Times are UTC.
select cron.schedule('sre-refresh', '4-59/10 * * * *',
  $$select sre_ops.enqueue('refresh-tokens', 'https://social-reach-engine-api.onrender.com')$$);
select cron.schedule('sre-dispatch', '*/5 * * * *',
  $$select sre_ops.enqueue('dispatch-scheduled', 'https://social-reach-engine-api.onrender.com')$$);
select cron.schedule('sre-metrics', '2-59/15 * * * *',
  $$select sre_ops.enqueue('sync-metrics', 'https://social-reach-engine-api.onrender.com')$$);
select cron.schedule('sre-cleanup', '38 3 * * *',
  $$select sre_ops.enqueue('cleanup-media', 'https://social-reach-engine-api.onrender.com')$$);
