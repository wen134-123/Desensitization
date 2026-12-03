"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchMyOrders, hasSessionToken } from "@/lib/api";

export function DownloadButton({
  className,
  label,
  href = "/download",
}: {
  className?: string;
  label?: string;
  href?: string;
}) {
  const [hasPaidOrder, setHasPaidOrder] = useState(false);

  useEffect(() => {
    if (!hasSessionToken()) return;
    fetchMyOrders()
      .then((result) => setHasPaidOrder(result.orders.some((order) => order.status === "paid")))
      .catch(() => setHasPaidOrder(false));
  }, []);

  return hasPaidOrder ? (
    <Link className={className || "btn btn-primary"} href="/account">查看已购下载</Link>
  ) : (
    <Link className={className || "btn btn-primary"} href={href}>{label || "免费下载"}</Link>
  );
}
