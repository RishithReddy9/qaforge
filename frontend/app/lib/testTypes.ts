// Which test cases are non-functional is decided by their technique (see backend/app/agents/nfr_checks.py).
export const NON_FUNCTIONAL = ["usability", "accessibility", "compatibility", "reliability", "security"];

export const isNonFunctional = (c: { technique?: string }) => NON_FUNCTIONAL.includes(c.technique || "");

export type TypeFilter = "all" | "functional" | "non-functional";

export const matchesType = (c: { technique?: string }, filter: TypeFilter) => filter === "all" || isNonFunctional(c) === (filter === "non-functional");
