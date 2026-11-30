/** RAKSHA public landing page. */
import React, { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  HeartHandshake, Stethoscope, Building2, UserRound, Microscope, ClipboardCheck,
  FolderHeart, WifiOff, Route, BrainCircuit,
  ArrowRight, CheckCircle2, Languages,
} from "lucide-react";
import { assessRisk, SYMPTOM_OPTIONS } from "../lib/triage";
import { RiskBadge, Btn } from "../components/ui";
import { useI18n } from "../store/providers";
import { LogoMark } from "../components/shell";
import { cx } from "../lib/utils";

const CHAIN = [
  { icon: <UserRound className="h-5 w-5" />, name: "Patient", note: "Unique RAKSHA ID", village: "Demapur" },
  { icon: <HeartHandshake className="h-5 w-5" />, name: "ASHA / ANM", note: "Home visit · vitals · triage", village: "Field" },
  { icon: <Stethoscope className="h-5 w-5" />, name: "PHC", note: "First medical contact", village: "Demapur" },
  { icon: <Building2 className="h-5 w-5" />, name: "CHC", note: "Referral care · diagnostics", village: "Shirur" },
  { icon: <Microscope className="h-5 w-5" />, name: "Specialist", note: "District hospital · teleconsult", village: "DH" },
  { icon: <ClipboardCheck className="h-5 w-5" />, name: "Follow-up", note: "Loop closed by ASHA", village: "Home" },
];

export function CareChain({ compact }: { compact?: boolean }) {
  return (
    <div className={cx("relative", compact ? "space-y-1.5" : "space-y-2")}>
      {CHAIN.map((c, i) => (
        <React.Fragment key={c.name}>
          <div
            className={cx(
              "anim-fade-up flex items-center gap-3.5 rounded-xl border border-brand-900/10 bg-white/95 shadow-card transition-transform hover:translate-x-1",
              compact ? "px-3 py-2" : "px-4 py-3"
            )}
            style={{ animationDelay: `${i * 90}ms` }}
          >
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-brand-100 text-brand-800">{c.icon}</span>
            <div className="min-w-0 flex-1">
              <p className={cx("font-display font-bold leading-tight text-brand-950", compact ? "text-sm" : "text-[15px]")}>{c.name}</p>
              <p className="truncate text-[11px] text-slate-500">{c.note}</p>
            </div>
            <span className="font-mono text-[10px] font-semibold uppercase tracking-wide text-brand-600">{c.village}</span>
          </div>
          {i < CHAIN.length - 1 && (
            <div className="flex justify-center py-0.5">
              <svg width="14" height="22" aria-hidden="true"><line x1="7" y1="0" x2="7" y2="22" className="dash-flow" stroke="var(--color-brand-500)" strokeWidth="2.4" strokeLinecap="round" /></svg>
            </div>
          )}
        </React.Fragment>
      ))}
      <div className="anim-fade-up flex items-center gap-3 rounded-xl border border-brand-200 bg-brand-50 px-4 py-3 shadow-card" style={{ animationDelay: "560ms" }}>
        <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand-400 text-brand-950"><FolderHeart className="h-5 w-5" /></span>
        <div className="flex-1">
          <p className="font-display text-[15px] font-bold text-brand-950">Longitudinal Health Record</p>
          <p className="text-[11px] text-brand-800">Information follows the patient — every visit, vital and referral in one timeline.</p>
        </div>
      </div>
    </div>
  );
}

function TriageDemo() {
  const [spo2, setSpo2] = useState(97);
  const [temp, setTemp] = useState(37);
  const [hr, setHr] = useState(82);
  const [symptoms, setSymptoms] = useState<string[]>([]);
  const [age] = useState(52);
  const result = useMemo(() => assessRisk({ symptoms, spo2, temp, hr, age, conditions: [], severity: "MILD" }), [spo2, temp, hr, symptoms]);
  const toggle = (s: string) => setSymptoms(x => x.includes(s) ? x.filter(y => y !== s) : [...x, s]);
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="space-y-5 rounded-2xl border border-brand-900/10 bg-white p-4 shadow-card sm:p-6">
        <p className="text-xs font-bold uppercase tracking-[0.14em] text-slate-500">Example observations</p>
        {([
          ["SpO₂", spo2, setSpo2, 70, 100, "%"],
          ["Temperature", temp, setTemp, 35, 41, "°C"],
          ["Heart rate", hr, setHr, 40, 150, "/min"],
        ] as const).map(([label, val, set, min, max, unit]) => (
          <div key={label}>
            <div className="mb-1 flex items-center justify-between text-sm">
              <span className="font-semibold text-brand-950">{label}</span>
              <span className="font-mono text-sm font-bold text-brand-700">{val}{unit}</span>
            </div>
            <input type="range" step={unit === "°C" ? 0.1 : 1} min={min} max={max} value={val} onChange={e => set(Number(e.target.value))} className="w-full" aria-label={label} />
          </div>
        ))}
        <div>
          <p className="mb-2 text-sm font-semibold text-brand-950">Reported symptoms</p>
          <div className="flex flex-wrap gap-1.5">
            {SYMPTOM_OPTIONS.slice(0, 8).map(s => (
              <button key={s} aria-pressed={symptoms.includes(s)} onClick={() => toggle(s)} className={cx("rounded-full border px-3 py-1 text-xs font-medium transition", symptoms.includes(s) ? "border-brand-600 bg-brand-700 text-white" : "border-brand-900/15 bg-white text-slate-600 hover:border-brand-400")}>
                {s}
              </button>
            ))}
          </div>
        </div>
      </div>
      <div className="flex flex-col rounded-2xl border border-brand-900/10 bg-brand-950 p-4 text-white shadow-card sm:p-6">
        <div className="flex items-center justify-between">
          <p className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.14em] text-brand-300"><BrainCircuit className="h-4 w-4" /> Preliminary result</p>
          <RiskBadge level={result.level} size="lg" />
        </div>
        <div className="mt-4 flex-1 space-y-2 overflow-hidden">
          {result.factors.slice(0, 5).map(f => (
            <div key={f.label} className="anim-fade-in flex items-start gap-2.5 rounded-lg bg-white/6 px-3 py-2">
              <span className={cx("mt-1.5 h-2 w-2 shrink-0 rounded-full", f.severity === "critical" ? "bg-rose-400" : f.severity === "high" ? "bg-orange-400" : f.severity === "warn" ? "bg-amber-400" : "bg-emerald-400")} />
              <div>
                <p className="text-sm font-semibold leading-tight">{f.label}</p>
                <p className="text-[11px] text-brand-300">{f.detail}</p>
              </div>
            </div>
          ))}
        </div>
        <p className="mt-4 rounded-lg border border-white/10 bg-white/5 px-3 py-2.5 text-xs leading-relaxed text-brand-200">{result.recommendation}</p>
        <p className="mt-3 text-[11px] font-medium italic text-brand-400">Example only. A clinician reviews assessments in the workspace.</p>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* HOW RAKSHA WORKS — live interactive referral workflow explainer.       */
/* SAFE PRESENTATIONAL DEMO ONLY: local React state, zero backend calls,  */
/* zero database writes. ONE source of truth: currentStageIndex. Every    */
/* tracker pill, badge, title, role, process text and button derives from */
/* WORKFLOW_STAGES[currentStageIndex]. Statuses reuse the canonical       */
/* backend referral lifecycle (CREATED…COMPLETED); labels mapped in one   */
/* place. Backend concepts referenced (referrals table, referral_events   */
/* with actor_id/facility_id/timestamp/transition/notes,                  */
/* POST /referrals/{id}/transition, audit log, FollowUp) verified in      */
/* backend/app/routers/referrals.py + backend/app/models.py.              */
/* ------------------------------------------------------------------ */

type WorkflowStage = {
  id: string;
  label: string;
  title: string;
  description: string;
  role: string;
  facility: string;
  internalProcess: string;
  databaseProcess: string;
  eventProcess: string;
  nextAction: string;
  nextRole: string;
};

const DEMO_CONTEXT = "Sita Devi · Priority clinical evaluation";
const DEMO_REF = "RAK-REF-2026-00211";
const DEMO_ROUTE = "PHC Demapur → CHC Shirur";

const WORKFLOW_STAGES: WorkflowStage[] = [
  {
    id: "created",
    label: "CREATED",
    title: "Referral created",
    description: "The referral is created at the originating healthcare point after the patient's case requires care beyond the current facility.",
    role: "ASHA / ANM / PHC Staff / referring clinician",
    facility: "Originating facility · PHC Demapur",
    internalProcess: "Patient context, referral reason, urgency and destination are captured as a referral record linked to the patient's longitudinal record.",
    databaseProcess: "A referrals row is created (patient, from/to facility, reason, priority, status CREATED).",
    eventProcess: "A CREATED referral_events row is recorded with timestamp (created_at) and actor (actor_id, actor_role).",
    nextAction: "Send the referral to the receiving facility.",
    nextRole: "Referring healthcare worker / PHC",
  },
  {
    id: "sent",
    label: "SENT",
    title: "Referral sent to receiving facility",
    description: "The originating facility has transmitted the referral to the selected destination facility.",
    role: "Referring facility / PHC Staff",
    facility: "PHC Demapur → CHC Shirur",
    internalProcess: "RAKSHA routes the referral into the receiving facility's workflow and notifies the destination team.",
    databaseProcess: "Referral status becomes SENT via POST /referrals/{id}/transition {target: SENT}.",
    eventProcess: "A SENT event records the actor, facility and timestamp (actor_id, facility_id, created_at, notes).",
    nextAction: "Receiving facility acknowledges the referral.",
    nextRole: "Receiving facility staff",
  },
  {
    id: "acknowledged",
    label: "ACKNOWLEDGED",
    title: "Referral acknowledged",
    description: "The receiving facility has confirmed that the referral has been received.",
    role: "Receiving facility staff",
    facility: "Receiving facility · CHC Shirur",
    internalProcess: "The referral is now visible to the receiving side as an actionable case — it is no longer sitting silently at the origin.",
    databaseProcess: "Acknowledgement is recorded against the referral workflow (status ACKNOWLEDGED).",
    eventProcess: "An ACKNOWLEDGED event is appended to the referral timeline with actor and timestamp.",
    nextAction: "Review and accept responsibility for the referral.",
    nextRole: "Receiving clinician / facility",
  },
  {
    id: "accepted",
    label: "ACCEPTED",
    title: "Referral accepted",
    description: "The receiving facility has accepted the referral and is taking responsibility for the next stage of care.",
    role: "Receiving clinician / facility",
    facility: "Receiving facility · CHC Shirur",
    internalProcess: "The case becomes part of the receiving facility's active clinical workflow.",
    databaseProcess: "Referral status becomes ACCEPTED.",
    eventProcess: "An ACCEPTED event is appended with actor and timestamp.",
    nextAction: "Patient arrives at the receiving facility.",
    nextRole: "Receiving facility / front desk / clinical team",
  },
  {
    id: "arrived",
    label: "ARRIVED",
    title: "Patient arrived",
    description: "The patient has reached the receiving facility and the referral is now connected to an actual care encounter.",
    role: "Receiving facility staff",
    facility: "Receiving facility · CHC Shirur",
    internalProcess: "Arrival/check-in links the patient to the active referral workflow.",
    databaseProcess: "Arrival state is recorded against the referral (status ARRIVED).",
    eventProcess: "An ARRIVED event is added to the referral timeline.",
    nextAction: "Begin clinical consultation.",
    nextRole: "Doctor / specialist",
  },
  {
    id: "in-consultation",
    label: "IN CONSULTATION",
    title: "Clinical consultation started",
    description: "The receiving clinician is evaluating the patient and reviewing the relevant referral and health-record context.",
    role: "PHC Doctor / CHC Doctor / Specialist",
    facility: "Receiving facility · CHC Shirur",
    internalProcess: "The clinician can review the patient's relevant longitudinal information and referral history.",
    databaseProcess: "Consultation/encounter information becomes linked to the patient workflow.",
    eventProcess: "An IN_CONSULTATION event is recorded.",
    nextAction: "Provide treatment or care plan.",
    nextRole: "Clinician / care team",
  },
  {
    id: "treatment",
    label: "TREATMENT",
    title: "Treatment / care in progress",
    description: "The patient is receiving the required treatment or care at the receiving facility.",
    role: "Clinician / care team",
    facility: "Receiving facility · CHC Shirur",
    internalProcess: "Clinical actions, treatment and relevant care information are recorded against the patient's record as supported by the application.",
    databaseProcess: "The referral remains active while treatment is in progress.",
    eventProcess: "A TREATMENT event is recorded where supported by the workflow.",
    nextAction: "Complete the referral and initiate follow-up when required.",
    nextRole: "Clinician / follow-up team",
  },
  {
    id: "completed",
    label: "COMPLETED",
    title: "Referral completed",
    description: "The referral lifecycle has reached completion and the referral loop is closed.",
    role: "Receiving clinician / responsible care team",
    facility: "Receiving facility · CHC Shirur",
    internalProcess: "The outcome of the referral is finalized (an outcome is required to complete).",
    databaseProcess: "Referral status becomes COMPLETED (completed_at/outcome set).",
    eventProcess: "A final COMPLETED event closes the referral timeline.",
    nextAction: "Continue follow-up/notification workflow when required.",
    nextRole: "Follow-up team / originating healthcare worker",
  },
];

function RefLoopDemo() {
  const [currentStageIndex, setCurrentStageIndex] = useState(0);
  const currentStage = WORKFLOW_STAGES[currentStageIndex];
  const isLast = currentStageIndex === WORKFLOW_STAGES.length - 1;

  return (
    <div className="rounded-2xl border border-brand-900/10 bg-white p-4 shadow-card sm:p-6">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Referral workflow stages">
        {WORKFLOW_STAGES.map((stage, index) => {
          const complete = index < currentStageIndex;
          const current = index === currentStageIndex;
          return (
            <button
              key={stage.id}
              onClick={() => setCurrentStageIndex(index)}
              aria-label={`Show ${stage.label} stage`}
              aria-current={current ? "step" : undefined}
              className={cx(
                "inline-flex min-h-9 items-center gap-1.5 rounded-full border px-3 text-xs font-semibold capitalize transition-colors",
                current ? "border-brand-800 bg-brand-800 text-white" : "border-brand-900/15 text-brand-900 hover:bg-brand-50",
              )}
            >
              {complete && <CheckCircle2 className="h-3.5 w-3.5 text-brand-600" aria-hidden="true" />}
              {stage.label.toLowerCase()}
            </button>
          );
        })}
      </div>

      <div className="mt-5 grid gap-3 lg:grid-cols-[1.4fr_1fr]">
        <section aria-live="polite" className="rounded-xl bg-linen p-4 sm:p-5">
          <p className="text-sm text-brand-700">{DEMO_ROUTE}</p>
          <p className="mt-2 text-sm text-slate-600">{DEMO_CONTEXT}</p>
          <h3 className="font-display mt-1 text-2xl font-bold leading-tight text-brand-950">{currentStage.title}</h3>
          <p className="mt-3 text-sm leading-relaxed text-slate-700">{currentStage.description}</p>
          <p className="mt-4 text-sm font-semibold text-brand-950">{currentStage.role} · {currentStage.facility}</p>
        </section>

        <section className="flex flex-col items-start rounded-xl bg-brand-900 p-4 text-white sm:p-5">
          <h3 className="font-display text-lg font-semibold">{isLast ? "Follow-up" : "Next step"}</h3>
          <p className="mt-2 text-sm leading-relaxed text-brand-100">{currentStage.nextAction}</p>
          <p className="mb-5 mt-2 text-sm text-brand-200">{currentStage.nextRole}</p>
          {isLast ? (
            <p className="mt-auto inline-flex items-center gap-2 text-sm font-semibold text-brand-100"><CheckCircle2 className="h-4 w-4" /> Workflow completed</p>
          ) : (
            <Btn size="sm" variant="secondary" className="mt-auto" onClick={() => setCurrentStageIndex(currentStageIndex + 1)}>
              Advance step <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Btn>
          )}
        </section>
      </div>

      <details className="mt-4 rounded-lg border border-brand-900/10 px-4 py-3 text-sm text-slate-700">
        <summary className="cursor-pointer font-semibold text-brand-900">How Raksha records this step</summary>
        <p className="mt-3 leading-relaxed">{currentStage.internalProcess}</p>
        <dl className="mt-3 grid gap-3 sm:grid-cols-2">
          <div>
            <dt className="font-semibold">Database update</dt>
            <dd className="mt-1">{currentStage.databaseProcess}</dd>
          </div>
          <div>
            <dt className="font-semibold">Event log</dt>
            <dd className="mt-1">{currentStage.eventProcess}</dd>
          </div>
        </dl>
        <p className="mt-3 text-xs text-slate-600">Example referral {DEMO_REF}. Changes here apply only to the demo.</p>
      </details>
    </div>
  );
}

const HONESTY: { tag: string; items: string[] }[] = [
  { tag: "Implemented", items: ["Auth + RBAC (8 roles)", "Longitudinal record & timeline", "Risk rules and AI-assisted triage review", "Closed-loop referral lifecycle", "Offline queue + Sync Center (IndexedDB)", "District analytics & bottlenecks", "Emergency events + in-app alerts", "Teleconsultation workflow", "Audit logging", "EN / हिंदी / मराठी UI"] },
  { tag: "Mocked / Demo", items: ["Facility bed & stock figures (seeded)", "District map coordinates", "Patient volume history", "AI summary generator (deterministic)"] },
  { tag: "Integration-ready", items: ["ABDM / ABHA adapter interfaces", "HL7 FHIR R4 bundle export (Patient, Observation, Encounter…)", "eSanjeevani teleconsult bridge", "FCM push (isolated adapter)", "SMS emergency fallback (token protocol)"] },
  { tag: "Future", items: ["Live HMIS sync", "Real mapping service", "External LLM summaries", "Biometric attendance"] },
];

export default function Landing() {
  const { t, lang, setLang, langs } = useI18n();
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-50 border-b border-brand-900/10 bg-paper/95 backdrop-blur">
        <div className="mx-auto flex min-h-[68px] max-w-7xl items-center justify-between gap-2 px-4 sm:gap-4 sm:px-8">
          <Link to="/" className="flex shrink-0 items-center gap-2.5" aria-label="Raksha home">
            <LogoMark size={33} />
            <span className="font-display text-[22px] font-bold leading-none tracking-tight text-brand-950">Raksha</span>
          </Link>
          <nav aria-label="Explore Raksha" className="hidden items-center gap-8 text-sm font-semibold text-brand-900 md:flex">
            <a href="#solution" className="hover:underline">How it works</a>
            <a href="#ai" className="hover:underline">Assessment demo</a>
            <a href="#honesty" className="hover:underline">About the prototype</a>
          </nav>
          <div className="flex items-center gap-2 sm:gap-4">
            <label className="relative flex items-center gap-1.5 text-brand-800">
              <Languages className="pointer-events-none absolute left-2 hidden h-4 w-4 min-[400px]:block" aria-hidden="true" />
              <select
                aria-label={t("language")}
                value={lang}
                onChange={e => setLang(e.target.value as typeof lang)}
                className="min-h-10 rounded-lg border border-brand-900/15 bg-transparent pl-2 pr-1 text-xs font-semibold hover:bg-linen min-[400px]:pl-7 sm:pl-8"
              >
                {langs.map(l => <option key={l.code} value={l.code}>{l.label}</option>)}
              </select>
            </label>
            <Link to="/login" className="saffron-action inline-flex min-h-10 items-center gap-2 rounded-lg px-3 text-sm font-semibold sm:px-3.5">
              {t("login")} <ArrowRight className="hidden h-4 w-4 min-[400px]:block" aria-hidden="true" />
            </Link>
          </div>
        </div>
      </header>

      <main>
        <section className="mx-auto grid max-w-7xl items-center gap-8 px-5 pb-10 pt-8 sm:px-8 sm:pb-16 sm:pt-12 lg:grid-cols-[1fr_0.92fr] lg:gap-16 lg:pt-14">
          <div className="py-2 lg:py-10">
            <p className="mb-4 text-sm font-semibold text-brand-700">A workspace for community health teams</p>
            <h1 className="font-editorial text-[clamp(3.55rem,6.65vw,7rem)] leading-[0.92] tracking-[-0.025em] text-brand-950">
              Care that follows <em className="block text-brand-600">the patient.</em>
            </h1>
            <p className="mt-6 max-w-[36ch] text-base leading-relaxed text-slate-600 sm:text-lg">
              Record a home visit, share a referral and follow up with the care team, even when internet access is unreliable.
            </p>
            <div className="mt-7 flex flex-wrap items-center gap-x-6 gap-y-4 sm:mt-9">
              <Link to="/login" className="saffron-action inline-flex min-h-12 items-center gap-3 rounded-lg px-5 text-sm font-semibold transition-colors">
                {t("exploreDemo")} <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <a href="#solution" className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-brand-800 underline decoration-brand-400 underline-offset-4 hover:decoration-brand-800">
                Follow a referral
              </a>
            </div>
          </div>
          <figure className="relative isolate overflow-hidden rounded-[1.6rem] bg-linen sm:rounded-[2rem]">
            <img
              src="/images/raksha-home-visit.webp"
              alt="A community health worker sits with an older woman during a home visit."
              width={1122}
              height={1402}
              fetchPriority="high"
              className="aspect-[5/4] w-full object-cover object-[center_38%] sm:aspect-[1.08] lg:aspect-[0.96]"
            />
            <figcaption className="absolute bottom-3 left-3 rounded-md bg-brand-950/85 px-3 py-1.5 text-xs text-white sm:bottom-4 sm:left-4">
              Home visit · Illustrative image
            </figcaption>
          </figure>
        </section>

        <section aria-label="Core workflows" className="border-y border-brand-900/10 bg-linen">
          <ul className="mx-auto grid max-w-7xl divide-y divide-brand-900/10 px-5 sm:grid-cols-3 sm:divide-x sm:divide-y-0 sm:px-8">
            {[
              { icon: WifiOff, title: "Work offline", body: "Save visits in the field and sync when you reconnect." },
              { icon: FolderHeart, title: "Share the patient record", body: "See observations, visits and referrals in one timeline." },
              { icon: Route, title: "Follow up on referrals", body: "Track who has received a referral and what happens next." },
            ].map(({ icon: Icon, title, body }) => (
              <li key={title} className="flex gap-3.5 py-5 sm:px-5 sm:py-7 sm:first:pl-0">
                <Icon className="mt-1 h-5 w-5 shrink-0 text-brand-700" aria-hidden="true" />
                <div>
                  <h2 className="font-display text-base font-bold text-brand-950">{title}</h2>
                  <p className="mt-1 text-sm leading-relaxed text-slate-600">{body}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section id="solution" className="mx-auto max-w-7xl scroll-mt-24 px-5 py-14 sm:px-8 sm:py-20">
          <div className="mb-7 max-w-xl">
            <h2 className="font-editorial text-5xl leading-none text-brand-950 sm:text-6xl">From home visit to follow-up</h2>
            <p className="mt-3 text-base leading-relaxed text-slate-600">Follow an example referral to see who takes responsibility at each step.</p>
          </div>
          <RefLoopDemo />
          <details className="mt-5 rounded-xl border border-brand-900/12 bg-white px-4 py-3 sm:px-5">
            <summary className="cursor-pointer font-semibold text-brand-900">See the teams involved in a referral</summary>
            <div className="mx-auto mt-4 max-w-xl pb-2"><CareChain compact /></div>
          </details>
        </section>

        <section id="ai" className="scroll-mt-16 border-y border-brand-900/10 bg-linen">
          <div className="mx-auto max-w-7xl px-5 py-14 sm:px-8 sm:py-20">
            <div className="mb-7 max-w-xl">
              <h2 className="font-editorial text-5xl leading-none text-brand-950 sm:text-6xl">See what raises concern</h2>
              <p className="mt-3 text-base leading-relaxed text-slate-600">Change the example observations to see how Raksha’s risk rules flag concerns for the care team.</p>
            </div>
            <TriageDemo />
          </div>
        </section>

        <section id="honesty" className="mx-auto max-w-7xl scroll-mt-24 px-5 py-14 sm:px-8 sm:py-20">
          <h2 className="font-editorial text-5xl leading-none text-brand-950 sm:text-6xl">About the prototype</h2>
          <div className="mt-7 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {HONESTY.map(({ tag, items }) => (
              <details key={tag} className="self-start rounded-xl border border-brand-900/12 bg-white px-4 py-3.5">
                <summary className="cursor-pointer font-semibold text-brand-950">{tag}</summary>
                <ul className="mt-3 space-y-2">
                  {items.map(item => (
                    <li key={item} className="flex items-start gap-2 text-sm leading-snug text-slate-600">
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand-600" aria-hidden="true" /> {item}
                    </li>
                  ))}
                </ul>
              </details>
            ))}
          </div>
        </section>
      </main>

      <footer className="bg-brand-950 py-9 text-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-5 px-5 sm:px-8">
          <div className="flex items-center gap-3">
            <LogoMark size={30} />
            <div>
              <p className="font-display text-lg font-bold">Raksha</p>
              <p className="text-xs text-brand-200">Prototype with seeded demo data · Not for clinical use</p>
            </div>
          </div>
          <Link to="/login" className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-brand-300 px-4 text-sm font-semibold hover:bg-brand-800">
            {t("exploreDemo")} <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>
      </footer>
    </div>
  );
}
