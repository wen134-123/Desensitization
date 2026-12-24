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

CREATE TABLE IF NOT EXISTS training_jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_no TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'pending',
  requested_by TEXT,
  submission_ids TEXT NOT NULL,
  sample_ids TEXT NOT NULL DEFAULT '[]',
  sample_count INTEGER NOT NULL DEFAULT 0,
  model_output TEXT,
  metrics TEXT,
  gate_status TEXT NOT NULL DEFAULT 'pending',
  gate_report TEXT,
  artifact_key TEXT,
  progress INTEGER NOT NULL DEFAULT 0,
  progress_note TEXT,
  preview_at TEXT,
  preview_note TEXT,
  source_job_nos TEXT NOT NULL DEFAULT '[]',
  note TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_training_jobs_status ON training_jobs(status, id);

-- 合并重训任务引用历史任务的手动样本，不搬动原样本，也不改变原任务的样本归属
CREATE TABLE IF NOT EXISTS training_job_sample_refs (
  job_no TEXT NOT NULL,
  sample_id INTEGER NOT NULL,
  PRIMARY KEY (job_no, sample_id)
);

CREATE INDEX IF NOT EXISTS idx_training_job_sample_refs_sample ON training_job_sample_refs(sample_id);

CREATE TABLE IF NOT EXISTS release_jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  release_no TEXT NOT NULL UNIQUE,
  job_no TEXT NOT NULL,
  version TEXT NOT NULL,
  platform TEXT NOT NULL DEFAULT 'macos',
  group_no TEXT,
  notes TEXT,
  model_output TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  package_key TEXT,
  sha256 TEXT,
  size INTEGER,
  progress REAL NOT NULL DEFAULT 0,
  progress_note TEXT,
  note TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_release_jobs_status ON release_jobs(status, id);

-- 候选模型浏览器预览任务：训练完成后由后台创建，本机 preview_worker 领取并起预览服务
CREATE TABLE IF NOT EXISTS preview_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_no TEXT NOT NULL UNIQUE,
  job_no TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  port INTEGER,
  note TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_preview_tasks_status ON preview_tasks(status, id);

-- 手动导入的训练样本池：管理员在后台上传的已标注样本，导入即视为已确认，直接参与训练
CREATE TABLE IF NOT EXISTS training_samples (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_key TEXT NOT NULL UNIQUE,
  domain TEXT NOT NULL,
  text TEXT NOT NULL,
  spans TEXT NOT NULL DEFAULT '[]',
  decision TEXT NOT NULL DEFAULT 'accept',
  source TEXT NOT NULL DEFAULT 'manual_import',
  hard_negative_reason TEXT,
  note TEXT,
  training_job_no TEXT,
  deleted_at TEXT,
  delete_batch TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_training_samples_job ON training_samples(training_job_no);
CREATE INDEX IF NOT EXISTS idx_training_samples_domain ON training_samples(domain);
CREATE INDEX IF NOT EXISTS idx_training_samples_decision ON training_samples(decision);

-- 官网可配置套餐：原价/折扣价由后台维护，实际收款按 price_cents
CREATE TABLE IF NOT EXISTS site_plans (
  plan_key TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  devices INTEGER NOT NULL DEFAULT 1,
  days INTEGER NOT NULL DEFAULT 30,
  original_cents INTEGER NOT NULL DEFAULT 0,
  price_cents INTEGER NOT NULL DEFAULT 0,
  sort_order INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT
);

-- 官网首页轮播 Banner：最多 8 张，图片存放在 data 目录
CREATE TABLE IF NOT EXISTS site_banners (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL DEFAULT '',
  filename TEXT NOT NULL,
  sort_order INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_site_banners_active ON site_banners(active, sort_order);

-- 客户端公告：顶部横幅展示，支持启用/停用
CREATE TABLE IF NOT EXISTS announcements (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  level TEXT NOT NULL DEFAULT 'info',
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_announcements_active ON announcements(active, id);
