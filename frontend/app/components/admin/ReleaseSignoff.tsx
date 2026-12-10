"use client";
// Governance page: a person approves or rejects a release; the evidence is frozen with the decision.
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { API, fmtDate, send } from "../../lib/api";
import { useAuth, useMay } from "../../lib/auth";
import { useToast } from "../../lib/toast";
import { useLoad } from "../../lib/useLoad";
import { Empty, ErrorNote } from "../qf";

const link = "text-xs font-semibold text-primary underline underline-offset-2";

export function PackLinks({ query, label }: { query: string; label: string }) {
  if (!useMay("release_approvers")) return <span className="text-xs text-muted-foreground">lead or admin only</span>;
  return (
    <span className="inline-flex gap-3">
      <a className={link} href={`${API}/api/reports/evidence.html?${query}`} aria-label={`${label} as HTML`}>HTML</a>
      <a className={link} href={`${API}/api/reports/evidence.pdf?${query}`} aria-label={`${label} as PDF`}>PDF</a>
    </span>
  );
}

export function ReleaseSignoff({ ready, onSigned }: { ready: boolean; onSigned: () => void }) {
  const { data, error, load } = useLoad<any[]>("/api/governance/signoffs");
  const { me } = useAuth();
  const { toast } = useToast();
  const [release, setRelease] = useState("");
  const [note, setNote] = useState("");
  const [confirming, setConfirming] = useState<"approved" | "rejected" | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // With sign-in off the permission flags are all false although nothing is enforced. The API still decides.
  const canSign = !!me && (!me.auth_enabled || me.permissions?.release_approvers);
  const name = release.trim();

  const submit = async () => {
    const decision = confirming!;
    setConfirming(null); setBusy(true); setErr(null);
    try {
      await send("/api/governance/signoffs", { release: name, decision, note });
      toast(`Release ${name} ${decision}.`, "success");
      setRelease(""); setNote("");
      onSigned();
    } catch (e: any) { setErr(String(e.message || e)); }
    await load(); setBusy(false);
  };

  return (
    <Card><CardHeader><CardTitle>Release sign-off</CardTitle></CardHeader><CardContent>
      <ErrorNote error={error || err} />
      <fieldset disabled={!canSign || busy} className="grid gap-3 sm:grid-cols-[14rem_1fr]">
        <div className="space-y-1.5"><Label htmlFor="so-release">Release</Label><Input id="so-release" maxLength={80} placeholder="e.g. 1.4.0" value={release} onChange={(e) => setRelease(e.target.value)} /></div>
        <div className="space-y-1.5"><Label htmlFor="so-note">Note (required to reject)</Label><Textarea id="so-note" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} /></div>
        <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
          <Button disabled={!name || !ready} onClick={() => setConfirming("approved")}>Approve release</Button>
          <Button variant="danger" disabled={!name || !note.trim()} onClick={() => setConfirming("rejected")}>Reject release</Button>
          {name && <span className="ml-1 text-xs text-muted-foreground">Preview the evidence: <PackLinks query={`release=${encodeURIComponent(name)}`} label="Preview evidence pack" /></span>}
        </div>
      </fieldset>
      <p className="mt-2 text-xs text-muted-foreground">
        {!canSign ? "Only a lead or admin can sign off a release." : !ready ? "Approval is blocked until every readiness blocker below is fixed. You can still reject." : "The evidence is frozen with your decision and cannot be edited later."}
      </p>

      <div className="mt-4">
        {!data?.length ? <Empty>No release has been signed off yet.</Empty> : (
          <Table><TableHeader><TableRow><TableHead>Release</TableHead><TableHead>Decision</TableHead><TableHead>By</TableHead><TableHead>When</TableHead><TableHead>Note</TableHead><TableHead>Evidence pack</TableHead></TableRow></TableHeader><TableBody>
            {data.map((s) => (
              <TableRow key={s.id}>
                <TableCell data-label="Release" className="py-2 pr-3 text-sm font-semibold">{s.release}</TableCell>
                <TableCell data-label="Decision" className="pr-3"><Badge variant={s.decision === "approved" ? "teal" : "rose"}>{s.decision}</Badge>{!s.intact && <Badge variant="rose" className="ml-1">record altered</Badge>}</TableCell>
                <TableCell data-label="By" className="pr-3 text-xs">{s.signed_by}</TableCell>
                <TableCell data-label="When" className="pr-3 text-xs text-muted-foreground">{fmtDate(s.ts)}</TableCell>
                <TableCell data-label="Note" className="max-w-64 pr-3 text-xs text-muted-foreground">{s.note || "—"}</TableCell>
                <TableCell data-label="Evidence pack"><PackLinks query={`signoff=${s.id}`} label={`Evidence pack for ${s.release}`} /></TableCell>
              </TableRow>
            ))}
          </TableBody></Table>
        )}
      </div>

      <Dialog open={!!confirming} onOpenChange={(o) => !o && setConfirming(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{confirming === "approved" ? "Approve" : "Reject"} release {name}?</DialogTitle>
            <DialogDescription>This is recorded under your name with a copy of the current evidence. It cannot be edited or deleted.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirming(null)}>Cancel</Button>
            <Button variant={confirming === "rejected" ? "danger" : "default"} onClick={submit}>{confirming === "approved" ? "Approve release" : "Reject release"}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </CardContent></Card>
  );
}
