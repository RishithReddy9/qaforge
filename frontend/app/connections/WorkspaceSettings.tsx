"use client";
// Day-to-day settings for the current workspace.
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { get, send } from "../lib/api";
import { useMay } from "../lib/auth";
import { useToast } from "../lib/toast";

export function WorkspaceSettings() {
  const { toast } = useToast();
  const [internal, setInternal] = useState(false);
  const [modules, setModules] = useState("");
  const [sample, setSample] = useState(0);
  const admin = useMay("admin_actions");
  const [ok, setOk] = useState(false);
  useEffect(() => {
    get("/api/workspace-settings").then((s) => {
      setInternal(!!s.keep_data_internal);
      setModules((s.critical_modules || []).join(", "));
      setSample(s.online_eval_percent ?? 0);
      setOk(true);
    }).catch(() => {});
  }, []);
  if (!ok) return null;
  const save = async () => {
    try {
      await send("/api/workspace-settings", {
        keep_data_internal: internal,
        critical_modules: modules.split(",").map((m) => m.trim()).filter(Boolean),
        ...(admin ? { online_eval_percent: sample } : {}),
      }, "PUT");
      toast("Settings saved.", "success");
    } catch (e: any) { toast(e.message, "error"); }
  };
  return (
    <Card className="mt-5"><CardHeader><CardTitle>Workspace settings</CardTitle></CardHeader><CardContent className="space-y-3">
      <label className="flex items-start gap-2 text-sm"><Checkbox checked={internal} onCheckedChange={(v) => setInternal(!!v)} />
        <span>Keep this workspace’s data on internal model providers</span></label>
      <div className="space-y-1"><Label htmlFor="crit">Critical modules (comma-separated)</Label><Input id="crit" value={modules} onChange={(e) => setModules(e.target.value)} /></div>
      {admin && <div className="space-y-1">
        <Label htmlFor="online-sample">Live work sampled for online evaluation (%)</Label>
        <Input id="online-sample" type="number" min={0} max={100} step={1} value={sample} onChange={(e) => setSample(Number(e.target.value))} />
        <p className="text-xs text-muted-foreground">Applies to cited Ask answers, story runs (up to 5 test case drafts each) and bug report drafts, while managed safety is active. The internal judge receives redacted text, and results show on Evals → Online evals. Set to zero to turn sampling off.</p>
      </div>}
      <Button size="sm" onClick={save} disabled={admin && (!Number.isInteger(sample) || sample < 0 || sample > 100)}>Save settings</Button>
    </CardContent></Card>
  );
}
