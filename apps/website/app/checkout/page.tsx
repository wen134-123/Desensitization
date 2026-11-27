import { Suspense } from "react";
import { CheckoutForm } from "./checkout-form";

export default function CheckoutPage() {
  return (
    <Suspense fallback={<div className="legal-page"><div className="container narrow legal-card">加载下单页…</div></div>}>
      <CheckoutForm />
    </Suspense>
  );
}
