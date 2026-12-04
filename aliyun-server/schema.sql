CREATE TABLE IF NOT EXISTS feedback_submissions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  submission_id TEXT NOT NULL UNIQUE,
  app_version TEXT,
  model_version TEXT,
  filter_version TEXT,
  platform TEXT,
  domain TEXT NOT NULL,
  submitted_at TEXT,
  received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  record_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  submission_id TEXT NOT NULL,
  category TEXT NOT NULL,
  entity TEXT NOT NULL,
  decision TEXT NOT NULL,
  context TEXT,
  occurrence_id TEXT
);

CREATE INDEX IF NOT EXISTS idx_feedback_submissions_received_at
  ON feedback_submissions(received_at);

CREATE INDEX IF NOT EXISTS idx_feedback_records_submission_id
  ON feedback_records(submission_id);

CREATE INDEX IF NOT EXISTS idx_feedback_records_category_decision
  ON feedback_records(category, decision);

CREATE TABLE IF NOT EXISTS feedback_submission_privacy (
  submission_id TEXT PRIMARY KEY,
  context_mode TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_feedback_records_item
  ON feedback_records(submission_id, category, entity, decision, context, occurrence_id);
