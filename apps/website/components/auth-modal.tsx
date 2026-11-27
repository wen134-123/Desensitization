"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { requestCode, verifyCode, setSessionToken } from "@/lib/api";

export function AuthModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [showCode, setShowCode] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  const router = useRouter();

  useEffect(() => {
    if (!open) return;
    const onEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onEscape);
    return () => document.removeEventListener("keydown", onEscape);
  }, [open, onClose]);

  const setMessages = (message: string, isError = false) => {
    setStatus(message);
    setError(isError);
  };

  const sendCode = async () => {
    if (!email.trim()) return setMessages("请输入邮箱地址", true);
    setBusy(true);
    try {
      const result = await requestCode(email.trim());
      setShowCode(true);
      setMessages(
        result.mode === "signup"
          ? "验证码已发送；验证后自动创建账号。"
          : "验证码已发送；验证后登录并关联历史订单。",
      );
    } catch (requestError) {
      setMessages(requestError instanceof Error ? requestError.message : "请求失败", true);
    } finally {
      setBusy(false);
    }
  };

  const verify = async () => {
    setBusy(true);
    try {
      const result = await verifyCode(email.trim(), code.trim());
      setSessionToken(result.token);
      setMessages(
        `${result.is_new_user ? "账号已创建" : "登录成功"}${
          result.linked_orders ? `，已关联 ${result.linked_orders} 个历史订单` : ""
        }。`,
      );
      onClose();
      router.push("/account");
    } catch (verifyError) {
      setMessages(verifyError instanceof Error ? verifyError.message : "请求失败", true);
    } finally {
      setBusy(false);
    }
  };

  if (!open) return null;

  return (
    <div className="site-modal" onClick={(event) => event.target === event.currentTarget && onClose()}>
      <div className="site-modal-card">
        <button className="modal-close" type="button" onClick={onClose} aria-label="关闭">×</button>
        <h2>注册 / 登录</h2>
        <label className="field">
          <span>邮箱</span>
          <input
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        {showCode && (
          <label className="field">
            <span>验证码</span>
            <input
              inputMode="numeric"
              maxLength={6}
              value={code}
              onChange={(event) => setCode(event.target.value)}
            />
          </label>
        )}
        {!showCode ? (
          <button className="btn btn-primary wide" type="button" disabled={busy} onClick={sendCode}>
            发送验证码
          </button>
        ) : (
          <button className="btn btn-primary wide" type="button" disabled={busy} onClick={verify}>
            验证并登录
          </button>
        )}
        <p className="legal-updated" style={{ color: error ? "#b91c1c" : undefined }}>{status}</p>
        <p className="legal-updated">
          继续使用即表示同意 <a href="/terms">用户协议</a> 与 <a href="/privacy">隐私政策</a>。
        </p>
      </div>
    </div>
  );
}
