"use client";
import { createContext } from "react";

export type Approval = {
  id: string;
  run_id: string;
  gate: string;
  title: string;
  status: string;
  subject: string;
  created_at: string;
  can_decide: boolean;
  request?: { by: string; note?: string } | null;
};

export const APPROVAL_POLL_MS = 15000;
export const PendingApprovals = createContext<{ data: Approval[] | null; error: string | null; reload?: () => void }>({
  data: null,
  error: null,
});
