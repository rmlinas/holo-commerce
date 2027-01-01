ALTER TABLE users ADD COLUMN telegram_notifications INTEGER NOT NULL DEFAULT 0 CHECK(telegram_notifications IN (0, 1));
CREATE INDEX notification_outbox_status_idx ON notification_outbox(status, created_at);
CREATE TRIGGER ai_plans_immutable BEFORE UPDATE OF command, plan_json, plan_hash ON ai_plans
BEGIN SELECT RAISE(ABORT, 'AI plan content is immutable'); END;
