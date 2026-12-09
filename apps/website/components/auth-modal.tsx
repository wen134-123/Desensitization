"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { DisabledButton } from "@/components/disabled-button";
import { requestCode, verifyCode, setSessionToken } from "@/lib/api";

export function AuthModal({
  open,
  onClose,
  onSuccess,
  mode,
}: {
  open: boolean;
  onClose: () => void;
  onSuccess?: (email: string) => void;
  mode: "login" | "register";
}) {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [showCode, setShowCode] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  const router = useRouter();

  useEffect(() => {
    if (!open) return;
    setShowCode(false);
    setStatus("");
    setError(false);
    setBusy(false);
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
      onSuccess?.(email.trim());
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

  const emailValid = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.trim());
  const codeValid = /^\d{6}$/.test(code.trim());

  return (
    <div className="site-modal" onClick={(event) => event.target === event.currentTarget && onClose()}>
      <div className="site-modal-card">
        <button className="modal-close" type="button" onClick={onClose} aria-label="关闭">×</button>
        <div className="modal-eyebrow">邮箱验证码登录</div>
        <h2>{mode === "login" ? "登录遂新脱敏" : "注册新账号"}</h2>
        <p className="modal-subtitle">{mode === "login" ? "输入邮箱获取一次性验证码，登录后可查看订单与授权。" : "输入邮箱创建账号，历史订单将按邮箱自动关联。"}</p>
        {mode === "register" && (
          <p className="modal-hint">注册成功后自动获得 3 天客户端试用。</p>
        )}
        <label className="field">
          <span>邮箱</span>
          <input
            type="email"
            autoComplete="email"
            placeholder="name@example.com"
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
              placeholder="6 位数字验证码"
              value={code}
              onChange={(event) => setCode(event.target.value)}
            />
          </label>
        )}
        {!showCode ? (
          <DisabledButton
            className="btn btn-accent wide"
            type="button"
            disabled={busy || !emailValid}
            disabledReason={busy ? "正在发送，请稍候" : "请先填写有效的邮箱地址"}
            onClick={sendCode}
          >
            发送验证码
          </DisabledButton>
        ) : (
          <DisabledButton
            className="btn btn-accent wide"
            type="button"
            disabled={busy || !codeValid}
            disabledReason={busy ? "正在验证，请稍候" : "请输入 6 位邮箱验证码"}
            onClick={verify}
          >
            验证并登录
          </DisabledButton>
        )}
        <p className="legal-updated" style={{ color: error ? "#b91c1c" : undefined }}>{status}</p>
        <p className="legal-updated">
          继续使用即表示同意 <a href="/terms">用户协议</a> 与 <a href="/privacy">隐私政策</a>。
        </p>
      </div>
    </div>
  );
}
