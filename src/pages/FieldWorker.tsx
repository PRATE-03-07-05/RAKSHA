import { PatientPortalActivation } from "../components/PatientPortalActivation";
import { AssessmentModelResult, LampangFields } from "../components/LampangAssessment";
/** ASHA / ANM / PHC Staff workspace — built for small screens, low connectivity, big actions. */
import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  UserPlus, Search, HeartPulse, Activity, BrainCircuit, Signpost, ClipboardList,
  RefreshCw, Users, ChevronRight, CheckCircle2, AlertTriangle, CloudOff, Database,
  ArrowLeft, ArrowRight, MapPin, Phone, Baby, Stethoscope, Wifi, ShieldCheck, Clock3,
} from "lucide-react";
import { api, getDB, subscribe, facilityName, followUpState, isOverdue } from "../store/backend";
import { SYMPTOM_OPTIONS } from "../lib/triage";
import { useAuth, useApi, useConn, useI18n, useToast } from "../store/providers";
import { Card, StatCard, Pill, RiskBadge, RefStatusBadge, Btn, Input, Field, Select, Textarea, Spinner, EmptyState, Banner, KV, SectionHead, Avatar } from "../components/ui";
import { DashboardHeader } from "../components/DashboardHeader";
import { QRCode } from "../components/QRCode";
import type { Patient, Assessment, Referral, MentalStatus, Presence, LampangIntake } from "../lib/types";
import { fmtD, fmtDT, relTime, todayISO, cx, daysUntil, ageFrom } from "../lib/utils";

/* ------------------------------------------------------------ dashboard */

export function FieldDashboard() {
  const { user } = useAuth();
  const { t, lang } = useI18n();
  const { counts, offline } = useConn();
  const nav = useNavigate();
  const patQ = useApi(() => api.searchPatients(user as never, ""), [user?.id], true);
  const fuQ = useApi(() => api.listFollowUps(user as never), [user?.id], true);
  const refQ = useApi(() => api.listReferrals(user as never), [user?.id], true);

  const derived = useMemo(() => {
    const db = getDB();
    const pids = new Set((patQ.data ?? []).map(p => p.id));
    const today = todayISO();
    const latestByPatient = new Map<string, Assessment>();
    db.assessments.forEach(a => {
      if (!pids.has(a.patientId)) return;
      const cur = latestByPatient.get(a.patientId);
      if (!cur || a.ts > cur.ts) latestByPatient.set(a.patientId, a);
    });
    return {
      todayTasks: (fuQ.data ?? []).filter(f => f.date === today && f.status === "SCHEDULED").length,
      overdue: (fuQ.data ?? []).filter(f => followUpState(f) === "OVERDUE").length,
      highRisk: [...latestByPatient.values()].filter(a => a.level === "HIGH" || a.level === "CRITICAL"),
      pendingRefs: (refQ.data ?? []).filter(r => !["COMPLETED", "CANCELLED"].includes(r.status)),
      unconfirmed: [...latestByPatient.values()].filter(a => !a.confirmed),
      latestByPatient,
    };
  }, [patQ.data, fuQ.data, refQ.data]);

  if (patQ.loading) return <Spinner label={t("loading")} />;

  const role = user!.role;
  const registrationDesk = role === "PHC_STAFF";
  const workspace = registrationDesk ? "registrationDesk" : role === "ANM" ? "subCentreVisits" : "fieldVisits";
  const date = new Date().toLocaleDateString(`${lang}-IN`, { weekday: "long", day: "numeric", month: "long" });
  const actions = [
    registrationDesk
      ? { key: "riskAssessment", icon: HeartPulse, to: "/app/assess" } as const
      : { key: "registerPatient", icon: UserPlus, to: "/app/register" } as const,
    { key: "searchPatient", icon: Search, to: "/app/patients" },
    { key: "followups", icon: ClipboardList, to: "/app/followups" },
    { key: "syncCenter", icon: RefreshCw, to: "/app/sync" },
  ] as const;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <DashboardHeader role={role} eyebrow={`${t(workspace)} · ${date}`} title={`${t("welcome")}, ${user!.name}`}>
        <Link to={registrationDesk ? "/app/register" : "/app/assess"} className="dashboard-action saffron-action mt-4">
          {t(registrationDesk ? "registerPatient" : "riskAssessment")} <ArrowRight className="h-4 w-4 shrink-0" aria-hidden="true" />
        </Link>
      </DashboardHeader>

      <h2 className="font-display mb-3 text-xl font-bold tracking-tight text-brand-950">Today's work</h2>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard label="Today's tasks" value={derived.todayTasks} sub="Follow-ups due today" icon={<ClipboardList className="h-4 w-4" />} onClick={() => nav("/app/followups")} />
        <StatCard label="Overdue" value={derived.overdue} sub="Follow-ups past date" icon={<AlertTriangle className="h-4 w-4" />} tone={derived.overdue > 0 ? "red" : "brand"} onClick={() => nav("/app/followups")} />
        <StatCard label={t("highRisk")} value={derived.highRisk.length} sub="Patients flagged HIGH/CRITICAL" icon={<HeartPulse className="h-4 w-4" />} tone={derived.highRisk.length > 0 ? "amber" : "brand"} onClick={() => nav("/app/patients")} />
        <StatCard label="Unsynced records" value={counts.pending} sub={counts.pending > 0 ? "Waiting to sync" : offline ? "No records queued" : "All synced"} icon={<RefreshCw className="h-4 w-4" />} tone={counts.pending > 0 ? "amber" : "brand"} onClick={() => nav("/app/sync")} />
      </div>

      <div>
        <h2 className="font-display mb-3 text-xl font-bold tracking-tight text-brand-950">Quick actions</h2>
        <div className="grid grid-cols-2 gap-2.5 md:grid-cols-4">
          {actions.map(({ key, icon: Icon, to }) => (
            <Link key={key} to={to} className="flex min-h-14 items-center gap-2.5 rounded-xl border border-brand-900/12 bg-white px-3 py-2 text-sm font-semibold leading-snug text-brand-950 hover:border-brand-400 hover:bg-brand-50">
              <Icon className="h-4 w-4 shrink-0 text-brand-700" aria-hidden="true" />
              {t(key)}
            </Link>
          ))}
        </div>
      </div>

      {(derived.overdue > 0 || derived.pendingRefs.some(isOverdue) || derived.unconfirmed.length > 0) && (
        <div className="space-y-2">
          {(fuQ.data ?? []).filter(f => followUpState(f) === "OVERDUE").slice(0, 3).map(f => {
            const p = getDB().patients.find(x => x.id === f.patientId);
            const ref = f.referralId ? getDB().referrals.find(r => r.id === f.referralId) : undefined;
            return (
              <Banner key={f.id} tone="danger">
                <b>⚠ FOLLOW-UP OVERDUE</b> — {p?.name} ({p?.rakId}){ref ? ` · Referral: ${facilityName(ref.fromFacilityId)} → ${facilityName(ref.toFacilityId)}` : ""} · Expected {Math.abs(daysUntil(f.date))} day(s) ago.
                <b> Action:</b> contact patient / healthcare worker. <Link to="/app/followups" className="underline">Open</Link>
              </Banner>
            );
          })}
          {derived.pendingRefs.filter(isOverdue).slice(0, 2).map(r => {
            const p = getDB().patients.find(x => x.id === r.patientId);
            return (
              <Banner key={r.id} tone="warning">
                <b>Referral {r.code} not acknowledged / patient not arrived.</b> {p?.name} ({p?.rakId}) · {facilityName(r.fromFacilityId)} → {facilityName(r.toFacilityId)} · expected {fmtD(r.expectedDate)}.
              </Banner>
            );
          })}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title={`${t("highRisk")} — my patients`} action={<Link to="/app/patients" className="text-xs font-bold text-brand-700">All patients</Link>}>
          {derived.highRisk.length === 0 && <p className="py-6 text-center text-sm text-slate-600">No high-risk patients right now.</p>}
          <div className="space-y-2">
            {derived.highRisk.map(a => {
              const p = getDB().patients.find(x => x.id === a.patientId);
              return (
                <Link key={a.id} to={`/app/assess?patient=${a.patientId}`} className="flex items-center justify-between gap-3 rounded-lg border border-brand-900/10 p-3 transition hover:border-brand-300 hover:bg-brand-50/50">
                  <div className="flex items-center gap-3">
                    <Avatar name={p?.name ?? "?"} />
                    <div>
                      <p className="text-sm font-bold text-brand-950">{p?.name}</p>
                      <p className="font-mono text-[10px] text-brand-500">{p?.rakId} · {relTime(a.ts)}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <RiskBadge level={a.level} />
                    {!a.confirmed && <Pill tone="amber">unconfirmed</Pill>}
                  </div>
                </Link>
              );
            })}
          </div>
        </Card>
        <Card title="Pending referrals">
          {derived.pendingRefs.length === 0 && <p className="py-6 text-center text-sm text-slate-400">No pending referrals.</p>}
          <div className="space-y-2">
            {derived.pendingRefs.slice(0, 5).map(r => {
              const p = getDB().patients.find(x => x.id === r.patientId);
              return (
                <div key={r.id} className="flex items-center justify-between gap-3 rounded-lg border border-brand-900/10 p-3">
                  <div>
                    <p className="text-sm font-bold text-brand-950">{p?.name}</p>
                    <p className="text-[11px] text-slate-500">{facilityName(r.fromFacilityId)} → {facilityName(r.toFacilityId)} · {fmtD(r.expectedDate)}</p>
                  </div>
                  <RefStatusBadge status={r.status} overdue={isOverdue(r)} />
                </div>
              );
            })}
          </div>
        </Card>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------- registration */

const CONDITIONS = ["Hypertension", "Type 2 Diabetes", "Asthma", "Heart disease", "Kidney disease", "TB (on treatment)"];

export function RegisterPage() {
  const { user } = useAuth();
  const { t } = useI18n();
  const { toast } = useToast();
  const nav = useNavigate();
  const [f, setF] = useState({ name: "", dob: "", gender: "FEMALE" as Patient["gender"], phone: "", village: user?.village ?? "", address: "", emergencyContact: "", emergencyPhone: "", conditions: [] as string[], allergies: "", pregnant: false, consent: false, phcId: "" });
  const [saving, setSaving] = useState(false);
  const [done, setDone] = useState<Patient | null>(null);
  const [credentials, setCredentials] = useState<{ email: string; temporary_password: string } | null>(null);
  const [loginEmail, setLoginEmail] = useState("");
  const registerLock = useRef(false);
  const set = (k: string, v: unknown) => setF(x => ({ ...x, [k]: v }));

  const facilities = useApi(() => api.listFacilities(user as never), [user?.id]);
  const isFieldWorker = user?.role === "ASHA" || user?.role === "ANM" || user?.role === "DISTRICT_ADMIN";
  const phcs = (facilities.data ?? []).filter(p => p.type === "PHC" &&
    (!user?.district || !p.district || p.district.toLowerCase() === user.district.toLowerCase()));
  const villageMatches = phcs.filter(p => p.village.trim().toLowerCase() === f.village.trim().toLowerCase());
  const assignedPhc = isFieldWorker
    ? f.phcId || (villageMatches.length === 1 ? villageMatches[0].id : "")
    : user?.facilityId ?? "";

  const submit = async () => {
    if (!f.name.trim() || !f.dob || !f.village.trim() || !f.consent) { toast("Name, date of birth, village and consent are required.", "warning"); return; }
    if (isFieldWorker && !assignedPhc) { toast("Choose the assigned PHC before registering.", "warning"); return; }
    if (registerLock.current) return;
    registerLock.current = true; setSaving(true);
    try {
      const p = await api.registerPatient(user as never, {
        name: f.name.trim(), dob: f.dob, age: ageFrom(f.dob), gender: f.gender, phone: f.phone || "—",
        village: f.village.trim(), address: f.address || f.village, emergencyContact: f.emergencyContact || "—",
        emergencyPhone: f.emergencyPhone || "—", conditions: f.conditions,
        allergies: f.allergies ? f.allergies.split(",").map(s => s.trim()).filter(Boolean) : [],
        pregnant: f.gender === "FEMALE" ? f.pregnant : undefined,
        phcId: assignedPhc,
      }, loginEmail.trim() || undefined);
      const { credentials: issued, ...patient } = p;
      setCredentials(issued ?? null); setDone(patient);
      toast("Patient successfully registered.", "success");
    } catch (e) { toast(e instanceof Error ? e.message : "Registration failed", "error"); }
    registerLock.current = false; setSaving(false);
  };

  if (done) {
    return (
      <div className="mx-auto max-w-lg space-y-5">
        <Card className="text-center">
          <CheckCircle2 className="mx-auto h-12 w-12 text-emerald-600" />
          <h1 className="font-display mt-3 text-2xl font-extrabold text-brand-950">Patient successfully registered.</h1>
          <p className="mt-1 text-sm text-slate-500">Print or photograph this card — the ID follows the patient across every facility.</p>
          <div className="mx-auto mt-5 w-fit rounded-2xl border-2 border-brand-800 bg-white p-5 shadow-pop">
            <p className="font-display text-lg font-extrabold text-brand-950">{done.name}</p>
            <p className="text-xs text-slate-500">{done.age} yrs · {done.gender.toLowerCase()} · {done.village}</p>
            <p className="mt-2 font-mono text-sm font-bold tracking-wider text-brand-700">{done.rakId}</p>
            <div className="mt-3 flex justify-center"><QRCode value={`${window.location.origin}/qr/patient/${done.id}`} size={132} /></div>
            <p className="mt-2 text-[10px] font-semibold uppercase tracking-wide text-slate-400">Scan to view patient info</p>
          </div>
          <div className="mt-5 flex justify-center gap-2">
            <Btn variant="secondary" onClick={() => { setDone(null); setCredentials(null); setLoginEmail(""); setF({ name: "", dob: "", gender: "FEMALE", phone: "", village: user?.village ?? "", address: "", emergencyContact: "", emergencyPhone: "", conditions: [], allergies: "", pregnant: false, consent: false, phcId: "" }); }}><UserPlus className="h-4 w-4" /> Register another</Btn>
            <Btn onClick={() => nav(`/app/patients/${done.id}`)}>View record <ArrowRight className="h-4 w-4" /></Btn>
          </div>
        </Card>
        {credentials ? <Card title="Patient sign-in details" className="no-print"><div className="space-y-3 text-sm"><Banner tone="info">Share privately, once. No email or SMS is sent. Patient must choose a new password on first sign-in.</Banner><KV k="Login email" v={credentials.email} mono /><KV k="Temporary password" v={credentials.temporary_password} mono /><div className="flex flex-wrap gap-2"><Btn variant="secondary" onClick={() => void navigator.clipboard.writeText(`Patient ID: ${done.rakId}\nEmail: ${credentials.email}\nTemporary password: ${credentials.temporary_password}`).then(() => toast("Copied privately")).catch(() => toast("Select the details to copy manually", "warning"))}>Copy credentials</Btn><Btn variant="ghost" onClick={() => setCredentials(null)}>Hide credentials</Btn></div></div></Card> : <PatientPortalActivation key={done.id} patient={done} />}
        <Btn variant="secondary" className="no-print w-full" onClick={() => window.print()}>Print patient card (without password)</Btn>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <SectionHead kicker="New patient" title={t("registerPatient")} />
      <Card>
        <div className="space-y-4">
          <div className="text-xs font-semibold tracking-wide text-brand-700">01 / Patient details</div>
          <Field label={t("name")} required><Input value={f.name} onChange={e => set("name", e.target.value)} placeholder="e.g. Sita Devi" /></Field>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <Field label="Date of birth" required><Input type="date" max={todayISO()} value={f.dob} onChange={e => set("dob", e.target.value)} /></Field>
            <Field label={t("gender")} required>
              <Select value={f.gender} onChange={e => set("gender", e.target.value)}>
                <option value="FEMALE">Female</option><option value="MALE">Male</option><option value="OTHER">Other</option>
              </Select>
            </Field>
            <Field label={t("phone")}><Input value={f.phone} onChange={e => set("phone", e.target.value)} placeholder="98xxx-xxxxx" /></Field>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label={t("village")} required><Input value={f.village} onChange={e => set("village", e.target.value)} /></Field>
            <Field label="Address"><Input value={f.address} onChange={e => set("address", e.target.value)} placeholder="House / landmark" /></Field>
          </div>
          <Field label="Patient login email (optional)" hint="Leave blank for an automatic RAKSHA login address. Offline registrations use a generated address after sync."><Input type="email" value={loginEmail} onChange={e => setLoginEmail(e.target.value)} placeholder="name@example.com" /></Field>
          <div className="border-t border-slate-200 pt-4 text-xs font-semibold tracking-wide text-brand-700">02 / Care assignment</div>
          {isFieldWorker && <Field label="Assigned PHC" required hint="This PHC will see the patient and their assessments in its registry.">
            <Select value={assignedPhc} onChange={e => set("phcId", e.target.value)} disabled={facilities.loading}>
              <option value="">Choose primary health centre…</option>
              {phcs.map(p => <option key={p.id} value={p.id}>{p.name} — {p.village}</option>)}
            </Select>
            {facilities.error && <p className="mt-1 text-xs text-amber-700">PHC list unavailable. Reconnect or <button type="button" className="underline" onClick={facilities.reload}>retry</button>.</p>}
          </Field>}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Emergency contact"><Input value={f.emergencyContact} onChange={e => set("emergencyContact", e.target.value)} placeholder="Name (relation)" /></Field>
            <Field label="Emergency phone"><Input value={f.emergencyPhone} onChange={e => set("emergencyPhone", e.target.value)} /></Field>
          </div>
          <Field label="Known medical conditions">
            <div className="flex flex-wrap gap-1.5">
              {CONDITIONS.map(c => (
                <button type="button" key={c} onClick={() => set("conditions", f.conditions.includes(c) ? f.conditions.filter(x => x !== c) : [...f.conditions, c])}
                  className={cx("rounded-full border px-3 py-1.5 text-xs font-semibold transition", f.conditions.includes(c) ? "border-brand-700 bg-brand-700 text-white" : "border-brand-900/15 bg-white text-slate-600")}>
                  {c}
                </button>
              ))}
            </div>
          </Field>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Allergies" hint="Comma separated"><Input value={f.allergies} onChange={e => set("allergies", e.target.value)} placeholder="Penicillin, …" /></Field>
            {f.gender === "FEMALE" && (
              <label className="flex items-center gap-3 self-end rounded-lg border border-brand-900/10 bg-brand-50/60 px-3 py-2.5">
                <input type="checkbox" checked={f.pregnant} onChange={e => set("pregnant", e.target.checked)} className="h-4 w-4 accent-brand-700" />
                <span className="inline-flex items-center gap-2 text-sm font-semibold text-brand-900"><Baby className="h-4 w-4 text-brand-600" /> Currently pregnant</span>
              </label>
            )}
          </div>
          <label className="flex items-start gap-3 rounded-lg border border-brand-200 bg-brand-50 p-3.5">
            <input type="checkbox" checked={f.consent} onChange={e => set("consent", e.target.checked)} className="mt-0.5 h-4 w-4 accent-brand-700" />
            <span className="text-xs leading-relaxed text-brand-900">
              <b>Consent:</b> the patient agrees that their health information is shared with their care team (ASHA, PHC, CHC, district hospital) through RAKSHA, with every access logged. Consent can be limited at any time.
            </span>
          </label>
          <Btn size="lg" className="w-full" onClick={() => void submit()} loading={saving}><UserPlus className="h-5 w-5" /> {t("registerPatient")}</Btn>
        </div>
      </Card>
    </div>
  );
}

/* -------------------------------------------------------------- patients */

export function PatientsPage() {
  const { user } = useAuth();
  const { t } = useI18n();
  const [q, setQ] = useState("");
  const { toast } = useToast();
  const [archiving, setArchiving] = useState<string | null>(null);
  const patQ = useApi(() => api.searchPatients(user as never, q), [q, user?.id], true);
  const latest = useMemo(() => {
    const db = getDB();
    const m = new Map<string, Assessment>();
    db.assessments.forEach(a => { if (!m.has(a.patientId)) m.set(a.patientId, a); });
    return m;
  }, [patQ.data]);

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <SectionHead kicker="Registry" title={t("patients")} right={(user?.role === "ASHA" || user?.role === "ANM" || user?.role === "PHC_STAFF" || user?.role === "DISTRICT_ADMIN") ? <Link to="/app/register"><Btn size="sm"><UserPlus className="h-4 w-4" /> {t("registerPatient")}</Btn></Link> : undefined} />
      <div className="relative">
        <Search className="absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
        <Input className="pl-10" placeholder={`${t("searchPatient")} — RAKSHA ID, name or phone…`} value={q} onChange={e => setQ(e.target.value)} aria-label={t("searchPatient")} />
      </div>
      {patQ.loading ? <Spinner /> : (patQ.data ?? []).length === 0 ? <EmptyState icon={<Users className="h-8 w-8" />} title="No patients match" hint="Try a different name, RAK-PAT ID or phone number." /> : (
        <div className="overflow-hidden rounded-xl border border-brand-900/10 bg-white shadow-card">
          {(patQ.data ?? []).map((p, i) => {
            const a = latest.get(p.id);
            return (
              <div key={p.id} className={cx("flex items-center gap-2 px-4 py-2", i > 0 && "border-t border-slate-200")}><Link to={`/app/patients/${p.id}`} className="flex min-w-0 flex-1 flex-wrap items-center gap-3 py-2 hover:bg-brand-50/70 sm:flex-nowrap">
                <Avatar name={p.name} />
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-center gap-2 text-sm font-bold text-brand-950">
                    {p.name}
                    {p.archived && <Pill tone="slate">Archived</Pill>}
                    {p.consent === "LIMITED" && <Pill tone="red">consent limited</Pill>}
                    {p.pregnant && <Pill tone="clay">pregnant</Pill>}
                  </p>
                  <p className="font-mono text-[11px] text-brand-500">{p.rakId} · {p.age}y {p.gender === "FEMALE" ? "F" : p.gender === "MALE" ? "M" : "O"} · {p.village} · <Phone className="inline h-3 w-3" /> {p.phone}</p>
                </div>
                <div className="flex items-center gap-2">
                  {a && <RiskBadge level={a.level} />}
                  <ChevronRight className="h-4 w-4 text-slate-300" />
                </div>
              </Link>{user?.role === "DISTRICT_ADMIN" && <Btn size="sm" variant="secondary" loading={archiving === p.id} disabled={!!archiving} onClick={async () => { if (!window.confirm(p.archived ? "Restore registry record? Re-enable portal login separately in Users if appropriate." : "Archive this patient and disable their portal? Medical history is retained.")) return; setArchiving(p.id); try { await api.archivePatient(user as never, p.id, !p.archived); patQ.reload(); toast(p.archived ? "Record restored" : "Patient archived"); } catch(e) { toast(e instanceof Error ? e.message : "Update failed", "error"); } finally { setArchiving(null); } }}>{p.archived ? "Restore" : "Archive"}</Btn>}</div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/* ----------------------------------------------------- assessment wizard */

export function ReferralPanel({ patient, assessment, onDone, fromFacilityId, parentReferral }: { patient: Patient; assessment?: Assessment | null; onDone: (r: Referral) => void; fromFacilityId?: string; parentReferral?: Referral }) {
  const { user } = useAuth();
  const { t } = useI18n();
  const { toast } = useToast();
  const level = assessment?.level;
  const origin = fromFacilityId ?? user?.facilityId ?? patient.phcId;
  const recQ = useApi(() => api.recommendFacilities(user as never, {
    fromFacilityId: origin,
    needsEmergency: level === "CRITICAL" || level === "HIGH",
    needsOxygen: (assessment?.inputs.spo2 ?? 100) < 94,
    specialty: undefined,
  }), [patient.id, assessment?.id, origin]);
  const [toFacilityId, setToFacilityId] = useState<string | null>(null);
  const [form, setForm] = useState({ reason: "", priority: (parentReferral?.priority ?? (level === "CRITICAL" ? "EMERGENCY" : level === "HIGH" ? "URGENT" : "PRIORITY")) as Referral["priority"], expectedDate: todayISO(level === "CRITICAL" || level === "HIGH" || parentReferral?.priority === "EMERGENCY" ? 0 : 1), followUpDate: parentReferral ? "" : todayISO(7), summary: "" });
  const [saving, setSaving] = useState(false);
  const submission = useRef<string | null>(null);
  const dispatchLock = useRef(false);
  const dest = toFacilityId;
  const facilities = useApi(() => api.listFacilities(user as never), [user?.id]);
  const facilityOptions = (facilities.data ?? []).filter(f => f.id !== origin);
  const sourceType = (facilities.data ?? []).find(f => f.id === origin)?.type;
  const demoId = sourceType === "SUBCENTRE" ? "F-PHC-01" : sourceType === "PHC" ? "F-CHC-01" : sourceType === "CHC" ? "F-DH-01" : null;
  const demoFacility = facilityOptions.find(f => f.id === demoId && f.clinicians?.some(d => d.demo_login && d.on_duty));
  const ranked = [...facilityOptions].sort((a,b) => Number(b.id === demoFacility?.id) - Number(a.id === demoFacility?.id) || (recQ.data?.find(x=>x.facility.id===b.id)?.score ?? -1) - (recQ.data?.find(x=>x.facility.id===a.id)?.score ?? -1) || a.name.localeCompare(b.name));
  const selected = ranked.find(f => f.id === dest);
  const { offline } = useConn();
  const [staffing, setStaffing] = useState<{ id: string; assigned: number; onDuty: number; warnings: string[] } | null>(null);
  const [staffingError, setStaffingError] = useState(false);
  useEffect(() => {
    let live = true; setStaffing(null); setStaffingError(false);
    if (dest && !offline) void api.checkStaffing(user as never, dest, form.priority, (assessment?.inputs.spo2 ?? 100) < 94, form.priority === "EMERGENCY" || form.priority === "URGENT").then(s => { if (live) setStaffing({ id: dest, ...s }); }).catch(() => { if (live) setStaffingError(true); });
    return () => { live = false; };
  }, [dest, offline, form.priority, user?.id]);

  const submit = async () => {
    if (dispatchLock.current) return;
    if (!dest) { toast("Choose a destination facility.", "warning"); return; }
    if (form.reason.trim().length < 4) { toast("Enter a referral reason with at least four characters.", "warning"); return; }
    dispatchLock.current = true; setSaving(true);
    try {
      const v = assessment?.inputs;
      const vit = v ? [v.spo2 ? `SpO₂ ${v.spo2}%` : null, v.temp ? `Temp ${v.temp}°C` : null, v.hr ? `HR ${v.hr}` : null, v.sys ? `BP ${v.sys}/${v.dia}` : null].filter(Boolean).join(" · ") : undefined;
      submission.current ??= crypto.randomUUID();
      const r = await api.createReferral(user as never, {
        patientId: patient.id, fromFacilityId: origin, toFacilityId: dest,
        reason: form.reason, priority: form.priority, expectedDate: form.expectedDate, followUpDate: form.followUpDate,
        clinicalSummary: `${form.summary || `${patient.name}, ${patient.age}y. ${v?.symptoms.join(", ") ?? ""}. ${vit ?? ""} AI-assisted level: ${level ?? "—"}.`}${assessment ? ` Assessment ${assessment.id}: ${assessment.confirmed ? "clinician confirmed" : "preliminary — clinician review pending"}.` : ""}`,
        vitalsSnapshot: vit, submissionId: submission.current, parentReferralId: parentReferral?.id,
      });
      toast(
        r.pendingSync
          ? `Referral saved offline — pending synchronization. It is NOT delivered to ${facilityName(dest)} until synced.`
          : `Referral ${r.code} created & sent to ${facilityName(dest)}.`,
        r.pendingSync ? "warning" : "success",
      );
      onDone(r);
    } catch (e) { toast(e instanceof Error ? e.message : "Failed", "error"); }
    dispatchLock.current = false; setSaving(false);
  };

  return (
    <div className="space-y-4">
      <div>
        <div className="mb-3 flex items-center justify-between gap-3"><h3 className="font-semibold text-brand-950">Receiving facility</h3><span className="text-xs text-slate-500">Select a destination</span></div>
        {facilities.loading ? <Spinner /> : facilities.error ? <Banner tone="warning">Facility directory unavailable. <button className="underline" onClick={facilities.reload}>Retry</button></Banner> : <>
          {demoFacility && <button type="button" className={cx("destination-demo", dest === demoFacility.id && "destination-selected")} onClick={() => { setToFacilityId(demoFacility.id); }} aria-pressed={dest === demoFacility.id}>
            <span className="destination-eyebrow">Standard demo route</span><strong>{demoFacility.name}</strong><span>{demoFacility.village} · {demoFacility.type}</span>
            {demoFacility.clinicians?.filter(d=>d.demo_login).map(d=><span key={d.demo_login}>{d.name} · {d.demo_login} · {d.on_duty ? "On duty (recorded)" : "Off duty (recorded)"}</span>)}
            <span className="text-xs">For demonstration convenience, not a clinical recommendation.</span>
          </button>}
          <Field label="Choose destination" required><Select value={dest ?? ""} onChange={e => setToFacilityId(e.target.value || null)}><option value="">Select a facility…</option>{ranked.map(f => <option key={f.id} value={f.id}>{f.id === demoFacility?.id ? "Demo route · " : ""}{f.name} — {f.village || f.type} · {f.clinicians?.[0]?.name ?? "No clinician assigned"}</option>)}</Select></Field>
          {selected && <div className="destination-details"><b>{selected.name}</b><p className="text-xs text-slate-600">{selected.village} · {selected.district} · {selected.type} · {selected.doctorsOnDuty ?? "Unknown"} on duty / {selected.doctorsAssigned ?? "Unknown"} assigned</p>{selected.clinicians?.map((d,i)=><p key={i} className="text-sm">{d.name}{d.specialty ? ` · ${d.specialty}` : ""} — {d.on_duty ? "On duty" : "Off duty"}{d.demo_login ? ` · ${d.demo_login}` : ""}</p>)}{recQ.data?.find(x=>x.facility.id===selected.id)?.reasons.map(reason=><p key={reason} className="text-xs text-slate-600">{reason}</p>)}</div>}
          {(recQ.data ?? []).length > 0 && <details className="border-b border-slate-200 pb-3"><summary className="cursor-pointer text-sm font-semibold text-brand-700">Compare suggested facilities and resources</summary><div className="mt-2 divide-y divide-slate-200">{(recQ.data ?? []).filter(rc=>rc.facility.id!==origin).map(rc=><button type="button" key={rc.facility.id} onClick={()=>setToFacilityId(rc.facility.id)} className="block w-full py-3 text-left hover:bg-brand-50"><b className="text-sm">{rc.facility.name}</b><p className="text-xs text-slate-600">{rc.reasons.join(" · ")}</p></button>)}</div></details>}
        </>}
      </div>
      {staffing && staffing.id === dest && !staffing.onDuty && <Banner tone="warning"><b>No clinician recorded on duty at this destination.</b> District administration is alerted in-app when an active administrator is assigned to this district. Choose an alternative if appropriate; do not delay emergency care. Staffing records are demo/recorded availability, not verified live coverage.</Banner>}
      {staffing && staffing.id === dest && staffing.onDuty > 0 && <Banner tone="info">Recorded staffing: {staffing.onDuty} of {staffing.assigned} clinicians marked on duty. Confirm real availability independently.</Banner>}
      {staffing && staffing.id === dest && staffing.warnings.length > 0 && <Banner tone="warning">Recorded resource gap: {staffing.warnings.join("; ")}. Confirm capabilities and consider an alternative. District administration is alerted in-app where assigned.</Banner>}
      {(staffingError || offline) && <Banner tone="warning">Live staffing check unavailable. Referral can still be recorded; verify coverage directly.</Banner>}
      <div className="grid grid-cols-2 gap-3">
        <Field label={t("reason")} required><Input value={form.reason} onChange={e => setForm(f => ({ ...f, reason: e.target.value }))} placeholder="Why refer?" /></Field>
        <Field label={t("priority")} required>
          <Select value={form.priority} onChange={e => setForm(f => ({ ...f, priority: e.target.value as never }))}>
            <option>ROUTINE</option><option>PRIORITY</option><option>URGENT</option><option>EMERGENCY</option>
          </Select>
        </Field>
        <Field label="Expected date" required><Input type="date" min={todayISO()} value={form.expectedDate} onChange={e => setForm(f => ({ ...f, expectedDate: e.target.value }))} /></Field>
        <Field label="Follow-up date"><Input type="date" min={todayISO()} value={form.followUpDate} onChange={e => setForm(f => ({ ...f, followUpDate: e.target.value }))} /></Field>
      </div>
      <Field label="Clinical summary"><Textarea value={form.summary} onChange={e => setForm(f => ({ ...f, summary: e.target.value }))} placeholder="Brief history, vitals, treatment given…" /></Field>
      <Btn size="lg" className="w-full" loading={saving} disabled={!dest || (!!parentReferral && offline)} onClick={() => void submit()}><Signpost className="h-5 w-5" /> {parentReferral?.status === "TREATMENT" ? "Complete & refer onward" : t("createReferral")} → {dest ? facilityName(dest) : "…"}</Btn>
    </div>
  );
}

export function AssessFlow() {
  const nav = useNavigate();
  const { user } = useAuth();
  const { offline } = useConn();
  const { t } = useI18n();
  const { toast } = useToast();
  const [step, setStep] = useState(1);
  const activeStep = useRef<HTMLLIElement>(null);
  const previousStep = useRef(step);
  useEffect(() => {
    if (previousStep.current === step) return;
    previousStep.current = step;
    activeStep.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: "instant" });
  }, [step]);
  const [q, setQ] = useState("");
  const [debQ, setDebQ] = useState("");
  useEffect(() => {
    const h = setTimeout(() => setDebQ(q), 300);
    return () => clearTimeout(h);
  }, [q]);
  const [patient, setPatient] = useState<Patient | null>(null);
  const [visit, setVisit] = useState({ complaint: "", symptoms: [] as string[], observations: "", notes: "", location: "" });
  const [vitals, setVitals] = useState({ sys: "", dia: "", temp: "", spo2: "", hr: "", rr: "", weight: "" });
  const [clinical, setClinical] = useState({ painScore: "", painPresent: "UNKNOWN" as Presence, mentalStatus: "UNKNOWN" as MentalStatus, injury: "UNKNOWN" as Presence });
  const [esiIntake, setEsiIntake] = useState<LampangIntake>({});
  const [assessment, setAssessment] = useState<Assessment | null>(null);
  useEffect(() => subscribe(() => {
    setAssessment(current => current?.pendingSync
      ? getDB().assessments.find(a => a.replacesLocalId === current.id) ?? current
      : current);
  }), []);
  const [confirming, setConfirming] = useState(false);
  const submission = useRef<string | null>(null);
  const [checkingReview, setCheckingReview] = useState(false);
  const [showReferral, setShowReferral] = useState(false);
  const patQ = useApi(() => (debQ.length >= 2 ? api.searchPatients(user as never, debQ) : Promise.resolve([])), [debQ]);
  const [searchParams, setSearchParams] = useSearchParams();
  const preselect = searchParams.get("patient");
  const savedAssessmentId = searchParams.get("assessment");
  const preQ = useApi(() => (preselect ? api.getPatient(user as never, preselect).then(r => [r.patient]).catch(() => []) : Promise.resolve([])), [preselect]);
  const suggestedPatient = patient ?? preQ.data?.[0];
  const savedQ = useApi(async () => {
    if (!savedAssessmentId || !preselect || assessment?.id === savedAssessmentId || offline) return null;
    const saved = await api.getAssessment(user, savedAssessmentId);
    if (saved.patientId !== preselect) throw new Error("This assessment belongs to a different patient.");
    return saved;
  }, [savedAssessmentId, preselect, assessment?.id, offline]);

  useEffect(() => {
    const saved = savedQ.data;
    const selectedPatient = preQ.data?.[0];
    if (!saved || saved.id !== savedAssessmentId || selectedPatient?.id !== saved.patientId) return;
    setPatient(selectedPatient);
    setAssessment(saved);
    setStep(3);
  }, [savedQ.data, preQ.data, savedAssessmentId]);

  const assessmentId = assessment?.pendingSync ? undefined : assessment?.id;
  useEffect(() => {
    if (assessmentId && patient && savedAssessmentId !== assessmentId) {
      setSearchParams({ patient: patient.id, assessment: assessmentId }, { replace: true });
    }
  }, [assessmentId, patient, savedAssessmentId, setSearchParams]);

  const run = async () => {
    if (!patient || confirming) return;
    if (visit.symptoms.length === 0 && !visit.complaint.trim() && !Object.values(vitals).some(v => v.trim() !== "") && !clinical.painScore.trim() && clinical.painPresent === "UNKNOWN" && clinical.mentalStatus === "UNKNOWN" && clinical.injury === "UNKNOWN") { toast("Record at least one symptom or vital.", "warning"); return; }
    setConfirming(true);
    try {
      if (Object.values(vitals).some(v => v.trim() !== "" && !Number.isFinite(Number(v)))) {
        toast("Enter numeric vital measurements or leave them blank.", "warning"); return;
      }
      const num = (s: string) => {
        if (s.trim() === "") return undefined;
        const n = Number(s);
        return Number.isFinite(n) ? n : undefined;
      };
      const inRange = (v: number | undefined, lo: number, hi: number) => v === undefined || (v >= lo && v <= hi);
      const sys = num(vitals.sys), dia = num(vitals.dia), temp = num(vitals.temp),
        spo2 = num(vitals.spo2), hr = num(vitals.hr), rr = num(vitals.rr), weight = num(vitals.weight);
      if (!inRange(spo2, 1, 100) || !inRange(temp, 30, 45) || !inRange(hr, 20, 250) ||
          !inRange(rr, 4, 80) || !inRange(sys, 40, 300) || !inRange(dia, 20, 200) || !inRange(weight, 1, 300) ||
          [spo2, hr, rr, sys, dia].some(v => v !== undefined && !Number.isInteger(v))) {
        toast("Vitals out of plausible range — use Celsius for temperature and whole numbers for SpO₂, HR and RR.", "warning"); return;
      }
      const painScore = num(clinical.painScore);
      if ((clinical.painScore.trim() !== "" && painScore === undefined) || !inRange(painScore, 0, 10) ||
          (clinical.painPresent === "NO" && painScore !== undefined && painScore > 0)) {
        toast("Check the pain rating (0–10) and pain-present answer.", "warning"); return;
      }
      if (esiIntake.gcs !== undefined && (!Number.isInteger(esiIntake.gcs) || !inRange(esiIntake.gcs, 3, 15))) {
        toast("Glasgow Coma Scale must be a whole number from 3 to 15.", "warning"); return;
      }
      const anyVital = [sys, dia, temp, spo2, hr, rr, weight].some(v => v !== undefined);
      const hasVisit = visit.complaint.trim() || visit.symptoms.length || visit.observations.trim() || visit.notes.trim();
      submission.current ??= crypto.randomUUID();
      const a = await api.assessTriage(user as never, patient.id, {
        symptoms: visit.symptoms, sys, dia, temp, spo2, hr, rr,
        age: patient.age, pregnant: patient.pregnant, conditions: patient.conditions, chiefComplaint: visit.complaint,
        painScore, painPresent: clinical.painPresent, mentalStatus: clinical.mentalStatus, injury: clinical.injury,
        researchModel: "LAMPANG_ESI", esiIntake,
      }, {
        submissionId: submission.current,
        visit: hasVisit ? { ...visit, location: visit.location || patient.village } : undefined,
        vitals: anyVital ? { systolic: sys, diastolic: dia, temperature: temp, spo2,
          heart_rate: hr, respiratory_rate: rr, weight_kg: weight, device: "Field kit" } : undefined,
      });
      setAssessment(a);
      setStep(3);
    } catch (e) { toast(e instanceof Error ? e.message : "Failed", "error"); }
    finally { setConfirming(false); }
  };

  const refreshReview = async () => {
    if (!assessmentId) return;
    setCheckingReview(true);
    try {
      const saved = await api.getAssessment(user, assessmentId);
      setAssessment(current => current?.id === saved.id ? saved : current);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Could not check review status. Try again when online.", "error");
    } finally {
      setCheckingReview(false);
    }
  };

  const clearObservations = () => {
    submission.current = null;
    setVisit({ complaint: "", symptoms: [], observations: "", notes: "", location: "" });
    setVitals({ sys: "", dia: "", temp: "", spo2: "", hr: "", rr: "", weight: "" });
    setClinical({ painScore: "", painPresent: "UNKNOWN", mentalStatus: "UNKNOWN", injury: "UNKNOWN" });
    setEsiIntake({});
  };

  const selectPatient = (nextPatient: Patient) => {
    if (patient && patient.id !== nextPatient.id) clearObservations();
    setPatient(nextPatient);
    setStep(2);
  };

  const reset = () => {
    setSearchParams({}, { replace: true });
    setStep(1);
    setPatient(null);
    setQ("");
    setAssessment(null);
    setShowReferral(false);
    clearObservations();
  };

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <header>
        <h1 className="font-display text-3xl font-bold tracking-tight text-brand-950 sm:text-4xl">{t("riskAssessment")}</h1>
        <p className="mt-2 max-w-lg text-sm text-slate-600">Record a patient’s observations and review the next step in their care.</p>
      </header>
      <ol aria-label="Assessment progress" className="grid grid-cols-3 gap-1 rounded-xl border border-brand-900/10 bg-white p-1.5 sm:gap-2 sm:p-2">
        {["Find patient", "Record observations", "Review & refer"].map((label, i) => {
          const current = i + 1 === step;
          const complete = i + 1 < step;
          return (
            <li key={label} ref={current ? activeStep : undefined} tabIndex={current ? -1 : undefined} aria-current={current ? "step" : undefined} className={cx(
              "flex min-h-15 flex-col items-center justify-center gap-1.5 rounded-lg px-1.5 py-2 text-center text-xs font-semibold leading-tight sm:flex-row sm:justify-start sm:gap-2.5 sm:px-3 sm:text-sm",
              current ? "bg-brand-100 text-brand-950" : "text-slate-600",
            )}>
              <span aria-hidden="true" className={cx("flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs", current || complete ? "bg-brand-700 text-white" : "bg-linen text-slate-700")}>
                {complete ? <CheckCircle2 className="h-4 w-4" /> : i + 1}
              </span>
              {complete && <span className="sr-only">Completed. </span>}
              {label}
            </li>
          );
        })}
      </ol>

      {step === 1 && (
        <Card title={t("searchPatient")}>
          {savedAssessmentId && savedQ.error && <Banner tone="warning">{savedQ.error}</Banner>}
          {suggestedPatient && (
            <button onClick={() => selectPatient(suggestedPatient)} className="mb-3 flex w-full items-center justify-between gap-3 rounded-lg border border-brand-300 bg-brand-50 p-3 text-left hover:bg-brand-100">
              <span className="text-sm font-bold text-brand-900">{suggestedPatient.name} <span className="font-mono text-[11px] text-brand-600">{suggestedPatient.rakId}</span></span>
              <ChevronRight className="h-4 w-4 shrink-0 text-brand-600" aria-hidden="true" />
            </button>
          )}
          <div className="relative">
            <Search className="absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <Input className="pl-10" aria-label={t("searchPatient")} placeholder="Type at least 2 letters — name, ID or phone…" value={q} onChange={e => setQ(e.target.value)} />
          </div>
          <div className="mt-3 space-y-2">
            {(patQ.data ?? []).filter(p => p.id !== suggestedPatient?.id).slice(0, 6).map(p => (
              <button key={p.id} onClick={() => selectPatient(p)} className="flex w-full items-center justify-between gap-3 rounded-lg border border-brand-900/10 p-3 text-left transition hover:border-brand-400 hover:bg-brand-50/60">
                <span className="flex items-center gap-3"><Avatar name={p.name} /><span><b className="text-sm text-brand-950">{p.name}</b><span className="block font-mono text-[11px] text-brand-500">{p.rakId} · {p.age}y · {p.village}</span></span></span>
                <ChevronRight className="h-4 w-4 text-slate-300" />
              </button>
            ))}
            {q.length >= 2 && (patQ.data ?? []).length === 0 && <EmptyState title="No match" hint="Check the spelling or register the patient first." action={<Link to="/app/register"><Btn size="sm" variant="secondary"><UserPlus className="h-4 w-4" /> {t("registerPatient")}</Btn></Link>} />}
          </div>
        </Card>
      )}

      {step === 2 && patient && (
        <div className="space-y-4">
          <section aria-label="Selected patient" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-brand-200 bg-brand-50 px-4 py-3">
            <div className="flex min-w-0 items-center gap-3">
              <Avatar name={patient.name} />
              <div className="min-w-0">
                <p className="font-display font-bold text-brand-950">{patient.name}</p>
                <p className="text-xs text-slate-600">{patient.rakId} · {patient.age} years</p>
              </div>
            </div>
            <Btn size="sm" variant="secondary" disabled={confirming} onClick={() => setStep(1)}><ArrowLeft className="h-4 w-4" /> Change patient</Btn>
          </section>
          <Card title={t("recordVisit")}>
            <div className="space-y-4">
              <Field label="Chief complaint"><Input maxLength={2000} value={visit.complaint} onChange={e => setVisit(v => ({ ...v, complaint: e.target.value }))} placeholder="In the patient's own words…" /></Field>
              <fieldset>
                <legend className="mb-2 text-sm font-semibold text-slate-700">Reported symptoms</legend>
                <div className="flex flex-wrap gap-2">
                  {SYMPTOM_OPTIONS.map(s => (
                    <button key={s} aria-pressed={visit.symptoms.includes(s)} onClick={() => setVisit(v => ({ ...v, symptoms: v.symptoms.includes(s) ? v.symptoms.filter(x => x !== s) : [...v.symptoms, s] }))}
                      className={cx("min-h-9 rounded-full border px-3 py-1.5 text-xs font-semibold transition-colors", visit.symptoms.includes(s) ? "border-brand-700 bg-brand-700 text-white" : "border-brand-900/15 bg-white text-slate-700 hover:bg-brand-50")}>{s}</button>
                  ))}
                </div>
              </fieldset>
            </div>
          </Card>

          <Card title={t("recordVitals")}>
            <div className="space-y-4">
              <p className="text-sm text-slate-600">Leave unmeasured values blank. Select Unknown when an observation has yet to be assessed.</p>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                <Field label="Age (years) — from patient record"><Input value={patient.age} readOnly className="bg-paper" /></Field>
                {([["spo2", "SpO₂ %"], ["temp", "Temperature °C"], ["hr", "Heart rate /min"], ["rr", "Respiratory rate /min"], ["sys", "BP systolic"], ["dia", "BP diastolic"]] as const).map(([k, label]) => (
                  <Field key={k} label={label}><Input inputMode="decimal" value={vitals[k]} onChange={e => setVitals(v => ({ ...v, [k]: e.target.value }))} placeholder="—" /></Field>
                ))}
                <Field label="Weight kg — optional record"><Input inputMode="decimal" value={vitals.weight} onChange={e => setVitals(v => ({ ...v, weight: e.target.value }))} placeholder="Optional" /></Field>
              </div>
              <div className="grid gap-3 border-t border-brand-900/10 pt-4 sm:grid-cols-2">
                <Field label="Pain present — clinical context">
                  <Select value={clinical.painPresent} onChange={e => setClinical(c => ({ ...c, painPresent: e.target.value as Presence, painScore: e.target.value === "NO" ? "" : c.painScore }))}>
                    <option value="UNKNOWN">Unknown / not assessed</option><option value="YES">Yes</option><option value="NO">No</option>
                  </Select>
                </Field>
                <Field label="Recorded pain rating (0–10)"><Input inputMode="decimal" value={clinical.painScore} onChange={e => setClinical(c => ({ ...c, painScore: e.target.value }))} placeholder="Leave blank if not rated" /></Field>
                <Field label="Mental status (AVPU)">
                  <Select value={clinical.mentalStatus} onChange={e => setClinical(c => ({ ...c, mentalStatus: e.target.value as MentalStatus }))}>
                    <option value="UNKNOWN">Unknown / not assessed</option><option value="ALERT">Alert</option><option value="VOICE">Responds to voice</option><option value="PAIN">Responds to pain</option><option value="UNRESPONSIVE">Unresponsive</option>
                  </Select>
                </Field>
                <Field label="Injury">
                  <Select value={clinical.injury} onChange={e => setClinical(c => ({ ...c, injury: e.target.value as Presence }))}>
                    <option value="UNKNOWN">Unknown / not assessed</option><option value="YES">Injury</option><option value="NO">No injury</option>
                  </Select>
                </Field>
              </div>
            </div>
          </Card>

          <LampangFields intake={esiIntake} onChange={setEsiIntake} />
          <details className="rounded-xl border border-brand-900/12 bg-white px-4 py-3.5 sm:px-5">
            <summary className="cursor-pointer font-display font-semibold text-brand-950">Additional notes</summary>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <Field label="Observations"><Textarea value={visit.observations} onChange={e => setVisit(v => ({ ...v, observations: e.target.value }))} /></Field>
              <Field label={t("notes")}><Textarea value={visit.notes} onChange={e => setVisit(v => ({ ...v, notes: e.target.value }))} /></Field>
            </div>
          </details>
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-brand-200 bg-brand-50 p-4">
            <p className="text-sm text-slate-700">{offline ? "This visit will be saved on this device and assessed after sync." : "The assessment is saved to the patient’s record for clinician review."}</p>
            <Btn size="lg" loading={confirming} onClick={() => void run()}><BrainCircuit className="h-5 w-5 shrink-0" /> Save & run AI-assisted assessment</Btn>
          </div>
        </div>
      )}

      {step === 3 && patient && assessment && (
        <div className="space-y-4">
          <Card pad={false} className="overflow-hidden">
            <div className={cx("border-t-4 px-4 py-5 sm:px-6", assessment.level === "CRITICAL" ? "border-rose-700 bg-rose-50 text-rose-950" : assessment.level === "HIGH" ? "border-orange-600 bg-orange-50 text-orange-950" : assessment.level === "MEDIUM" ? "border-amber-500 bg-amber-50 text-amber-950" : "border-emerald-600 bg-emerald-50 text-emerald-950")}>
              <p className="text-sm font-semibold">Raksha workflow risk · Rule-based</p>
              <div className="mt-1 flex flex-wrap items-center justify-between gap-3">
                <h2 className="font-display text-3xl font-bold tracking-tight sm:text-4xl">{assessment.level} RISK</h2>
                <p className="text-sm font-semibold">{patient.name} · {patient.rakId}</p>
              </div>
            </div>
            <div className="p-4 sm:p-5">
              {/* Engine transparency: which decision-support engine produced this */}
              <div className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-brand-900/10 bg-brand-50/60 px-3.5 py-2.5">
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Decision support:</span>
                {assessment.mode === "ML_MODEL" && (
                  <Pill tone="brand">{assessment.esi ? "ESI estimate + workflow rules" : "KTAS model + workflow rules"}</Pill>
                )}
                {assessment.mode === "RULE_BASED_FALLBACK" && (
                  <Pill tone="amber">Workflow rules</Pill>
                )}
                {assessment.mode === "OFFLINE_PROVISIONAL" && (
                  <Pill tone="amber">Saved offline — server will assess on sync</Pill>
                )}
                {!assessment.mode && <Pill tone="slate">{assessment.version}</Pill>}
              </div>
              <AssessmentModelResult assessment={assessment} />
              {assessment.pendingSync && (
                <div className="mb-4 rounded-lg border border-amber-300 bg-amber-50 px-3.5 py-2.5 text-xs font-semibold text-amber-900">
                  Captured offline — this provisional reading is queued and the authoritative
                  assessment will be computed by the server when connectivity returns.
                </div>
              )}
              <h3 className="font-display mb-2 text-base font-bold text-brand-950">What contributed to the risk level</h3>
              <ul className="space-y-2">
                {assessment.factors.map(f => (
                  <li key={f.label} className="flex items-start gap-2.5 text-sm">
                    <span className={cx("mt-1.5 h-2 w-2 shrink-0 rounded-full", f.severity === "critical" ? "bg-rose-500" : f.severity === "high" ? "bg-orange-500" : f.severity === "warn" ? "bg-amber-500" : "bg-emerald-500")} />
                    <span><b className="text-brand-950">{f.label}.</b> <span className="text-slate-500">{f.detail}</span></span>
                  </li>
                ))}
              </ul>
              <div className="mt-4 rounded-lg bg-brand-50 px-3.5 py-3 text-sm text-brand-900">
                <p className="font-semibold">Suggested next step</p>
                <p className="mt-1 first-letter:uppercase">{assessment.recommendation.replace(/_/g, " ").toLowerCase()}</p>
              </div>
              <p className="mt-3 text-xs italic text-slate-500">{t("aiDisclaimer")}</p>
              <p className="mt-1 font-mono text-[10px] text-slate-400">{assessment.version}</p>
              <div className="mt-4 grid gap-2 sm:grid-cols-3">
                {assessment.confirmed
                  ? <Pill tone="green"><ShieldCheck className="h-3 w-3" /> Confirmed by {assessment.confirmedBy ?? "clinician"}</Pill>
                  : <Btn variant="secondary" onClick={() => void refreshReview()} loading={checkingReview} disabled={offline || !assessmentId}><RefreshCw className="h-4 w-4" /> Check review status</Btn>}
                <Btn variant="warning" onClick={() => setShowReferral(s => !s)} disabled={!assessment.confirmed && assessment.level !== "HIGH" && assessment.level !== "CRITICAL"}><Signpost className="h-4 w-4" /> {t("createReferral")}</Btn>
                <Btn variant="secondary" onClick={reset}>New assessment</Btn>
              </div>
              {!assessment.confirmed && <p role="status" className="mt-2 text-xs text-slate-600">{assessment.pendingSync
                ? "The assessment will be available for clinician review after sync."
                : assessment.level === "HIGH" || assessment.level === "CRITICAL"
                  ? "Clinician review is pending. You can dispatch an urgent referral now; the receiving clinician still reviews the assessment."
                  : "Awaiting clinician confirmation. Ask the clinician to open this assessment in the patient record, then check review status to continue."}</p>}
            </div>
          </Card>
          {showReferral && (assessment.confirmed || assessment.level === "HIGH" || assessment.level === "CRITICAL") && (
            <Card title={`${t("createReferral")} — ${patient.name}`}>
              <ReferralPanel patient={patient} assessment={assessment} onDone={referral => { reset(); nav(`/app/referrals/${referral.id}`); }} />
            </Card>
          )}
        </div>
      )}
    </div>
  );
}



/* -------------------------------------------------------------- followups */

export function FollowUpsPage() {
  const { user } = useAuth();
  const { t } = useI18n();
  const { toast } = useToast();
  const fuQ = useApi(() => api.listFollowUps(user as never), [user?.id], true);
  const [busy, setBusy] = useState<string | null>(null);
  const isField = user!.role === "ASHA" || user!.role === "ANM";
  const complete = async (id: string) => {
    setBusy(id);
    try { await api.completeFollowUp(user as never, id); toast("Follow-up marked completed.", "success"); } catch (e) { toast(e instanceof Error ? e.message : "Failed", "error"); }
    setBusy(null);
  };
  if (fuQ.loading) return <Spinner label={t("loading")} />;
  const list = fuQ.data ?? [];
  const tone = { OVERDUE: "red", DUE_TODAY: "amber", UPCOMING: "sky", COMPLETED: "green" } as const;
  const order = { OVERDUE: 0, DUE_TODAY: 1, UPCOMING: 2, COMPLETED: 3 } as const;
  const sorted = [...list].sort((a, b) => order[followUpState(a)] - order[followUpState(b)]);
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <SectionHead kicker="Follow-up engine" title={t("followups")} />
      {sorted.length === 0 && <EmptyState icon={<ClipboardList className="h-8 w-8" />} title="No follow-ups" hint="Follow-ups appear here when referrals or consultations schedule one." />}
      {sorted.map(f => {
        const p = getDB().patients.find(x => x.id === f.patientId);
        const ref = f.referralId ? getDB().referrals.find(r => r.id === f.referralId) : undefined;
        const st = followUpState(f);
        return (
          <Card key={f.id} className={st === "OVERDUE" ? "border-rose-300" : undefined}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <Avatar name={p?.name ?? "?"} />
                <div>
                  <p className="text-sm font-bold text-brand-950">{p?.name} <span className="font-mono text-[11px] font-semibold text-brand-500">{p?.rakId}</span></p>
                  <p className="text-xs text-slate-500">{f.notes}</p>
                  {ref && <p className="mt-0.5 text-[11px] text-slate-400">Referral: {facilityName(ref.fromFacilityId)} → {facilityName(ref.toFacilityId)} ({ref.code})</p>}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-right">
                  <Pill tone={tone[st]}>{st === "OVERDUE" ? `${t("overdue")} · ${Math.abs(daysUntil(f.date))}d` : st === "DUE_TODAY" ? "Due today" : fmtD(f.date)}</Pill>
                  {st === "COMPLETED" && f.completedBy && <span className="mt-1 block text-[10px] text-slate-400">by {f.completedBy}</span>}
                </span>
                {isField && st !== "COMPLETED" && <Btn size="sm" variant={st === "OVERDUE" ? "danger" : "primary"} loading={busy === f.id} onClick={() => void complete(f.id)}><CheckCircle2 className="h-4 w-4" /> Done</Btn>}
              </div>
            </div>
          </Card>
        );
      })}
    </div>
  );
}

/* -------------------------------------------------------------- sync center */

export function SyncCenterPage() {
  const { user } = useAuth();
  const { t } = useI18n();
  const { offline, syncing, counts, idbCount, syncNow, retryFailed, netOnline, simOffline, setSimOffline } = useConn();
  const ops = counts.ops;
  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <SectionHead kicker="Offline-first" title={t("syncCenter")} right={
        <button onClick={() => setSimOffline(!simOffline)} className="text-xs font-bold text-brand-700 underline-offset-2 hover:underline">
          {simOffline ? "Reconnect (demo)" : "Simulate offline (demo)"}
        </button>
      } />

      <div className="grid grid-cols-3 gap-3">
        <StatCard label={t("pending")} value={counts.pending} icon={<Clock3 className="h-4 w-4" />} tone={counts.pending > 0 ? "amber" : "brand"} />
        <StatCard label={t("synced")} value={counts.synced} icon={<CheckCircle2 className="h-4 w-4" />} />
        <StatCard label={t("failed")} value={counts.failed} icon={<AlertTriangle className="h-4 w-4" />} tone={counts.failed > 0 ? "red" : "slate"} />
      </div>

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="flex items-center gap-2 text-sm font-bold text-brand-950">
              {offline ? <CloudOff className="h-4 w-4 text-rose-600" /> : <Wifi className="h-4 w-4 text-emerald-600" />}
              {offline ? t("offline") : t("online")} <span className="font-normal text-slate-400">· network {netOnline ? "up" : "down"}{simOffline ? " · simulated offline" : ""}</span>
            </p>
            <p className="mt-1 text-xs text-slate-500">{t("lastSync")}: {counts.lastSyncAt ? fmtDT(counts.lastSyncAt) : "never"} · IndexedDB queue: <Database className="inline h-3.5 w-3.5" /> {idbCount} durable op(s)</p>
          </div>
          <div className="flex gap-2">
            <Btn onClick={() => void syncNow()} loading={syncing} disabled={offline}><RefreshCw className="h-4 w-4" /> {t("syncNow")}</Btn>
            <Btn variant="secondary" onClick={() => void retryFailed()} disabled={counts.failed === 0 || offline}>{t("retryFailed")}</Btn>
          </div>
        </div>
        {offline && <div className="mt-3"><Banner tone="warning">{t("changesWillSync")}</Banner></div>}
        {counts.unassigned > 0 && <div className="mt-3"><Banner tone="warning">This browser has older offline entries with no recorded owner. They are held for manual recovery.</Banner></div>}
      </Card>

      <Card title="Operation log" pad={false}>
        {ops.length === 0 ? <div className="p-5"><EmptyState title={t("noData")} hint="Operations appear here as field data is recorded." /></div> : (
          <div className="divide-y divide-brand-900/8">
            {ops.slice(0, 14).map(op => (
              <div key={op.id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-brand-950">{op.label}</p>
                  <p className="font-mono text-[10px] text-slate-400">{op.id} · {op.entity} · {fmtDT(op.ts)} · attempts {op.attempts}</p>
                </div>
                <Pill tone={op.status === "SYNCED" ? "green" : op.status === "PENDING" ? "amber" : "red"} pulse={op.status === "PENDING"}>{op.status}</Pill>
              </div>
            ))}
          </div>
        )}
      </Card>
      <p className="text-center text-[11px] text-slate-400">Medical observations are append-only and time-based — sync never overwrites history, so conflicts cannot destroy data. {user?.name ? "" : ""}</p>
    </div>
  );
}
