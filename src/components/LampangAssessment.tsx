import type { Assessment, LampangIntake } from "../lib/types";
import { KTASResult } from "./KTASResult";
import { Field, Input, Select } from "./ui";

// Category labels adapted from the Lampang study, DOI 10.20944/preprints202408.0428.v1.
// Only categories present in the fitted model's intake data are offered here.
const COMPLAINTS = [
  ["1", "Abdominal, back, pelvic or groin pain"], ["2", "Allergic reaction"], ["3", "Animal bite"],
  ["4", "Bleeding without injury"], ["5", "Breathing difficulty"], ["6", "Cardiac arrest"],
  ["7", "Chest pain"], ["8", "Choking"], ["9", "Diabetes-related complaint"], ["10", "Environmental hazard"],
  ["12", "Headache or neck pain"], ["13", "Psychiatric or behavioral complaint"],
  ["14", "Overdose or poisoning"], ["15", "Obstetric or gynecological complaint"], ["16", "Seizure"],
  ["17", "General illness, weakness or other"], ["18", "Possible stroke symptoms"],
  ["19", "Unresponsiveness or loss of consciousness"], ["20", "Pediatric emergency complaint"],
] as const;

const CATEGORIES = [
  { key: "sex", label: "Sex recorded at intake", options: [["female", "Female"], ["male", "Male"]] },
  { key: "complaint_code", label: "Coded chief complaint", options: COMPLAINTS },
  { key: "carrier", label: "Who brought the patient", options: [
    ["self", "Self"], ["relative", "Relative"], ["friend", "Friend"], ["citizen", "Bystander"],
    ["refer", "Referred from another facility"], ["als", "ALS"], ["bls", "BLS"],
    ["fr/emr", "FR/EMR"], ["other", "Other"],
  ] },
  { key: "transport", label: "Arrival mobility", options: [["walk", "Walked"], ["stretcher", "Stretcher"], ["wheelchair", "Wheelchair"], ["carry", "Carried"]] },
  { key: "shift", label: "Intake shift", options: [["morning", "Morning"], ["noon", "Noon"], ["night", "Night"]] },
] as const;

export function LampangFields({ intake, onChange }: { intake: LampangIntake; onChange: (value: LampangIntake) => void }) {
  return (
    <fieldset className="min-w-0 space-y-4 rounded-xl border border-violet-200 bg-violet-50 p-4 sm:p-5">
      <legend className="px-2 font-display text-base font-bold text-violet-950">Lampang ESI intake</legend>
      <p className="max-w-[65ch] text-sm leading-relaxed text-slate-700">The research model covers patients aged 16 and older with no recorded injury or pregnancy. Incomplete intake information goes to clinician review.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Glasgow Coma Scale (3–15)">
          <Input type="number" min={3} max={15} step={1} value={intake.gcs ?? ""} placeholder="Not recorded"
            onChange={e => onChange({ ...intake, gcs: e.target.value ? Number(e.target.value) : undefined })} />
        </Field>
        {CATEGORIES.map(({ key, label, options }) => (
          <Field key={key} label={label}>
            <Select value={intake[key] ?? ""} onChange={e => onChange({ ...intake, [key]: e.target.value || undefined })}>
              <option value="">Not recorded</option>
              {options.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
            </Select>
          </Field>
        ))}
      </div>
    </fieldset>
  );
}

const REVIEW_REASONS: Record<string, string> = {
  BELOW_CONFIDENCE_CUTOFF: "The model’s confidence was below the cutoff.",
  MISSING_INTAKE_FIELDS: "Some model inputs were missing.",
  OUTSIDE_RESEARCH_SCOPE: "The model covers ages 16 and older with no recorded injury or pregnancy. An unknown injury status also requires review.",
  INVALID_BLOOD_PRESSURE_PAIR: "Check the blood-pressure pair. Both values can be left blank if unmeasured.",
  UNSUPPORTED_MEASUREMENT: "One or more measurements are outside the model’s supported inputs.",
  UNSUPPORTED_INTAKE_CATEGORY: "One or more intake categories are unfamiliar to the model.",
  MODEL_UNAVAILABLE: "The Lampang model service is unavailable.",
};

export function AssessmentModelResult({ assessment }: { assessment: Assessment }) {
  const esi = assessment.esi;
  if (!esi && assessment.inputs?.researchModel !== "LAMPANG_ESI") return <KTASResult assessment={assessment} />;
  if (assessment.pendingSync) return <p className="mb-3 text-xs text-slate-600">Lampang ESI assessment will run after sync.</p>;
  const estimated = esi?.status === "RESEARCH_ESTIMATE";
  const intake = assessment.inputs?.esiIntake;
  return (
    <div className={`mb-4 space-y-2 rounded-xl border p-4 text-sm ${estimated ? "border-violet-200 bg-violet-50 text-violet-950" : "border-amber-200 bg-amber-50 text-amber-950"}`}>
      <p className="font-display text-base font-bold">{estimated ? `Lampang ESI research estimate: level ${esi.level} / 5` : "Lampang ESI · Clinician review"}</p>
      {estimated && esi.confidence !== null
        ? <p className="text-xs">Model confidence: {(esi.confidence * 100).toFixed(1)}%. Lower ESI levels indicate greater urgency.</p>
        : <p className="text-xs">{REVIEW_REASONS[esi?.reason ?? ""] ?? "A clinician should review this assessment."}</p>}
      <p className="text-xs">Research estimate trained on Lampang Hospital data. Raksha’s workflow risk and referral actions come from its separate rules.</p>
      {intake && <details className="text-xs">
        <summary className="cursor-pointer font-semibold">Recorded ESI inputs</summary>
        <ul className="mt-1">
          <li>Glasgow Coma Scale: {intake.gcs ?? "Not recorded"}</li>
          {CATEGORIES.map(({ key, label, options }) => <li key={key}>{label}: {options.find(([value]) => value === intake[key])?.[1] ?? "Not recorded"}</li>)}
        </ul>
      </details>}
    </div>
  );
}
