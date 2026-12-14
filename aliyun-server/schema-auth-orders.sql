CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  email_verified INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  last_login_at TEXT,
  invoice_seen_at TEXT,
  feedback_seen_at TEXT
);

CREATE TABLE IF NOT EXISTS auth_codes (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL COLLATE NOCASE,
  purpose TEXT NOT NULL,
  code_hash TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  consumed_at TEXT,
  created_ip_hash TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_auth_codes_email_created
  ON auth_codes(email, created_at);
CREATE INDEX IF NOT EXISTS idx_auth_codes_email_purpose
  ON auth_codes(email, purpose, created_at);

CREATE TABLE IF NOT EXISTS orders (
  id TEXT PRIMARY KEY,
  order_no TEXT NOT NULL UNIQUE,
  email TEXT NOT NULL COLLATE NOCASE,
  user_id TEXT,
  plan TEXT NOT NULL,
  amount_cents INTEGER NOT NULL,
  currency TEXT NOT NULL DEFAULT 'CNY',
  status TEXT NOT NULL DEFAULT 'pending',
  payment_provider TEXT,
  payment_ref TEXT,
  download_key TEXT,
  activation_code TEXT,
  note TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  paid_at TEXT,
  linked_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_orders_email_created
  ON orders(email, created_at);
CREATE INDEX IF NOT EXISTS idx_orders_user_created
  ON orders(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_orders_status
  ON orders(status, created_at);

CREATE TABLE IF NOT EXISTS invoices (
  id TEXT PRIMARY KEY,
  invoice_no TEXT NOT NULL UNIQUE,
  order_no TEXT NOT NULL,
  user_id TEXT,
  email TEXT NOT NULL COLLATE NOCASE,
  amount_cents INTEGER NOT NULL,
  currency TEXT NOT NULL DEFAULT 'CNY',
  title_type TEXT NOT NULL DEFAULT 'company',
  title TEXT NOT NULL,
  taxpayer_id TEXT,
  receive_email TEXT NOT NULL,
  phone TEXT,
  remark TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  provider TEXT,
  invoice_number TEXT,
  invoice_url TEXT,
  reject_reason TEXT,
  reject_count INTEGER NOT NULL DEFAULT 0,
  activation_code TEXT,
  slot INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  issued_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_invoices_email_created
  ON invoices(email, created_at);

CREATE TABLE IF NOT EXISTS trial_requests (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL UNIQUE,
  email TEXT NOT NULL COLLATE NOCASE,
  code TEXT UNIQUE,
  status TEXT NOT NULL DEFAULT 'pending',
  plan TEXT NOT NULL DEFAULT 'trial',
  duration_days INTEGER NOT NULL DEFAULT 3,
  created_at TEXT NOT NULL,
  issued_at TEXT,
  activated_at TEXT,
  activated_machine TEXT,
  expires_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_trial_requests_email
  ON trial_requests(email, created_at);

CREATE TABLE IF NOT EXISTS order_events (
  id TEXT PRIMARY KEY,
  order_id TEXT NOT NULL,
  event TEXT NOT NULL,
  detail TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(order_id) REFERENCES orders(id)
);

CREATE INDEX IF NOT EXISTS idx_order_events_order
  ON order_events(order_id, created_at);

CREATE TABLE IF NOT EXISTS activations (
  id TEXT PRIMARY KEY,
  order_id TEXT NOT NULL,
  order_no TEXT NOT NULL,
  activation_code TEXT NOT NULL,
  machine_id TEXT NOT NULL,
  version TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(order_id) REFERENCES orders(id)
);

DROP INDEX IF EXISTS idx_activations_order_machine;
CREATE UNIQUE INDEX IF NOT EXISTS idx_activations_order_code_machine
  ON activations(order_no, activation_code, machine_id);
CREATE INDEX IF NOT EXISTS idx_activations_code
  ON activations(activation_code);

CREATE TABLE IF NOT EXISTS activation_codes (
  id TEXT PRIMARY KEY,
  order_no TEXT NOT NULL,
  code TEXT NOT NULL UNIQUE,
  slot INTEGER NOT NULL,
  device_limit INTEGER NOT NULL DEFAULT 1,
  revoked_at TEXT,
  refund_no TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_activation_codes_order
  ON activation_codes(order_no);

CREATE TABLE IF NOT EXISTS subscriptions (
  id TEXT PRIMARY KEY,
  order_id TEXT NOT NULL,
  order_no TEXT NOT NULL UNIQUE,
  user_id TEXT,
  email TEXT NOT NULL COLLATE NOCASE,
  plan TEXT NOT NULL,
  duration_days INTEGER NOT NULL,
  bonus_days INTEGER NOT NULL DEFAULT 0,
  starts_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(order_id) REFERENCES orders(id)
);

CREATE INDEX IF NOT EXISTS idx_subscriptions_email
  ON subscriptions(email, expires_at);

CREATE TABLE IF NOT EXISTS refund_requests (
  id TEXT PRIMARY KEY,
  refund_no TEXT NOT NULL UNIQUE,
  order_id TEXT NOT NULL,
  order_no TEXT NOT NULL,
  activation_code TEXT,
  slot INTEGER,
  email TEXT NOT NULL COLLATE NOCASE,
  amount_cents INTEGER NOT NULL,
  reason TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  handled_at TEXT,
  handled_note TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(order_id) REFERENCES orders(id)
);

DROP INDEX IF EXISTS idx_refund_requests_order;
CREATE INDEX IF NOT EXISTS idx_refund_requests_status
  ON refund_requests(status, created_at);

CREATE TABLE IF NOT EXISTS user_feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  feedback_no TEXT NOT NULL UNIQUE,
  user_id TEXT,
  email TEXT NOT NULL COLLATE NOCASE,
  category TEXT NOT NULL DEFAULT 'suggestion',
  content TEXT NOT NULL,
  contact TEXT,
  app_version TEXT,
  status TEXT NOT NULL DEFAULT 'new',
  admin_note TEXT,
  created_at TEXT NOT NULL,
  handled_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_user_feedback_created
  ON user_feedback(created_at);
CREATE INDEX IF NOT EXISTS idx_user_feedback_status
  ON user_feedback(status, created_at);

CREATE TABLE IF NOT EXISTS device_transfer_requests (
  id TEXT PRIMARY KEY,
  transfer_no TEXT NOT NULL UNIQUE,
  order_no TEXT NOT NULL,
  activation_code TEXT NOT NULL,
  email TEXT NOT NULL COLLATE NOCASE,
  old_machines TEXT,
  reason TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  admin_note TEXT,
  handled_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_device_transfer_status
  ON device_transfer_requests(status, created_at);
CREATE INDEX IF NOT EXISTS idx_device_transfer_order
  ON device_transfer_requests(order_no, created_at);
-- 同一激活码同时只允许一条待审核的换机申请
CREATE UNIQUE INDEX IF NOT EXISTS idx_device_transfer_pending_code
  ON device_transfer_requests(order_no, activation_code) WHERE status = 'pending';

-- 换机审核通过后解绑的旧设备，禁止再次用同一激活码绑定
CREATE TABLE IF NOT EXISTS activation_device_blocks (
  activation_code TEXT NOT NULL,
  machine_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (activation_code, machine_id)
);
