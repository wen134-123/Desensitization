"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { DisabledButton } from "@/components/disabled-button";
import { fetchMyUserFeedback, fetchNotifications, hasSessionToken, markNotificationsRead, submitUserFeedback, type UserFeedback } from "@/lib/api";

function fmtTime(value?: string | null) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function FeedbackPage() {
  const [loggedIn, setLoggedIn] = useState(false);
  const [feedbacks, setFeedbacks] = useState<UserFeedback[]>([]);
  const [unreadFeedbackNos, setUnreadFeedbackNos] = useState<string[]>([]);
  const [category, setCategory] = useState<"suggestion" | "bug" | "other">("suggestion");
  const [content, setContent] = useState("");
  const [contact, setContact] = useState("");
  const [status, setStatus] = useState("");
  const [isError, setIsError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState("");
  const toastTimer = useRef<number | null>(null);

  const showToast = (message: string) => {
    setToast(message);
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(""), 3000);
  };

  useEffect(() => () => {
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
  }, []);

  useEffect(() => {
    if (!hasSessionToken()) return;
    setLoggedIn(true);
    void fetchMyUserFeedback()
      .then((result) => setFeedbacks(result.feedbacks))
      .catch(() => undefined);
    void fetchNotifications()
      .then((result) => {
        setUnreadFeedbackNos(result.feedback_nos);
        if (result.feedback_count > 0) void markNotificationsRead("feedback");
      })
      .catch(() => undefined);
  }, []);

  const contentReady = content.trim().length >= 5;

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!contentReady) {
      setStatus("请先填写至少 5 个字的反馈内容");
      setIsError(true);
      return;
    }
    setBusy(true);
    setStatus("提交中…");
    setIsError(false);
    try {
      const result = await submitUserFeedback({
        category,
        content: content.trim(),
        contact: contact.trim(),
      });
      setFeedbacks((items) => [result.feedback, ...items]);
      setContent("");
      setContact("");
      setStatus("");
      setIsError(false);
      showToast("反馈已提交，感谢你的意见。");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "反馈提交失败");
      setIsError(true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page-plain feedback-page">
      <section className="section-v2 feedback-main">
        <div className="container feedback-layout">
          <header className="feedback-page-head">
            <h1>意见反馈</h1>
            <p>功能建议、使用问题或其他意见都可以在这里提交，我们会尽快处理并在右侧展示处理进度。</p>
          </header>
          <article className="feedback-panel">
            <h2>提交反馈</h2>
            {!loggedIn ? (
              <div className="feedback-login-tip">
                <p>登录后可提交反馈并查看历史记录。</p>
                <Link className="btn btn-primary" href="/account">前往登录</Link>
              </div>
            ) : (
              <form onSubmit={submit}>
                <label className="field"><span>反馈类型</span>
                  <select value={category} onChange={(event) => setCategory(event.target.value as "suggestion" | "bug" | "other")}>
                    <option value="suggestion">功能建议</option>
                    <option value="bug">问题反馈</option>
                    <option value="other">其他</option>
                  </select>
                </label>
                <label className="field"><span>反馈内容</span>
                  <textarea
                    rows={7}
                    maxLength={2000}
                    required
                    value={content}
                    placeholder="请描述你的建议或遇到的问题（至少 5 个字）"
                    onChange={(event) => setContent(event.target.value)}
                  />
                </label>
                <label className="field"><span>联系方式（可选，便于回访）</span>
                  <input maxLength={100} value={contact} onChange={(event) => setContact(event.target.value)} />
                </label>
                <div className="order-actions">
                  <DisabledButton
                    className="btn btn-primary"
                    type="submit"
                    disabled={busy || !contentReady}
                    disabledReason={busy ? "正在提交，请稍候" : "请先填写至少 5 个字的反馈内容"}
                  >
                    {busy ? "提交中…" : "提交反馈"}
                  </DisabledButton>
                </div>
                {status && (
                  <p className="legal-updated" style={{ color: isError ? "#b91c1c" : "#15803d", fontWeight: 700 }}>
                    {status}
                  </p>
                )}
              </form>
            )}
          </article>

          <aside className="feedback-panel">
            <h2>反馈历史</h2>
            {feedbacks.length === 0 ? (
              <p className="feedback-empty">暂无反馈记录。</p>
            ) : (
              <div className="feedback-list">
                {feedbacks.map((item) => (
                  <article className="feedback-item" key={item.feedback_no}>
                    <div className="feedback-head">
                      <b>
                        {unreadFeedbackNos.includes(item.feedback_no) && <span className="notify-dot" aria-label="有处理进度更新" />}
                        {item.category_label}
                      </b>
                      <em className={`feedback-status ${item.status === "handled" ? "is-handled" : "is-pending"}`}>
                        {item.status === "handled" ? "已处理" : "待处理"}
                      </em>
                    </div>
                    <p>{item.content}</p>
                    <small>{fmtTime(item.created_at)} · 编号 {item.feedback_no}</small>
                    {item.admin_note && <p className="feedback-reply">处理回复：{item.admin_note}</p>}
                  </article>
                ))}
              </div>
            )}
          </aside>
        </div>
      </section>
      {toast && <div className="site-toast" role="status">{toast}</div>}
    </div>
  );
}
