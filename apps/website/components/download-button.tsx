"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchMyOrders, hasSessionToken } from "@/lib/api";

export function DownloadButton() {
  const [hasPaidOrder, setHasPaidOrder] = useState(false);

  useEffect(() => {
    if (!hasSessionToken()) return;
    fetchMyOrders()
      .then((result) => setHasPaidOrder(result.orders.some((order) => order.status === "paid")))
      .catch(() => setHasPaidOrder(false));
  }, []);

  return hasPaidOrder ? (
    <Link className="btn btn-primary" href="/account">查看已购下载</Link>
  ) : (
    <Link className="btn btn-primary" href="/checkout?plan=single">立即购买</Link>
  );
}
