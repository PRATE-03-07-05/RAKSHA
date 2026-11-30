import type { Assessment } from "../lib/types";

const INPUT_LABELS: Record<string, string> = {
  age: "age", spo2: "SpO₂", respiratory_rate: "respiratory rate",
  temperature: "temperature (°C)", heart_rate: "heart rate",
  systolic: "systolic BP", diastolic: "diastolic BP", pain_score: "pain rating",
  mental_status: "mental status", injury: "injury", chief_complaint: "chief complaint",
};

export function KTASResult({ assessment }: { assessment: Assessment }) {
  const modelLabel = assessment.modelFamily === "NEURAL_NETWORK" ? "Neural network (MLP)"
    : ({ logistic_regression: "Logistic Regression", random_forest: "Random Forest",
         hist_gradient_boosting: "Histogram Gradient Boosting" } as Record<string, string>)[assessment.modelName ?? ""]
      ?? assessment.modelName;
  if (assessment.ktasLevel === undefined) return assessment.fallbackReason
    ? <p className="mb-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-900">{assessment.fallbackReason}</p>
    : null;
  return (
    <div className="mb-4 space-y-2 rounded-lg border border-violet-200 bg-violet-50 p-4 text-sm text-violet-950">
      <p className="font-bold">KTAS research estimate: level {assessment.ktasLevel} / 5</p>
      <p className="text-xs">Lower numbers indicate greater urgency. This estimate is separate from RAKSHA’s rule-based workflow risk.</p>
      {modelLabel && <p className="text-xs">Prediction model: {modelLabel}</p>}
      {typeof assessment.confidence === "number" && <p className="text-xs">Model probability for this level: {(assessment.confidence * 100).toFixed(1)}% · uncalibrated</p>}
      <p className="text-xs">Recorded context: mental status {assessment.inputs.mentalStatus ?? "UNKNOWN"}; injury {assessment.inputs.injury ?? "UNKNOWN"}; pain rating {assessment.inputs.painScore ?? "not recorded"}.</p>
      <p className="text-xs">Inputs used: {assessment.modelFeatures?.map(f => INPUT_LABELS[f] ?? f).join(", ")}</p>
      {!!assessment.missingFeatures?.length && <p className="text-xs">Unavailable inputs handled by trained preprocessing: {assessment.missingFeatures.map(f => INPUT_LABELS[f] ?? f).join(", ")}</p>}
      {!!assessment.modelFactors?.length && <details className="text-xs">
        <summary className="cursor-pointer font-semibold">Model inputs and global feature weights</summary>
        <p className="mt-2">These weights describe the model overall; they do not explain the cause of this patient’s result.</p>
        <ul className="mt-2 list-inside list-disc">{assessment.modelFactors.map(f => <li key={f.label}>{f.label} · {f.detail}</li>)}</ul>
      </details>}
      <p className="text-[11px]">Research prototype trained on Korean emergency-department data. Clinical performance in Indian community care is unvalidated. {assessment.modelVersion}</p>
    </div>
  );
}
