"use client";
import { createContext } from "react";
import { send } from "./api";

export type ActiveRun = {
  id: string;
  workflow: string;
  subject: string;
  status: string;
  current_step: string;
  started_at: string;
};

export const ACTIVE_RUN_POLL_MS = 4000;

export function workflowLabel(workflow: string): string {
  return workflow.replace(/_/g, " ").replace("triage", "failure sorting");
}

export async function terminateRun(runId: string) {
  return send<{ ok: boolean; run_id: string; status: string }>(`/api/runs/${runId}/terminate`);
}

export async function retryRun(runId: string) {
  return send<{ ok: boolean; run_id: string; status: string; from_step: string }>(`/api/runs/${runId}/retry`);
}

export async function terminateAllRuns() {
  return send<{ ok: boolean; terminated: number; run_ids: string[] }>("/api/runs/terminate-all");
}

export const ActiveRuns = createContext<{
  data: ActiveRun[] | null;
  error: string | null;
  reload: () => void;
}>({
  data: null,
  error: null,
  reload: () => {},
});
