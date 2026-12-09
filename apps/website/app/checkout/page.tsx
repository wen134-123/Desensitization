"use client";

import Link from "next/link";
import { Suspense, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { parsePlanKey } from "@/lib/plans";

function CheckoutRedirect() {
  const router = useRouter();
  const plan = useSearchParams().get("plan");
  const target = `/buy?plan=${parsePlanKey(plan) ? plan : "single_1m"}`;

  useEffect(() => {
    router.replace(target);
  }, [router, target]);

  return (
    <div className="legal-page">
      <div className="container narrow legal-card">
        <h1>正在前往购买页</h1>
        <p className="legal-updated">下单流程已合并到购买页。<Link href={target}>立即前往</Link></p>
      </div>
    </div>
  );
}

export default function CheckoutPage() {
  return (
    <Suspense fallback={null}>
      <CheckoutRedirect />
    </Suspense>
  );
}
