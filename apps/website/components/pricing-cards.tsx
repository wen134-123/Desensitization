"use client";

import Link from "next/link";
import { useState } from "react";

const plans = [
  { key: "single", title: "单设备授权", price: "0.01", note: "", discount: "" },
  { key: "dual", title: "双设备授权", price: "0.02", note: "", discount: "" },
];

export function PricingCards() {
  const [plan, setPlan] = useState("single");

  return (
    <>
      <div className="price-grid-v2" role="radiogroup" aria-label="授权数量">
        {plans.map((item) => {
          const checked = plan === item.key;
          return (
            <article
              key={item.key}
              role="radio"
              aria-checked={checked}
              tabIndex={0}
              className={`${checked ? "selected" : ""}${checked && item.discount ? " has-ribbon" : ""}`}
              onClick={() => setPlan(item.key)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  setPlan(item.key);
                }
              }}
            >
              <h3>{item.title}</h3>
              <div className="amount-v2"><em>¥</em>{item.price}</div>
              {item.note && <div className="amount-was">{item.note}</div>}
              {checked && item.discount && <div className="price-ribbon">{item.discount}</div>}
            </article>
          );
        })}
      </div>
      <div className="price-cta">
        <Link className="btn btn-accent" href={`/buy?plan=${plan}`}>立即购买</Link>
      </div>
    </>
  );
}
