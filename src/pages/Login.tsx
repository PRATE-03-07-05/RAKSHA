/** RAKSHA sign-in with one-tap demo logins. */
import React, { useState } from "react";
import { Link } from "react-router-dom";
import {
  UserRound, HeartHandshake, HeartPulse, ClipboardList, Stethoscope, Building2,
  Microscope, BarChart3, ArrowLeft, KeyRound, RotateCcw, BadgeCheck,
} from "lucide-react";
import { useAuth, useI18n, useToast } from "../store/providers";
import { resetDB } from "../store/backend";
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
  { email: "admin@raksha.demo", label: "District Admin", role: "DISTRICT_ADMIN", icon: <BarChart3 className="h-4 w-4" />, desc: "Dr. N. Kulkarni · DHO" },
];

export default function Login() {
  const { login } = useAuth();
  const { t } = useI18n();
  const { toast } = useToast();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const doLogin = async (em: string, pw: string) => {
    const key = em === email && pw === password ? "form" : em;
    setBusy(key); setError(null);
    try {
      await login(em, pw);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Login failed");
    } finally { setBusy(null); }
  };

  return (
    <main className="mx-auto grid min-h-screen max-w-[1600px] lg:grid-cols-[0.9fr_1.1fr] lg:gap-6 lg:p-5">
      <figure className="relative hidden min-h-full overflow-hidden rounded-[2rem] bg-brand-950 lg:block">
        <img src="/images/raksha-home-visit.webp" alt="A home visit by a community health worker." className="absolute inset-0 h-full w-full object-cover object-center" />
        <figcaption className="absolute inset-x-0 bottom-0 bg-linear-to-t from-brand-950 via-brand-950/85 to-transparent px-8 pb-9 pt-28 text-white xl:px-11">
          <p className="font-editorial max-w-[12ch] text-6xl leading-[0.95] xl:text-7xl">Care that follows the patient.</p>
          <p className="mt-4 text-xs text-brand-200">Home visit · Illustrative image</p>
        </figcaption>
      </figure>

      <div className="flex items-center justify-center px-5 py-7 sm:px-8 sm:py-10">
        <div className="w-full max-w-xl">
          <div className="mb-8 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <LogoMark size={32} />
              <span className="font-display text-xl font-bold tracking-tight text-brand-950">Raksha</span>
            </div>
            <Link to="/" className="inline-flex min-h-10 items-center gap-1.5 text-sm font-semibold text-brand-700 hover:underline"><ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to home</Link>
          </div>

          <h1 className="font-display text-4xl font-bold tracking-tight text-brand-950">{t("welcome")}</h1>
          <p className="mt-2 text-sm text-slate-600">Sign in to your Raksha workspace.</p>

          {error && <div className="mt-4"><Banner tone="danger">{error}</Banner></div>}

          <form className="mt-5 space-y-4 rounded-2xl border border-brand-900/12 bg-white p-4 sm:p-6" onSubmit={e => { e.preventDefault(); void doLogin(email, password); }}>
            <Field label={t("email")} required>
              <Input type="email" required value={email} onChange={e => setEmail(e.target.value)} placeholder="asha@raksha.demo" autoComplete="username" />
            </Field>
            <Field label={t("password")} required hint="Demo password for all accounts: raksha123">
              <Input type="password" required value={password} onChange={e => setPassword(e.target.value)} placeholder="••••••••" autoComplete="current-password" />
            </Field>
            <Btn type="submit" className="w-full" size="lg" loading={busy === "form"} onClick={undefined}>
              <KeyRound className="h-4 w-4" /> {t("login")}
            </Btn>
          </form>

          <div className="mt-6">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-1">
              <h2 className="font-display text-lg font-bold text-brand-950">{t("demoAccounts")}</h2>
              <p className="text-xs text-slate-600">{t("demoNote")}</p>
            </div>
            <div className="grid grid-cols-1 gap-2 min-[400px]:grid-cols-2">
              {DEMO.map(d => (
                <button
                  key={d.email}
                  onClick={() => void doLogin(d.email, "raksha123")}
                  disabled={busy !== null}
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
          </div>

          <button
            onClick={() => { resetDB(); toast("Local view cleared (server data untouched — reloads on next fetch).", "info"); }}
            className="mt-4 inline-flex min-h-10 items-center gap-2 text-xs font-semibold text-slate-600 transition hover:text-brand-700"
          >
            <RotateCcw className="h-3.5 w-3.5" /> Reset local view
          </button>
        </div>
      </div>
    </main>
  );
}
