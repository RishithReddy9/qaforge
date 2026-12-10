"use client";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Skeleton } from "@/components/ui/skeleton";
import { useEffect, useState } from "react";
import { get, send, ApiError } from "../lib/api";
import { Field, FormError } from "./AuthCard";

/** The server's SVG has a fixed pixel size and no viewBox, so CSS scaling crops it. Add a viewBox so it scales whole. */
function fitSvg(svg: string): string {
  const w = svg.match(/<svg[^>]*?\swidth="(\d+(?:\.\d+)?)"/), h = svg.match(/<svg[^>]*?\sheight="(\d+(?:\.\d+)?)"/);
  if (!w || !h || /viewBox=/.test(svg.slice(0, svg.indexOf(">")))) return svg;
  return svg.replace("<svg", `<svg viewBox="0 0 ${w[1]} ${h[1]}"`).replace(/(<svg[^>]*?)\swidth="[^"]*"/, "$1").replace(/(<svg[^>]*?)\sheight="[^"]*"/, "$1");
}

/** Used at first sign-in (forced) and from the account page. Shows QR, verifies a code, then shows recovery codes once. */
export default function MfaEnroll({ onDone }: { onDone: () => void }) {
  const [setup, setSetup] = useState<{ secret: string; uri?: string; qr_svg?: string | null } | null>(null);
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => { get("/api/auth/mfa/setup").then(setSetup).catch((e) => setErr(e.message)); }, []);

  const verify = async (e: React.FormEvent) => {
    e.preventDefault(); setErr(""); setBusy(true);
    try { const r = await send("/api/auth/mfa/enable", { code }); setCodes(r.recovery_codes); }
    catch (e: any) { setErr(e instanceof ApiError ? e.message : "Could not verify the code."); } finally { setBusy(false); }
  };
  const download = () => {
    const blob = new Blob([`QAForge recovery codes\nEach code works once. Keep them somewhere safe.\n\n${codes!.join("\n")}\n`], { type: "text/plain" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "qaforge-recovery-codes.txt"; a.click(); URL.revokeObjectURL(a.href);
  };

  if (codes) return (
    <div>
      <p className="text-sm text-foreground mb-3">Save these recovery codes now. If you lose your phone, each one lets you sign in once. They will not be shown again.</p>
      <div className="mb-3 grid grid-cols-2 gap-2 rounded-lg border bg-muted p-3 font-mono text-sm">{codes.map((c) => <div key={c}>{c}</div>)}</div>
      <div className="flex gap-2 mb-4">
        <Button variant="outline" className="flex-1" onClick={download}>Download</Button>
        <Button variant="outline" className="flex-1" onClick={() => navigator.clipboard?.writeText(codes.join("\n"))}>Copy</Button>
      </div>
      <Label className="mb-4 items-start gap-2 text-sm font-normal"><Checkbox className="mt-0.5" checked={saved} onCheckedChange={(v) => setSaved(v === true)} />I have saved these codes somewhere safe.</Label>
      <Button size="lg" className="w-full" disabled={!saved} onClick={onDone}>Finish</Button>
    </div>
  );

  return (
    <form onSubmit={verify}>
      <FormError text={err} />
      <ol className="text-sm text-foreground space-y-1 mb-4 list-decimal pl-5">
        <li>Install an authenticator app (Microsoft Authenticator, Google Authenticator, 1Password).</li>
        <li>Scan this code, or type the key by hand.</li>
        <li>Enter the 6-digit code it shows.</li>
      </ol>
      {setup ? (
        <div className="mb-4 flex flex-col items-center gap-2">
          {setup.qr_svg ? (
            <div className="h-48 w-48 rounded-lg border bg-[#ffffff] p-3 [&>svg]:w-full [&>svg]:h-full" dangerouslySetInnerHTML={{ __html: fitSvg(setup.qr_svg) }} />
          ) : (
            <Alert className="border-amber/30 bg-amber-soft text-amber"><AlertDescription className="text-amber">
              The QR image can't be drawn because the server is missing the <code>segno</code> package. Run <code>pip install segno</code> and restart the backend to get the QR code. You can still add the account now: in your authenticator choose "Enter a setup key" and type the key below (account: your username, type: time-based).
            </AlertDescription></Alert>
          )}
          <code className="rounded border bg-muted px-2 py-1 text-center font-mono text-xs break-all select-all">{setup.secret}</code>
        </div>
      ) : !err && <Skeleton className="mx-auto mb-4 h-44 w-44" />}
      <Field label="6-digit code"><Input className="h-11 text-center text-lg tracking-[.4em]" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} placeholder="000000" /></Field>
      <Button type="submit" size="lg" className="w-full" disabled={busy || code.length !== 6 || !setup}>{busy ? "Checking…" : "Turn on MFA"}</Button>
    </form>
  );
}
