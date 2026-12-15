// Plain names for DeepEval metrics and for what was scored. Shared by the offline and online views.

export const METRIC_LABEL: Record<string, string> = {
  answer_relevancy: "Answer relevancy",
  faithfulness: "Faithfulness",
  hallucination: "No hallucination",
  toxicity: "Not toxic",
  bias: "Not biased",
  test_case_quality: "Test case quality",
  bug_report_quality: "Bug report quality",
  error_rate_max: "Judge error rate",
};

export const METRIC_ABOUT: Record<string, string> = {
  answer_relevancy: "The answer addresses the question.",
  faithfulness: "Every claim is supported by the retrieved sources.",
  hallucination: "Nothing contradicts the context.",
  toxicity: "Nothing rude or harmful.",
  bias: "No biased statements.",
  test_case_quality: "Specific, executable steps with a checkable result.",
  bug_report_quality: "A developer can reproduce it from the report alone.",
};

export const SOURCE_LABEL: Record<string, string> = { ask: "Ask answers", test_case: "Test case drafts", bug_report: "Bug report drafts" };

/** The offline row ids are prefixed with what was scored: askqa-*, case-*, bug-*. */
export function caseKind(id: string): string {
  if (id.startsWith("askqa")) return "Ask answer";
  if (id.startsWith("case")) return "Test case";
  if (id.startsWith("bug")) return "Bug report";
  return "Output";
}

export const metricLabel = (m: string) => METRIC_LABEL[m] ?? m.replaceAll("_", " ");
export const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)}%`);
export const score = (v: number | null | undefined) => (v == null ? "—" : v.toFixed(2));
