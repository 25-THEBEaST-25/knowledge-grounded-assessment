import type { Method, PoStatus } from "../../lib/coursePlans";

export const METHODS: Record<Method, { name: string; formula: string }> = {
  weighted_mean: { name: "Weighted mean", formula: "Sum of (CO level × strength) ÷ sum of the strengths" },
  scaled_strength: { name: "Scaled strength", formula: "Sum of (CO level × strength) ÷ (3 × number of COs)" },
};

/** Why there is no figure. Never shown as 0. */
export const NO_VALUE: Record<Exclude<PoStatus, "calculated">, string> = {
  method_not_chosen: "Method not chosen", rule_not_set: "Attainment rule not set", not_mapped: "No CO is mapped to it", no_data: "No data: no mapped CO has a level",
  weights_incomplete: "Assessment weights incomplete",
};
