import React,{useRef,useState} from "react";
import type {Patient} from "../lib/types";
import {useAuth,useToast} from "../store/providers";
import {api} from "../store/backend";
import {Btn,Card,Field,Input} from "./ui";
export function AdminPatientDetails({patient,onSaved}:{patient:Patient;onSaved:()=>void}){
 const {user}=useAuth();const {toast}=useToast();const [editing,setEditing]=useState(false);const [busy,setBusy]=useState(false);const lock=useRef(false);
 const [form,setForm]=useState({name:patient.name,phone:patient.phone,address:patient.address,village:patient.village,emergency_contact:patient.emergencyContact,emergency_phone:patient.emergencyPhone});
 return <Card title="Registry administration" action={<Btn size="sm" variant="secondary" onClick={()=>setEditing(x=>!x)}>{editing?"Cancel":"Edit patient details"}</Btn>}><p className="text-sm text-slate-600">Correct demographic and contact details without changing the permanent patient identifier or clinical history.</p>{editing&&<form className="mt-4 grid gap-3 sm:grid-cols-2" onSubmit={async e=>{e.preventDefault();if(lock.current)return;lock.current=true;setBusy(true);try{await api.updatePatientDetails(user as never,patient.id,{...form,version:patient.version});toast("Patient record updated");setEditing(false);onSaved();}catch(err){toast(err instanceof Error?err.message:"Update failed","error");}finally{lock.current=false;setBusy(false);}}}>{(Object.keys(form) as (keyof typeof form)[]).map(k=><Field key={k} label={k.replace(/_/g," ")}><Input required={k==="name"} value={form[k]} onChange={e=>setForm(x=>({...x,[k]:e.target.value}))}/></Field>)}<div className="sm:col-span-2"><Btn loading={busy} type="submit">Save patient details</Btn></div></form>}</Card>;
}
