"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  deviceOptions,
  durations,
  fetchSiteConfig,
  planKey,
  priceForPlan,
  type DeviceType,
  type DurationKey,
  type SiteConfig,
} from "@/lib/plans";

export function PricingCards() {
  const [device, setDevice] = useState<DeviceType>("single");
  const [duration, setDuration] = useState<DurationKey>("1m");
  const [config, setConfig] = useState<SiteConfig | null>(null);

  useEffect(() => {
    let alive = true;
    fetchSiteConfig().then((data) => {
      if (alive) setConfig(data);
    });
    return () => {
      alive = false;
    };
  }, []);

  return (
    <>
      <div className="plan-switch" role="radiogroup" aria-label="设备数量">
        {deviceOptions.map((item) => {
          const checked = device === item.key;
          return (
            <button
              key={item.key}
              type="button"
              role="radio"
              aria-checked={checked}
              className={checked ? "active" : ""}
              onClick={() => setDevice(item.key)}
            >
              {item.label}
            </button>
          );
        })}
      </div>
      <div className="price-grid-v2 plan-grid-4" role="radiogroup" aria-label="订阅时长">
        {durations.map((item) => {
          const checked = duration === item.key;
          const price = priceForPlan(config, device, item.key);
          return (
            <article
              key={item.key}
              role="radio"
              aria-checked={checked}
              tabIndex={0}
              className={checked ? "selected" : ""}
              onClick={() => setDuration(item.key)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  setDuration(item.key);
                }
              }}
            >
              <h3>{item.title}</h3>
              <div className="amount-v2"><em>¥</em>{price.price}</div>
              <p className="amount-was">{price.original ? `原价 ¥${price.original}` : "\u00a0"}</p>
              {price.discount ? <div className="price-ribbon">立减 ¥{price.discount}</div> : null}
            </article>
          );
        })}
      </div>
      <div className="price-cta">
        <Link className="btn btn-accent" href={`/buy?plan=${planKey(device, duration)}`}>立即购买</Link>
      </div>
    </>
  );
}
