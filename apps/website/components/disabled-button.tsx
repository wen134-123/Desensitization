"use client";

import type { ButtonHTMLAttributes, MouseEvent } from "react";

let hintTimer: number | null = null;

function showDisabledHint(message: string) {
  if (typeof document === "undefined") return;
  let toast = document.getElementById("disabled-hint-toast");
  if (!toast) {
    toast = document.createElement("div");
    toast.id = "disabled-hint-toast";
    toast.className = "site-toast";
    toast.setAttribute("role", "status");
    document.body.appendChild(toast);
  }
  toast.textContent = message;
  toast.style.display = "block";
  if (hintTimer) window.clearTimeout(hintTimer);
  hintTimer = window.setTimeout(() => {
    if (toast) toast.style.display = "none";
  }, 3000);
}

type DisabledButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  disabledReason?: string;
};

export function DisabledButton({
  disabled,
  disabledReason,
  className = "",
  onClick,
  children,
  type = "button",
  ...rest
}: DisabledButtonProps) {
  const blocked = Boolean(disabled);
  const handleClick = (event: MouseEvent<HTMLButtonElement>) => {
    if (blocked) {
      event.preventDefault();
      event.stopPropagation();
      showDisabledHint(disabledReason || "当前操作暂不可用");
      return;
    }
    onClick?.(event);
  };
  return (
    <button
      {...rest}
      type={type}
      className={`${className}${blocked ? " is-disabled" : ""}`.trim()}
      aria-disabled={blocked || undefined}
      onClick={handleClick}
    >
      {children}
    </button>
  );
}
