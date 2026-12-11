// The plain words for things the server names in code.

export const APPROVAL: Record<string, string> = {
  clarify: "Questions",
  review: "Test case review",
  bug: "Bug report",
  low_confidence: "Why it failed",
  automation: "New test code",
  heal: "Test fix",
  publish_pr: "Pull request",
  quarantine: "Skip an unreliable test",
};

export const ACTIVITY: Record<string, string> = {
  story_to_tests: "Test cases",
  automate_story: "Automation",
  failure_triage: "Failure sorting",
  impact_analysis: "Change impact",
  insights: "Summary",
  manual_bug: "Bug report",
};

export const WHY_FAILED: Record<string, string> = {
  product_bug: "Bug in the product",
  flaky: "Unreliable test",
  script_locator: "Test needs updating",
  environment: "Environment problem",
  test_data: "Test data problem",
};
