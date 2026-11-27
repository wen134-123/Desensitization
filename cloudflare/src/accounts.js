const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Authorization, X-BidRedact-Feedback-Token",
  "Access-Control-Max-Age": "86400",
};

const PLANS = {
  single: { label: "单设备版", amount_cents: 19900, devices: 1 },
  dual: { label: "双设备版", amount_cents: 29900, devices: 2 },
};

const CODE_TTL_SECONDS = 600;
const SESSION_TTL_SECONDS = 14 * 24 * 60 * 60;
const MAX_CODE_ATTEMPTS = 5;

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...CORS_HEADERS },
  });
}

function badRequest(message) {
  return json({ error: message }, 400);
}

function serverError(message = "服务暂时不可用，请稍后重试") {
  return json({ error: message }, 500);
}

function text(value, maxLength = 255) {
  return String(value ?? "").trim().slice(0, maxLength);
}

function normalizeEmail(value) {
  return text(value, 254).toLowerCase();
}

function isValidEmail(value) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(value);
}

function nowIso() {
  return new Date().toISOString();
}

function isoAfter(seconds) {
  return new Date(Date.now() + seconds * 1000).toISOString();
}

async function sha256Hex(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

function base64Url(bytes) {
  return btoa(String.fromCharCode(...new Uint8Array(bytes)))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/, "");
}

async function hmacSign(value, secret) {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  return base64Url(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(value)));
}

async function createToken(user, env) {
  const header = base64Url(new TextEncoder().encode(JSON.stringify({ alg: "HS256", typ: "JWT" })));
  const claims = {
    sub: user.id,
    email: user.email,
    iat: Math.floor(Date.now() / 1000),
    exp: Math.floor(Date.now() / 1000) + SESSION_TTL_SECONDS,
  };
  const payload = base64Url(new TextEncoder().encode(JSON.stringify(claims)));
  const signature = await hmacSign(`${header}.${payload}`, env.AUTH_JWT_SECRET);
  return `${header}.${payload}.${signature}`;
}

async function readSession(request, env) {
  const authorization = request.headers.get("Authorization") || "";
  const token = authorization.startsWith("Bearer ") ? authorization.slice(7) : "";
  if (!token || !env.AUTH_JWT_SECRET) return null;
  const parts = token.split(".");
  if (parts.length !== 3) return null;
  const [header, payload, signature] = parts;
  const expected = await hmacSign(`${header}.${payload}`, env.AUTH_JWT_SECRET);
  if (signature.length !== expected.length) return null;
  let diff = 0;
  for (let index = 0; index < signature.length; index += 1) {
    diff |= signature.charCodeAt(index) ^ expected.charCodeAt(index);
  }
  if (diff !== 0) return null;
  try {
    const claims = JSON.parse(atob(payload.replaceAll("-", "+").replaceAll("_", "/")));
    if (!claims.sub || !claims.email || claims.exp * 1000 < Date.now()) return null;
    return { userId: claims.sub, email: normalizeEmail(claims.email) };
  } catch {
    return null;
  }
}

async function sendEmail(env, to, subject, content) {
  if (!env.RESEND_API_KEY || !env.EMAIL_FROM) {
    throw new Error("email provider not configured");
  }
  const response = await fetch("https://api.resend.com/emails", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.RESEND_API_KEY}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      from: env.EMAIL_FROM,
      to,
      subject,
      text: content,
    }),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => "");
    throw new Error(`email provider error ${response.status}: ${detail.slice(0, 200)}`);
  }
}

async function requestCode(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return badRequest("请求格式错误");
  }
  const email = normalizeEmail(body?.email);
  if (!isValidEmail(email)) return badRequest("请输入有效邮箱地址");
  if (!env.AUTH_JWT_SECRET || !env.AUTH_PEPPER) return serverError("账号服务未完成配置");

  const tenMinutesAgo = isoAfter(-600);
  const recent = await env.FEEDBACK_DB.prepare(
    "SELECT COUNT(*) AS count FROM auth_codes WHERE email = ? AND created_at > ?",
  ).bind(email, tenMinutesAgo).first();
  if ((recent?.count ?? 0) >= 5) {
    return json({ error: "验证码发送过于频繁，请 10 分钟后再试" }, 429);
  }

  const existing = await env.FEEDBACK_DB.prepare(
    "SELECT id FROM users WHERE email = ?",
  ).bind(email).first();
  const purpose = existing ? "login" : "signup";
  const code = String(crypto.getRandomValues(new Uint32Array(1))[0] % 1000000).padStart(6, "0");
  const codeHash = await sha256Hex(`${email}:${purpose}:${code}:${env.AUTH_PEPPER}`);
  const ipHash = await sha256Hex(`${request.headers.get("CF-Connecting-IP") || ""}:${env.AUTH_PEPPER}`);
  const createdAt = nowIso();

  await env.FEEDBACK_DB.prepare(
    `INSERT INTO auth_codes (id, email, purpose, code_hash, expires_at, attempts, created_ip_hash, created_at)
     VALUES (?, ?, ?, ?, ?, 0, ?, ?)`,
  ).bind(crypto.randomUUID(), email, purpose, codeHash, isoAfter(CODE_TTL_SECONDS), ipHash, createdAt);

  try {
    await sendEmail(
      env,
      email,
      "BidRedact 登录验证码",
      `你的 BidRedact 验证码是：${code}\n\n10 分钟内有效。如果不是你本人操作，请忽略这封邮件。`,
    );
  } catch (error) {
    console.error(error.message);
    return serverError("验证码邮件发送失败，请稍后重试");
  }
  return json({ sent: true, mode: purpose, expires_in_seconds: CODE_TTL_SECONDS });
}

async function verifyCode(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return badRequest("请求格式错误");
  }
  const email = normalizeEmail(body?.email);
  const code = text(body?.code, 6).replace(/\D/g, "");
  if (!isValidEmail(email) || code.length !== 6) return badRequest("请输入有效邮箱和 6 位验证码");

  const record = await env.FEEDBACK_DB.prepare(
    `SELECT * FROM auth_codes
     WHERE email = ? AND consumed_at IS NULL AND expires_at > ?
     ORDER BY created_at DESC LIMIT 1`,
  ).bind(email, nowIso()).first();
  if (!record) return badRequest("验证码无效或已过期");
  if (record.attempts >= MAX_CODE_ATTEMPTS) {
    await env.FEEDBACK_DB.prepare(
      "UPDATE auth_codes SET consumed_at = ? WHERE id = ?",
    ).bind(nowIso(), record.id);
    return json({ error: "尝试次数过多，请重新获取验证码" }, 429);
  }

  const expectedHash = await sha256Hex(`${email}:${record.purpose}:${code}:${env.AUTH_PEPPER}`);
  if (expectedHash !== record.code_hash) {
    await env.FEEDBACK_DB.prepare(
      "UPDATE auth_codes SET attempts = attempts + 1 WHERE id = ?",
    ).bind(record.id);
    return badRequest("验证码不正确");
  }

  const timestamp = nowIso();
  const isNewUser = !record || record.purpose === "signup";
  await env.FEEDBACK_DB.batch([
    env.FEEDBACK_DB.prepare("UPDATE auth_codes SET consumed_at = ? WHERE id = ?").bind(timestamp, record.id),
    env.FEEDBACK_DB.prepare(
      `INSERT INTO users (id, email, email_verified, created_at, last_login_at)
       VALUES (?, ?, 1, ?, ?)
       ON CONFLICT(email) DO UPDATE SET email_verified = 1, last_login_at = excluded.last_login_at`,
    ).bind(crypto.randomUUID(), email, timestamp, timestamp),
  ]);

  const user = await env.FEEDBACK_DB.prepare(
    "SELECT id, email, created_at, last_login_at FROM users WHERE email = ?",
  ).bind(email).first();
  const linked = await env.FEEDBACK_DB.prepare(
    "UPDATE orders SET user_id = ?, linked_at = ? WHERE email = ? AND user_id IS NULL",
  ).bind(user.id, timestamp, email).run();
  const token = await createToken(user, env);

  return json({
    token,
    expires_at: isoAfter(SESSION_TTL_SECONDS),
    user: { id: user.id, email: user.email },
    is_new_user: isNewUser,
    linked_orders: linked.meta?.changes ?? 0,
  });
}

async function currentUser(request, env) {
  const session = await readSession(request, env);
  if (!session) return json({ error: "未登录" }, 401);
  const user = await env.FEEDBACK_DB.prepare(
    "SELECT id, email, created_at, last_login_at FROM users WHERE id = ? AND email = ?",
  ).bind(session.userId, session.email).first();
  if (!user) return json({ error: "登录状态无效" }, 401);
  return json({ user: { id: user.id, email: user.email, created_at: user.created_at, last_login_at: user.last_login_at } });
}

async function logout() {
  return json({ ok: true });
}

function publicOrder(order) {
  return {
    order_no: order.order_no,
    email: order.email,
    plan: order.plan,
    amount_cents: order.amount_cents,
    currency: order.currency,
    status: order.status,
    created_at: order.created_at,
    paid_at: order.paid_at,
    download_key: order.status === "paid" ? order.download_key : null,
    activation_code: order.status === "paid" ? order.activation_code : null,
  };
}

async function sendOrderEmail(env, order) {
  const plan = PLANS[order.plan];
  const paid = order.status === "paid";
  const statusText = paid ? "已支付" : "已收到订单，等待支付/人工确认";
  const content = [
    `订单号：${order.order_no}`,
    `产品：BidRedact ${plan?.label || order.plan}`,
    `金额：${(order.amount_cents / 100).toFixed(2)} ${order.currency}`,
    `状态：${statusText}`,
    "",
    paid
      ? "下载链接与激活指引将随后发送；请保存本邮件。"
      : "Beta 阶段未接入在线支付。确认完成后，我们会发送下载链接与激活指引。",
    "",
    "如非本人下单，请忽略本邮件。",
  ].join("\n");
  await sendEmail(env, order.email, `BidRedact 订单确认 ${order.order_no}`, content);
}

async function createOrder(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return badRequest("请求格式错误");
  }
  const session = await readSession(request, env);
  const email = normalizeEmail(session?.email || body?.email);
  const plan = text(body?.plan, 20);
  if (!isValidEmail(email)) return badRequest("请填写用于接收订单信息的邮箱");
  if (!PLANS[plan]) return badRequest("无效的产品版本");
  if (body?.agree !== true) return badRequest("请阅读并同意用户协议与隐私政策");

  const timestamp = nowIso();
  const orderId = crypto.randomUUID();
  const random = crypto.getRandomValues(new Uint32Array(1))[0] % 1000000;
  const orderNo = `BR-${new Date().toISOString().slice(0, 10).replaceAll("-", "")}-${String(random).padStart(6, "0")}`;
  const existingUser = await env.FEEDBACK_DB.prepare(
    "SELECT id FROM users WHERE email = ?",
  ).bind(email).first();

  await env.FEEDBACK_DB.prepare(
    `INSERT INTO orders
       (id, order_no, email, user_id, plan, amount_cents, currency, status, note, created_at, updated_at, linked_at)
     VALUES (?, ?, ?, ?, ?, ?, 'CNY', 'pending', ?, ?, ?, ?)`,
  ).bind(
    orderId,
    orderNo,
    email,
    existingUser?.id ?? null,
    plan,
    PLANS[plan].amount_cents,
    text(body?.note, 500) || null,
    timestamp,
    timestamp,
    existingUser ? timestamp : null,
  );
  await env.FEEDBACK_DB.prepare(
    "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'created', ?, ?)",
  ).bind(crypto.randomUUID(), orderId, JSON.stringify({ plan, email, session: Boolean(session) }), timestamp);

  const order = await env.FEEDBACK_DB.prepare("SELECT * FROM orders WHERE id = ?").bind(orderId).first();
  let emailSent = false;
  let warning;
  try {
    await sendOrderEmail(env, order);
    emailSent = true;
  } catch (error) {
    console.error(error.message);
    warning = "订单已创建，但确认邮件发送失败；请通过支持邮箱联系我们。";
  }
  return json({ order: publicOrder(order), email_sent: emailSent, warning });
}

async function lookupOrder(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return badRequest("请求格式错误");
  }
  const email = normalizeEmail(body?.email);
  const orderNo = text(body?.order_no, 40).toUpperCase();
  if (!isValidEmail(email) || !orderNo) return badRequest("请填写下单邮箱和订单号");
  const order = await env.FEEDBACK_DB.prepare(
    "SELECT * FROM orders WHERE email = ? AND order_no = ?",
  ).bind(email, orderNo).first();
  if (!order) return json({ error: "未找到匹配订单" }, 404);
  return json({ order: publicOrder(order) });
}

async function listOrders(request, env) {
  const session = await readSession(request, env);
  if (!session) return json({ error: "未登录" }, 401);
  const result = await env.FEEDBACK_DB.prepare(
    "SELECT * FROM orders WHERE user_id = ? OR email = ? ORDER BY created_at DESC LIMIT 100",
  ).bind(session.userId, session.email).all();
  return json({ orders: (result.results || []).map(publicOrder) });
}

async function markPaid(request, env, orderNo) {
  const authorization = request.headers.get("Authorization") || "";
  const token = authorization.startsWith("Bearer ") ? authorization.slice(7) : "";
  if (!env.ADMIN_TOKEN || token !== env.ADMIN_TOKEN) return json({ error: "unauthorized" }, 401);
  const cleanNo = text(orderNo, 40).toUpperCase();
  const order = await env.FEEDBACK_DB.prepare("SELECT * FROM orders WHERE order_no = ?").bind(cleanNo).first();
  if (!order) return json({ error: "order not found" }, 404);
  const timestamp = nowIso();
  await env.FEEDBACK_DB.batch([
    env.FEEDBACK_DB.prepare(
      "UPDATE orders SET status = 'paid', paid_at = ?, updated_at = ?, payment_provider = ?, payment_ref = ? WHERE id = ?",
    ).bind(timestamp, timestamp, text(request.headers.get("X-Payment-Provider"), 40) || "manual", text(request.headers.get("X-Payment-Ref"), 100) || null, order.id),
    env.FEEDBACK_DB.prepare(
      "INSERT INTO order_events (id, order_id, event, detail, created_at) VALUES (?, ?, 'paid', ?, ?)",
    ).bind(crypto.randomUUID(), order.id, text(request.headers.get("X-Payment-Ref"), 100) || null, timestamp),
  ]);
  const updated = await env.FEEDBACK_DB.prepare("SELECT * FROM orders WHERE id = ?").bind(order.id).first();
  try {
    await sendOrderEmail(env, updated);
  } catch (error) {
    console.error(error.message);
  }
  return json({ order: publicOrder(updated) });
}

export {
  json,
  readSession,
  requestCode,
  verifyCode,
  currentUser,
  logout,
  createOrder,
  lookupOrder,
  listOrders,
  markPaid,
};
