"use client";

import { useEffect, useState } from "react";
import { fetchSiteConfig } from "@/lib/plans";

const FALLBACK = "/hero-banner.webp";

export function HeroBanner() {
  const [slides, setSlides] = useState<string[]>([]);
  const [index, setIndex] = useState(0);

  useEffect(() => {
    let alive = true;
    fetchSiteConfig().then((config) => {
      if (!alive) return;
      const urls = (config?.banners ?? []).map((banner) => banner.url).filter(Boolean);
      if (urls.length) {
        setSlides(urls);
        setIndex(0);
      }
    });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (slides.length <= 1) return;
    const timer = setInterval(() => {
      setIndex((current) => (current + 1) % slides.length);
    }, 5000);
    return () => clearInterval(timer);
  }, [slides.length]);

  const shown = slides.length ? slides : [FALLBACK];
  const activeIndex = slides.length ? index % slides.length : 0;

  return (
    <div className="hero-slides" aria-hidden={slides.length <= 1}>
      {shown.map((src, position) => (
        <img
          key={`${src}-${position}`}
          src={src}
          alt=""
          className={position === activeIndex ? "active" : ""}
          loading={position === 0 ? "eager" : "lazy"}
        />
      ))}
      {slides.length > 1 ? (
        <div className="hero-dots" role="tablist" aria-label="首页 Banner 切换">
          {slides.map((src, position) => (
            <button
              key={`dot-${src}-${position}`}
              type="button"
              role="tab"
              aria-selected={position === activeIndex}
              aria-label={`第 ${position + 1} 张`}
              className={position === activeIndex ? "active" : ""}
              onClick={() => setIndex(position)}
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}
