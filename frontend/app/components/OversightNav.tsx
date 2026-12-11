"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import { OVERSIGHT } from "../lib/nav";

/** The tabs across the admin's AI oversight pages. */
export default function OversightNav() {
  const path = usePathname();
  if (!OVERSIGHT.some((o) => path.startsWith(o.href))) return null;
  return (
    <nav aria-label="AI oversight" className="mb-6 flex gap-1 overflow-x-auto rounded-xl bg-muted p-1">
      {OVERSIGHT.map((o) => (
        <Link key={o.href} href={o.href} aria-current={path.startsWith(o.href) ? "page" : undefined}
          className={cn("whitespace-nowrap rounded-lg px-3 py-1.5 text-sm font-semibold transition-colors",
            path.startsWith(o.href) ? "bg-card text-heading shadow-xs" : "text-muted-foreground hover:text-heading")}>
          {o.label}
        </Link>
      ))}
    </nav>
  );
}
