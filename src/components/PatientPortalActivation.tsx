/** Issue a login once, never cache or print the secret. */
import React, { useRef, useState } from "react";
import { api } from "../store/backend";
import { useAuth, useConn, useToast } from "../store/providers";
import { Banner, Btn, Card } from "./ui";
import type { Patient } from "../lib/types";
export function PatientPortalActivation({ patient }: { patient: Patient }) {
  const { user } = useAuth(); const { offline } = useConn(); const { toast } = useToast();
  const [issued, setIssued] = useState<{email:string; temporary_password:string}|null>(null);
  const [linked, setLinked] = useState(!!patient.portalActive); const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const permitted = user?.role === "DISTRICT_ADMIN" || ((user?.role === "ASHA" || user?.role === "ANM") && patient.ashaId === user.id) || (user?.role === "PHC_STAFF" && !!user.facilityId && patient.phcId === user.facilityId);
  if (!permitted || patient.consent !== "ACTIVE" || patient.archived) return null;
  const issue = async () => { if(lock.current) return; lock.current=true; setBusy(true); try { setIssued(await api.provisionPortal(user as never, patient.id)); setLinked(true); } catch(e) { toast(e instanceof Error ? e.message : "Could not issue login", "error"); } finally { lock.current=false; setBusy(false); } };
  return <Card title="Patient portal access" className="no-print"><div className="space-y-3 text-sm">
    {issued ? <><Banner tone="info">Share these credentials privately. No message is sent. The patient changes the password on first login.</Banner><p>Email: <b className="break-all select-all">{issued.email}</b></p><p>Temporary password: <b className="break-all select-all">{issued.temporary_password}</b></p><Btn variant="secondary" onClick={() => void navigator.clipboard.writeText(`Email: ${issued.email}\nTemporary password: ${issued.temporary_password}`).then(() => toast("Copied privately")).catch(() => toast("Copy manually", "warning"))}>Copy credentials</Btn> <Btn variant="ghost" onClick={() => setIssued(null)}>Hide</Btn></> : linked ? <Banner tone="success">Portal account linked. Sign in with email and password. For account recovery contact District Admin.</Banner> : offline || patient.rakId.includes("··") ? <Banner tone="info">Account pending synchronization. After syncing, reopen this record to issue credentials.</Banner> : <><p>For existing or offline-synced patients: verify identity and consent in person, then issue a portal login.</p><Btn loading={busy} onClick={() => { if (window.confirm("Patient requests portal access and identity was verified in person?")) void issue(); }}>Create patient login</Btn></>}
  </div></Card>;
}
