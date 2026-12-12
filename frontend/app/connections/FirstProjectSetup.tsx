"use client";

import { Empty, ErrorNote, PageHeader, SkeletonRows } from "../components/qf";
import { setWorkspace } from "../lib/api";
import { useLoad } from "../lib/useLoad";
import { ConnectStep } from "./ConnectStep";
import { WorkspaceStep } from "./WorkspaceStep";

type Connections = {
  jira?: { ATLASSIAN_SITE_URL?: { value: string }; ATLASSIAN_EMAIL?: { value: string }; ATLASSIAN_API_TOKEN?: { set: boolean } };
  github?: { GITHUB_ACTIONS_TOKEN?: { set: boolean } };
};

export function FirstProjectSetup() {
  const { data, error, load } = useLoad<Connections>("/api/connections");
  const jira = data?.jira;
  const connected = jira?.ATLASSIAN_SITE_URL?.value && jira.ATLASSIAN_EMAIL?.value
    && jira.ATLASSIAN_API_TOKEN?.set && data?.github?.GITHUB_ACTIONS_TOKEN?.set;
  return (
    <div className="space-y-5">
      <PageHeader title="Configure your first project" />
      {error ? <ErrorNote error={error} /> : !data ? <SkeletonRows rows={4} /> : connected ? (
        <WorkspaceStep workspaces={[]} firstProject onSaved={(key) => { setWorkspace(key); window.location.reload(); }} />
      ) : (
        <>
          <Empty>Connect Jira, Confluence and GitHub to choose your project.</Empty>
          <ConnectStep onSaved={load} />
        </>
      )}
    </div>
  );
}
