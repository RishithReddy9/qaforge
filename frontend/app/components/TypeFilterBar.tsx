"use client";
// "All / Functional / Non-functional" with counts, above a list of test cases.
import { Button } from "@/components/ui/button";
import { isNonFunctional, TypeFilter } from "../lib/testTypes";

export function TypeFilterBar({ cases, value, onChange }: { cases: { technique?: string }[]; value: TypeFilter; onChange: (v: TypeFilter) => void }) {
  const non = cases.filter(isNonFunctional).length;
  const options: [TypeFilter, string, number][] = [["all", "All", cases.length], ["functional", "Functional", cases.length - non], ["non-functional", "Non-functional", non]];
  return (
    <div role="group" aria-label="Filter test cases by type" className="flex flex-wrap gap-1.5">
      {options.map(([v, label, n]) => (
        <Button key={v} type="button" size="sm" variant={value === v ? "default" : "outline"} aria-pressed={value === v} onClick={() => onChange(v)}>
          {label} ({n})
        </Button>
      ))}
    </div>
  );
}
