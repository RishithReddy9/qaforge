"use client";
import { ReactNode, useEffect, useState } from "react";
import { Tabs as ShadTabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

export type TabDef = { id: string; label: string; render: () => ReactNode };

/** Page tabs (shadcn). The active tab lives in the URL hash (#tab-id), so it survives a reload and can be linked to. */
export function Tabs({ tabs }: { tabs: TabDef[] }) {
  const [active, setActive] = useState(tabs[0].id);
  useEffect(() => {
    const fromHash = () => { const h = decodeURIComponent(window.location.hash.slice(1)); if (tabs.some((t) => t.id === h)) setActive(h); };
    fromHash();
    window.addEventListener("hashchange", fromHash);
    return () => window.removeEventListener("hashchange", fromHash);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const pick = (id: string) => { setActive(id); window.history.replaceState(null, "", `#${id}`); };
  return (
    <ShadTabs value={active} onValueChange={(v) => pick(String(v))} className="gap-0">
      <TabsList variant="line" className="no-scrollbar mb-6 h-auto w-full justify-start gap-1 overflow-x-auto rounded-none border-b p-0">
        {tabs.map((t) => (
          <TabsTrigger key={t.id} value={t.id}
            className="h-auto flex-none rounded-none px-4 py-3 text-sm font-semibold after:bottom-0 after:bg-ember data-active:text-heading">
            {t.label}
          </TabsTrigger>
        ))}
      </TabsList>
      {tabs.map((t) => <TabsContent key={t.id} value={t.id}>{t.render()}</TabsContent>)}
    </ShadTabs>
  );
}
