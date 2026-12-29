/** The steps of an evaluation (backend/app/services/evaluation_graph.py) in the words faculty read. */
const STEPS: Record<string, string> = {
  load_answer: "Read the answer as it is stored now",
  check_material: "Checked for an answer, an approved rubric and an approved model answer",
  plan_evaluation: "Decided which evaluator this type of answer needs",
  compare_option: "Compared the chosen option with the model answer by fixed rules, without the AI",
  retrieve_context: "Looked up the approved notes and the rubric",
  first_reading: "First AI reading",
  second_reading: "Second AI reading, asked separately",
  validate_reading: "Checked what the AI returned, and that its quotes are in the answer",
  validate_readings: "Checked what the AI returned, and that its quotes are in the answer",
  compare_readings: "Compared the two readings by fixed rules",
  store_proposal: "Checked that no text had changed, then worked out the proposal from the rubric",
  assess_confidence: "Weighed how sure the handwriting reading, the question match and the AI were",
  flag_for_person: "Marked the answer for a closer look",
  offer_as_candidate: "Found nothing that calls for a closer look",
  record_outcome: "Recorded the outcome and left the marks to a person",
};

export const stepInWords = (step: string) => STEPS[step] ?? step.replaceAll("_", " ");
