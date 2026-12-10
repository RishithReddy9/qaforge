# One-time application onboarding

**Stories about AI features.** When a Jira story mentions a chatbot, assistant, LLM, prompt, summarisation and so on, the Test Designer automatically adds AI standard conditions (hallucination, injection, leak, PII, refusal, consistency, fairness, robustness). There is no separate AI-testing page.

## Steps (sidebar: "App onboarding")
Done once per application; the human stays in the loop.

1. **Scan and draft.** Give a short key (for example `PAY`) and the source folder. QAForge reads file names, manifests and route declarations, never `.env` files, keys or certificates, and strips credentials from the git remote. It drafts: stack, run/test commands, base URL, modules with a risk level, routes, test folders, CI files, risks and open questions. The AI only writes descriptive text; commands, paths and URLs always come from the scan or from you.
2. **Review and fill the gaps.** Edit any field. Required before confirming: name, source folder or repo URL, test command, base URL, at least one module. Use "Verify" to check the folder, the commands and (optionally) that the app answers.
3. **Confirm.** A lead or admin confirms once (role `onboarding_approvers` in the policy). The profile is then locked and versioned, and written to the audit log.
4. **Agents use it.** The test designer, automation engineer, self-healing, requirements analyst and triage agents receive a short summary of the confirmed profile in their prompts.
5. **Stay current.** "Check drift" rescans the folder and lists what changed (new modules, routes, commands, frameworks). "Revise" starts a new version that needs a new confirmation.

Allowed folders default to the project, its parent and your home folder. Set `ONBOARDING_ROOTS` (path-separated list) to allow others.
Approvals stay on: onboarding never lets an agent write to Jira, TestRail or code without the existing human approvals.
