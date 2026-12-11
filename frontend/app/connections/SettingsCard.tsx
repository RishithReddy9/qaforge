"use client";
// The numbers that change how QAForge behaves day to day. Keys and tokens stay in .env or in step 1.
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { send } from "../lib/api";
import { useMay } from "../lib/auth";
import { useToast } from "../lib/toast";
import { useLoad } from "../lib/useLoad";

export function SettingsCard() {
  const admin = useMay("admin_actions");
  const { toast } = useToast();
  const { data } = useLoad<any[]>("/api/admin/settings");
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (data) setValues(Object.fromEntries(data.map((f) => [f.key, String(f.value)]))); }, [data]);
  if (!admin || !data) return null;
  const save = async () => {
    setBusy(true);
    try { await send("/api/admin/settings", { values }, "PUT"); toast("Settings saved. They apply now.", "success"); }
    catch (e: any) { toast(e.message, "error"); }
    setBusy(false);
  };
  return (
    <Card>
      <CardHeader><CardTitle>Day-to-day settings</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          {data.map((f) => (
            <label key={f.key} className="block space-y-1 text-sm">
              <span className="font-semibold text-heading">{f.label}</span>
              <Input type="number" min={f.min} max={f.max} step={f.step} value={values[f.key] ?? ""} onChange={(e) => setValues({ ...values, [f.key]: e.target.value })} />
              {f.help && <span className="block text-xs text-muted-foreground">{f.help}</span>}
            </label>
          ))}
        </div>
        <Button disabled={busy} onClick={save}>{busy ? "Saving…" : "Save settings"}</Button>
      </CardContent>
    </Card>
  );
}
