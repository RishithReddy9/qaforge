"use client";
import { animate, stagger } from "motion";
import { ReactNode, useLayoutEffect, useRef } from "react";

/**
 * The one page-load reveal. When a page mounts, its top-level blocks (header, verdict, cards...) rise in a short
 * stagger, in reading order. Nothing else on the site animates a page or tab change, so motion always means "new page".
 * Content that arrives later (after an API call) simply appears. Skipped for prefers-reduced-motion.
 */
export default function PageReveal({ children }: { children: ReactNode }) {
  const root = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const page = root.current?.firstElementChild;
    if (!page || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const blocks = page.children.length > 1 ? Array.from(page.children).slice(0, 14) : [page];
    const run = animate(blocks, { opacity: [0, 1], transform: ["translateY(14px)", "translateY(0px)"] },
      { duration: 0.55, ease: [0.2, 0.7, 0.2, 1], delay: stagger(0.06) });
    return () => run.cancel();
  }, []);
  return <div ref={root}>{children}</div>;
}
