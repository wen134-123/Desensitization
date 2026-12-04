CREATE TABLE IF NOT EXISTS feedback_submission_privacy (
  submission_id TEXT PRIMARY KEY,
  context_mode TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
