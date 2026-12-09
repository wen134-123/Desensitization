import {
  createOrder,
  currentUser,
  listOrders,
  logout,
  lookupOrder,
  markPaid,
  requestCode,
  verifyCode,
} from "./accounts.js";

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Authorization, X-BidRedact-Feedback-Token",
  "Access-Control-Max-Age": "86400",
};

const VALID_DOMAINS = new Set([
  "bidding_finance",
  "legal",
  "finance_audit",
  "trade_cross_border",
  "medical_health",
  "hr_organization",
  "intellectual_property",
  "government_it",
]);

const VALID_CATEGORIES = new Set(["PERSON", "COMPANY", "ADDRESS"]);
const VALID_DECISIONS = new Set(["accept", "reject"]);
const MAX_RECORDS = 2000;
const MAX_PAYLOAD_BYTES = 2 * 1024 * 1024;
const MAX_EXPORT_RECORDS = 50000;
const FEEDBACK_CONTEXT_MODES = new Set(["hash", "result", "short", "full"]);

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...CORS_HEADERS,
    },
  });
}

function text(value, maxLength) {
  return String(value ?? "").slice(0, maxLength);
}

function validateRecord(record, contextMode) {
  if (!record || typeof record !== "object") return null;
  const category = text(record.category, 40).toUpperCase();
  const decision = text(record.decision, 20).toLowerCase();
  const entity = text(record.entity, 200).trim();
  if (!VALID_CATEGORIES.has(category) || !VALID_DECISIONS.has(decision) || !entity) {
    return null;
  }
  const context = text(record.context, 500);
  if (contextMode === "hash") {
    if (!/^hash:[0-9a-f]{8,64}$/i.test(entity) || context) return null;
  } else if (contextMode === "result") {
    if (context) return null;
  } else if (contextMode === "short") {
    if (!context || context.length > 200 || !context.includes(entity)) return null;
  } else if (!context || !context.includes(entity)) {
    return null;
  }
  return {
    category,
    entity,
    decision,
    context,
    occurrence_id: text(record.occurrence_id, 200),
  };
}

async function handleFeedback(request, env) {
  if (!env.FEEDBACK_TOKEN) {
    return json({ error: "FEEDBACK_TOKEN is not configured" }, 503);
  }
  const presented = request.headers.get("X-BidRedact-Feedback-Token") || "";
  if (presented !== env.FEEDBACK_TOKEN) {
    return json({ error: "invalid feedback token" }, 401);
  }

  const declaredLength = Number(request.headers.get("content-length") || 0);
  if (declaredLength > MAX_PAYLOAD_BYTES) {
    return json({ error: "payload too large" }, 413);
  }

  let payload;
  try {
    payload = await request.json();
  } catch {
    return json({ error: "invalid JSON body" }, 400);
  }
  if (!payload || typeof payload !== "object") {
    return json({ error: "invalid JSON body" }, 400);
  }

  if (payload.schema_version !== 1) {
    return json({ error: "invalid schema_version" }, 400);
  }
  const domain = text(payload.domain, 60);
  if (!VALID_DOMAINS.has(domain)) {
    return json({ error: "invalid domain" }, 400);
  }
  const contextMode = text(payload.context_mode, 20).toLowerCase();
  if (!FEEDBACK_CONTEXT_MODES.has(contextMode)) {
    return json({ error: "invalid context_mode" }, 400);
  }
  const submissionId = text(payload.submission_id, 64).replace(/[^0-9a-zA-Z_-]/g, "");
  if (submissionId.length < 8) {
    return json({ error: "invalid submission_id" }, 400);
  }
  if (!Array.isArray(payload.records) || payload.records.length === 0) {
    return json({ error: "records cannot be empty" }, 400);
  }
  if (payload.records.length > MAX_RECORDS) {
    return json({ error: "too many records" }, 413);
  }

  const records = payload.records.map((record) => validateRecord(record, contextMode)).filter(Boolean);
  if (records.length === 0) {
    return json({ error: "no valid feedback records" }, 400);
  }

  const statements = [
    env.FEEDBACK_DB.prepare(
      `INSERT INTO feedback_submissions
        (submission_id, app_version, model_version, filter_version, platform,
         domain, submitted_at, record_count)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?)
       ON CONFLICT(submission_id) DO NOTHING`,
    ).bind(
      submissionId,
      text(payload.app_version, 40),
      text(payload.model_version, 80),
      text(payload.filter_version, 80),
      text(payload.platform, 40),
      domain,
      text(payload.submitted_at, 40),
      records.length,
    ),
    ...records.map((record) =>
      env.FEEDBACK_DB.prepare(
        `INSERT OR IGNORE INTO feedback_records
          (submission_id, category, entity, decision, context, occurrence_id)
         VALUES (?, ?, ?, ?, ?, ?)`,
      ).bind(
        submissionId,
        record.category,
        record.entity,
        record.decision,
        record.context,
        record.occurrence_id,
      ),
    ),
    env.FEEDBACK_DB.prepare(
      `INSERT OR IGNORE INTO feedback_submission_privacy
        (submission_id, context_mode)
       VALUES (?, ?)`,
    ).bind(submissionId, contextMode),
  ];

  try {
    await env.FEEDBACK_DB.batch(statements);
  } catch {
    return json({ error: "failed to persist feedback" }, 500);
  }

  return json({ accepted: true, submission_id: submissionId, records: records.length });
}

function attachmentDisposition(filename) {
  const asciiName = filename.replace(/[^\w.-]+/g, "_");
  const encodedName = encodeURIComponent(filename).replace(/['()]/g, escape);
  return `attachment; filename="${asciiName}"; filename*=UTF-8''${encodedName}`;
}

function csvCell(value) {
  const text = String(value ?? "");
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

async function exportFeedback(request, env, format) {
  if (!env.FEEDBACK_TOKEN) {
    return json({ error: "FEEDBACK_TOKEN is not configured" }, 503);
  }
  const url = new URL(request.url);
  const headerToken = request.headers.get("X-BidRedact-Feedback-Token") || "";
  const queryToken = url.searchParams.get("token") || "";
  if (headerToken !== env.FEEDBACK_TOKEN && queryToken !== env.FEEDBACK_TOKEN) {
    return json({ error: "invalid export token" }, 401);
  }

  let results = [];
  try {
    const statement = env.FEEDBACK_DB.prepare(
      `SELECT
         s.submission_id,
         s.submitted_at,
         s.received_at,
         s.app_version,
         s.model_version,
         s.filter_version,
         s.platform,
         s.domain,
         r.category,
         r.decision,
         r.entity,
         r.context,
         r.occurrence_id,
         p.context_mode
       FROM feedback_submissions s
       JOIN feedback_records r ON r.submission_id = s.submission_id
       LEFT JOIN feedback_submission_privacy p ON p.submission_id = s.submission_id
       ORDER BY s.id DESC, r.id ASC
       LIMIT ?`,
    ).bind(MAX_EXPORT_RECORDS);
    const response = await statement.all();
    results = response.results || [];
  } catch {
    return json({ error: "failed to read feedback" }, 500);
  }

  const headers = [
    "submission_id", "submitted_at", "received_at", "app_version",
    "model_version", "filter_version", "platform", "domain", "context_mode",
    "category", "decision", "entity", "context", "occurrence_id",
  ];

  let body;
  let contentType;
  if (format === "jsonl") {
    body = results.map((row) => JSON.stringify(row)).join("\n") + (results.length ? "\n" : "");
    contentType = "application/x-ndjson; charset=utf-8";
  } else {
    const lines = [headers.join(",")];
    for (const row of results) {
      lines.push(headers.map((key) => csvCell(row[key])).join(","));
    }
    body = "\uFEFF" + lines.join("\r\n") + "\r\n";
    contentType = "text/csv; charset=utf-8";
  }

  const filename = `bidredact-feedback-${new Date().toISOString().slice(0, 10)}.${format}`;
  return new Response(body, {
    headers: {
      "Content-Type": contentType,
      "Content-Disposition": attachmentDisposition(filename),
      "Cache-Control": "no-store",
      ...CORS_HEADERS,
    },
  });
}

async function handleManifest(request, env) {
  const object = await env.RELEASE_BUCKET.get("manifest.json");
  if (!object) {
    return json({ error: "manifest not found" }, 404);
  }
  let manifest;
  try {
    manifest = await object.json();
  } catch {
    return json({ error: "invalid manifest" }, 500);
  }
  const downloadKey = text(manifest.download_key, 200).replace(/[^0-9a-zA-Z._-]/g, "");
  if (downloadKey && /\.(zip|dmg|pkg|exe|msi|json)$/i.test(downloadKey)) {
    manifest.download_url = new URL(`/download/${downloadKey}`, request.url).href;
    manifest.url = manifest.download_url;
  }
  return new Response(JSON.stringify(manifest, null, 2), {
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "public, max-age=300",
      ...CORS_HEADERS,
    },
  });
}

async function deleteFeedbackSubmission(request, env, submissionId) {
  const authorization = request.headers.get("Authorization") || "";
  if (!env.ADMIN_TOKEN || authorization !== `Bearer ${env.ADMIN_TOKEN}`) {
    return json({ error: "unauthorized" }, 401);
  }
  const normalizedId = text(submissionId, 64).replace(/[^0-9a-zA-Z_-]/g, "");
  if (!normalizedId) return json({ error: "invalid submission id" }, 400);
  try {
    await env.FEEDBACK_DB.batch([
      env.FEEDBACK_DB.prepare(
        "DELETE FROM feedback_records WHERE submission_id = ?",
      ).bind(normalizedId),
      env.FEEDBACK_DB.prepare(
        "DELETE FROM feedback_submission_privacy WHERE submission_id = ?",
      ).bind(normalizedId),
      env.FEEDBACK_DB.prepare(
        "DELETE FROM feedback_submissions WHERE submission_id = ?",
      ).bind(normalizedId),
    ]);
  } catch {
    return json({ error: "failed to delete feedback" }, 500);
  }
  return json({ accepted: true, submission_id: normalizedId });
}

async function purgeExpiredFeedback(env) {
  const retentionDays = Number(env.FEEDBACK_RETENTION_DAYS || 180);
  if (!Number.isFinite(retentionDays) || retentionDays <= 0) return;
  const cutoff = new Date(Date.now() - retentionDays * 24 * 60 * 60 * 1000).toISOString();
  await env.FEEDBACK_DB.batch([
    env.FEEDBACK_DB.prepare(
      "DELETE FROM feedback_records WHERE submission_id IN (SELECT submission_id FROM feedback_submissions WHERE received_at < ?)",
    ).bind(cutoff),
    env.FEEDBACK_DB.prepare(
      "DELETE FROM feedback_submission_privacy WHERE submission_id IN (SELECT submission_id FROM feedback_submissions WHERE received_at < ?)",
    ).bind(cutoff),
    env.FEEDBACK_DB.prepare(
      "DELETE FROM feedback_submissions WHERE received_at < ?",
    ).bind(cutoff),
  ]);
}

async function handleDownload(request, env) {
  const rawKey = decodeURIComponent(new URL(request.url).pathname.replace(/^\/download\//, ""));
  if (!rawKey || rawKey.includes("/") || rawKey.includes("..") || !/\.(zip|dmg|pkg|exe|msi|json)$/i.test(rawKey)) {
    return json({ error: "invalid download key" }, 400);
  }
  const object = await env.RELEASE_BUCKET.get(`releases/${rawKey}`);
  if (!object) {
    return json({ error: "release not found" }, 404);
  }
  const headers = new Headers(CORS_HEADERS);
  headers.set("Content-Type", object.httpMetadata?.contentType || "application/octet-stream");
  headers.set("Content-Disposition", attachmentDisposition(rawKey));
  if (object.size > 0) {
    headers.set("Content-Length", String(object.size));
  }
  return new Response(object.body, { headers });
}

export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url);
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }
    if (request.method === "GET" && pathname === "/healthz") {
      return json({ ok: true, service: "bidredact-feedback", configured: Boolean(env.FEEDBACK_TOKEN) });
    }
    if (request.method === "POST" && pathname === "/api/v1/auth/request-code") {
      return requestCode(request, env);
    }
    if (request.method === "POST" && pathname === "/api/v1/auth/verify") {
      return verifyCode(request, env);
    }
    if (request.method === "GET" && pathname === "/api/v1/auth/me") {
      return currentUser(request, env);
    }
    if (request.method === "POST" && pathname === "/api/v1/auth/logout") {
      return logout();
    }
    if (request.method === "POST" && pathname === "/api/v1/orders") {
      return createOrder(request, env);
    }
    if (request.method === "POST" && pathname === "/api/v1/orders/lookup") {
      return lookupOrder(request, env);
    }
    if (request.method === "GET" && pathname === "/api/v1/orders/mine") {
      return listOrders(request, env);
    }
    if (request.method === "POST" && pathname.startsWith("/api/v1/admin/orders/")) {
      const orderNo = decodeURIComponent(pathname.split("/").pop() || "");
      return markPaid(request, env, orderNo);
    }
    if (request.method === "DELETE" && pathname.startsWith("/api/v1/admin/feedback/")) {
      const submissionId = decodeURIComponent(pathname.split("/").pop() || "");
      return deleteFeedbackSubmission(request, env, submissionId);
    }
    if (request.method === "GET" && pathname === "/manifest.json") {
      return handleManifest(request, env);
    }
    if (request.method === "GET" && pathname === "/api/v1/feedback/export.csv") {
      return exportFeedback(request, env, "csv");
    }
    if (request.method === "GET" && pathname === "/api/v1/feedback/export.jsonl") {
      return exportFeedback(request, env, "jsonl");
    }
    if (request.method === "GET" && pathname.startsWith("/download/")) {
      return handleDownload(request, env);
    }
    if (request.method === "POST" && pathname === "/api/v1/feedback") {
      return handleFeedback(request, env);
    }
    return json({ error: "not found" }, 404);
  },
  async scheduled(_controller, env, ctx) {
    ctx.waitUntil(purgeExpiredFeedback(env));
  },
};
