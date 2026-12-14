/** RAKSHA sign-in with one-tap demo logins. */
import React, { useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  UserRound, HeartHandshake, HeartPulse, ClipboardList, Stethoscope, Building2,
  Microscope, BarChart3, ArrowLeft, Eye, EyeOff, ChevronRight, BadgeCheck,
} from "lucide-react";
import { useAuth, useI18n, useToast } from "../store/providers";
import { api } from "../store/backend";
import { Btn, Field, Input, Banner } from "../components/ui";
import { LogoMark } from "../components/shell";
import type { Role } from "../lib/types";

export const ROLE_HOME: Record<Role, string> = {
  PATIENT: "/app/home", ASHA: "/app/dashboard", ANM: "/app/dashboard", PHC_STAFF: "/app/dashboard",
  PHC_DOCTOR: "/app/dashboard", CHC_DOCTOR: "/app/dashboard", SPECIALIST: "/app/dashboard", DISTRICT_ADMIN: "/app/dashboard",
};

const DEMO: { email: string; label: string; role: Role; icon: React.ReactNode; desc: string }[] = [
  { email: "patient@raksha.demo", label: "Patient", role: "PATIENT", icon: <UserRound className="h-4 w-4" />, desc: "Sita Devi · RAK-PAT-2026-00124" },
  { email: "asha@raksha.demo", label: "ASHA", role: "ASHA", icon: <HeartHandshake className="h-4 w-4" />, desc: "Sunita Bai · field worker" },
  { email: "anm@raksha.demo", label: "ANM", role: "ANM", icon: <HeartPulse className="h-4 w-4" />, desc: "Kavita Pawar · sub-centre" },
  { email: "phc.staff@raksha.demo", label: "PHC Staff", role: "PHC_STAFF", icon: <ClipboardList className="h-4 w-4" />, desc: "Mahesh Raut · OPD desk" },
  { email: "phc.doctor@raksha.demo", label: "PHC Doctor", role: "PHC_DOCTOR", icon: <Stethoscope className="h-4 w-4" />, desc: "Dr. Anil Sharma" },
  { email: "chc.doctor@raksha.demo", label: "CHC Doctor", role: "CHC_DOCTOR", icon: <Building2 className="h-4 w-4" />, desc: "Dr. Meera Joshi" },
  { email: "specialist@raksha.demo", label: "Specialist", role: "SPECIALIST", icon: <Microscope className="h-4 w-4" />, desc: "Dr. Vikram Rao · DH" },
  { email: "ranjani.cover@raksha.demo", label: "Ranjani PHC Doctor", role: "PHC_DOCTOR", icon: <Stethoscope className="h-4 w-4" />, desc: "Dr. Kavya Deshmukh · demo cover" },
  { email: "admin@raksha.demo", label: "District Admin", role: "DISTRICT_ADMIN", icon: <BarChart3 className="h-4 w-4" />, desc: "Dr. N. Kulkarni · DHO" },
];

export default function Login() {
  const { login } = useAuth();
  const { t } = useI18n();
  const { toast } = useToast();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activating, setActivating] = useState(() => new URLSearchParams(window.location.search).get("legacy") === "1");
  const [activation, setActivation] = useState({ id: "", code: "", password: "", confirm: "" });
  const [activationBusy, setActivationBusy] = useState(false);
  const activationLock = useRef(false);
  const loginLock = useRef(false);
  const activate = async () => {
    if (activationLock.current) return;
    setError(null);
    if (activation.password !== activation.confirm || activation.password.length < 8) { setError("Enter matching passwords of at least 8 characters."); return; }
    activationLock.current = true; setActivationBusy(true);
    try {
      await api.activatePatient(activation.id, activation.code, activation.password);
      setEmail(activation.id); setPassword(""); setActivation({ id: "", code: "", password: "", confirm: "" });
      setActivating(false); toast("Patient portal activated. Sign in with your RAKSHA ID and password.");
    } catch (e) { setError(e instanceof Error ? e.message : "Activation failed"); }
    finally { activationLock.current = false; setActivationBusy(false); }
  };

  const doLogin = async (em: string, pw: string) => {
    if (loginLock.current) return;
    loginLock.current = true;
    const key = em === email && pw === password ? "form" : em;
    setBusy(key); setError(null);
    try {
      await login(em, pw);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Login failed");
    } finally { loginLock.current = false; setBusy(null); }
  };

  return (
    <main className="rk-auth">
      <header className="rk-auth-header"><Link className="public-brand" to="/"><LogoMark size={38}/><span><strong>RAKSHA</strong><small>Rural healthcare &amp; referral management</small></span></Link><Link className="rk-back" to="/"><ArrowLeft size={17}/> Back to home</Link></header>
      <div className="rk-auth-grid">
        <aside className="rk-auth-photo"><img src="/images/raksha-clinic-illustration.webp" alt="Illustrative rural primary health centre"/><div><h2>Connected care, from village to hospital.</h2><p>One patient record across the healthcare network.</p><small>Student project · Illustrative clinic</small></div></aside>
        <section className="rk-auth-body">
          <h1>{activating ? "Recover older account" : "Sign in to RAKSHA"}</h1>
          {!activating && <p className="rk-auth-intro">Enter your account details to continue.</p>}
          {error && <div className="mt-4"><Banner tone="danger">{error}</Banner></div>}

          {!activating && <form className="mt-6 space-y-4" onSubmit={e => { e.preventDefault(); void doLogin(email, password); }}>
            <Field label="Email address" required>
              <Input type="text" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" autoComplete="username" />
            </Field>
            <Field label={t("password")} required>
              <Input type={showPassword ? "text" : "password"} required value={password} onChange={e => setPassword(e.target.value)} placeholder="Enter password" autoComplete="current-password" />
            </Field>
            <button type="button" className="rk-password-toggle" onClick={() => setShowPassword(x => !x)} aria-pressed={showPassword}>{showPassword ? <EyeOff size={16}/> : <Eye size={16}/>} {showPassword ? "Hide password" : "Show password"}</button>
            <Btn type="submit" className="w-full" size="lg" loading={busy === "form"} disabled={busy !== null} onClick={undefined}>
              {t("login")} <ChevronRight size={17}/>
            </Btn>
          </form>}
          {activating && <form className="mt-6 space-y-4" onSubmit={e => { e.preventDefault(); void activate(); }}>
            <h2 className="font-bold text-brand-950">Activate patient account</h2>
            <p className="text-sm">Enter the ID and one-time code provided privately by your assigned health worker. Choose your own password.</p>
            <Field label="RAKSHA Patient ID" required><Input required value={activation.id} onChange={e => setActivation(x => ({ ...x, id: e.target.value }))} /></Field>
            <Field label="One-time activation code" required><Input required autoComplete="off" value={activation.code} onChange={e => setActivation(x => ({ ...x, code: e.target.value }))} /></Field>
            <Field label="New password" required><Input required minLength={8} maxLength={72} type="password" autoComplete="new-password" value={activation.password} onChange={e => setActivation(x => ({ ...x, password: e.target.value }))} /></Field>
            <Field label="Confirm password" required><Input required type="password" autoComplete="new-password" value={activation.confirm} onChange={e => setActivation(x => ({ ...x, confirm: e.target.value }))} /></Field>
            <Btn type="submit" className="w-full" loading={activationBusy}>Activate account</Btn>
          </form>}
          {activating && <Link to="/login" onClick={() => { setActivating(false); setError(null); }} className="mt-3 inline-block text-sm text-brand-700 underline">Back to sign in</Link>}

          {!activating && <details className="rk-demo-access"><summary className="cursor-pointer text-sm font-semibold text-brand-700">Demo workspace access</summary><div className="mt-4">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-1">
              <h2 className="font-display text-lg font-bold text-brand-950">{t("demoAccounts")}</h2>
              <p className="text-xs text-slate-600">{t("demoNote")}</p>
            </div>
            <div className="grid grid-cols-1 gap-2 min-[400px]:grid-cols-2">
              {DEMO.map(d => (
                <button
                  key={d.email}
                  onClick={() => void doLogin(d.email, "raksha123")}
                  disabled={busy !== null || activationBusy || activating}
                  className="group flex min-h-14 items-center gap-2.5 rounded-xl border border-brand-900/12 bg-white px-3 py-2 text-left transition-colors hover:border-brand-400 hover:bg-brand-50 disabled:opacity-60"
                >
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-100 text-brand-700 transition group-hover:bg-brand-700 group-hover:text-white">{d.icon}</span>
                  <span className="min-w-0">
                    <span className="flex items-center gap-1.5 text-sm font-bold text-brand-950">{busy === d.email ? <BadgeCheck className="h-4 w-4 animate-pulse text-brand-600" /> : null}{d.label}</span>
                    <span className="block text-xs leading-snug text-slate-600">{d.desc}</span>
                  </span>
                </button>
              ))}
            </div>
          </div></details>}
          <p className="rk-release">RAKSHA · Workspace release 8</p>
        </section>
      </div>
    </main>
  );
}
