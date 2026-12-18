import { useEffect, useState } from "react";
import { LuCalendarClock, LuKeyRound, LuMail, LuTicket } from "react-icons/lu";
import { useI18n } from "../i18n.jsx";
import { Button } from "../components/kit.jsx";
import { ask } from "../lib/confirm.jsx";

export async function auth(path, data) {
  const options = data ? {method:"POST", headers:{"Content-Type":"application/json","X-Tufu-Session":"1"}, body:JSON.stringify(data)} : {};
  const response = await fetch("/api/" + (path.startsWith("admin/") ? path : "auth/"+path), { ...options, cache:"no-store" });
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail === "proof" ? "badCode" : result.detail);
  return result;
}

export function errorText(t, error) {
  for (const prefix of ["sub_", "auth_"]) {
    const key = prefix + error.message;
    if (t(key) !== key) return t(key);
  }
  return t("auth_offline");
}

const plans = ["DAILY","WEEKLY","MONTHLY","YEARLY"];
const stats = ["total","UNUSED","ACTIVE","PENDING","EXPIRED","REVOKED","TRIAL_ACTIVE","TRIAL_EXPIRED"];
const date = value => value == null ? "—" : new Date(value*1000).toLocaleString();
const label = (t,k) => k ? t(`sub_${k}`) : "—";
const role = (t,k) => t(`auth_${k}`);
const refresh = () => window.dispatchEvent(new Event("tufu:subscription"));

function useClock(stamp) {
  const [elapsed,setElapsed] = useState(0);
  useEffect(()=>{
    const start = performance.now();
    setElapsed(0);
    const timer = setInterval(()=>setElapsed((performance.now()-start)/1000),15000);
    return ()=>clearInterval(timer);
  },[stamp]);
  return stamp+elapsed;
}

function left(t, seconds) {
  const minutes = Math.max(0,Math.ceil(seconds/60));
  return [Math.floor(minutes/1440)+" "+t("sub_days"), Math.floor(minutes/60)%24+" "+t("sub_hours"), minutes%60+" "+t("sub_minutes")].join(" · ");
}

export function SubscriptionBadge({state,open}) {
  const {t}=useI18n();
  const now=useClock(state.server_time);
  if(state.status==="UNLIMITED_OWNER") return null;
  const title = state.status==="TRIAL_ACTIVE"?t("sub_trial"):t("sub_premium");
  const days = Math.max(0,Math.ceil((state.expires-now)/86400));
  const text = !state.active ? t("sub_badgeExpired") : state.legacy ? t("sub_legacy") :
    title+" · "+days+" "+t("sub_days");
  const warning=state.notices[0];
  return <button className="sub-badge" title={text} onClick={open} type="button">
    <LuTicket/> <span>{warning ? label(t,warning.event) : text}</span>
    {warning && <b>{state.notices.length}</b>}
  </button>;
}

function Facts({items}) {
  return <dl className="sub-facts">{items.map(([name,value])=>
    <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
}

function KeyHistory({item:k, now, onRevoke}) {
  const {t}=useI18n();
  return <article className="sub-record stack gap">
    <div className="row wrap between gap">
      <strong>•••• {k.suffix} · {label(t,k.duration)} · {role(t,k.role)}</strong>
      <span>{label(t,k.status)}</span>
    </div>
    {(k.username || k.note) && <span>{[k.username,k.note].filter(Boolean).join(" · ")}</span>}
    <Facts items={[
      [t("sub_issued"),date(k.issued)], [t("sub_activated"),date(k.redeemed)],
      [t("sub_effective"),date(k.effective)], [t("sub_expires"),k.duration==="LIFETIME"?t("sub_unlimited"):date(k.expires)],
      ...(k.revoked ? [[t("sub_REVOKED"),date(k.revoked)]] : k.expires ? [[t("sub_remaining"),left(t,k.expires-now)]]:[])
    ]}/>
    {onRevoke && !k.revoked && k.status!=="EXPIRED" &&
      <Button small variant="danger" onClick={()=>onRevoke(k)}>{t("auth_revokeKey")}</Button>}
  </article>;
}

function Contact({requested}) {
  const {t}=useI18n();
  const [sent,setSent]=useState(requested);
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  async function send(){
    setBusy(true);
    try { await auth("subscription/contact",{}); setSent(true); refresh(); }
    catch(e){ setError(errorText(t,e)); }
    finally{ setBusy(false); }
  }
  return <div>
    {sent ? <p role="status">{t("sub_sent")}</p> :
      <Button variant="secondary" icon={LuMail} busy={busy} onClick={send}>{t("sub_contact")}</Button>}
    {error && <p role="alert">{error}</p>}
  </div>;
}

function Activate({state}) {
  const {t}=useI18n();
  const [key,setKey]=useState("");
  const [preview,setPreview]=useState(null);
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  if(!state.activation_enabled) return <p>{t("sub_ACTIVATION_DISABLED")}</p>;
  async function submit(e) {
    e.preventDefault();
    if(busy) return;
    setBusy(true);
    setMessage("");
    try {
      if(!preview) {
        setPreview(await auth("license/preview",{key}));
      } else {
        const expected=preview.effective>preview.server_time?preview.effective:null;
        const result=await auth("license/activate",{key,expected});
        setKey(""); setPreview(null);
        setMessage(label(t,result.event));
        refresh();
      }
    } catch(err){ setMessage(errorText(t,err)); setPreview(null); }
    finally{setBusy(false);}
  }
  return <form className="sub-activate stack gap" onSubmit={submit} method="post">
    <strong>{state.activated ? t("sub_renew") : t("sub_activate")}</strong>
    <small>{state.active?t("sub_renewHint"):t("sub_activationHint")}</small>
    <input type="password" aria-label={t("auth_license")} placeholder={t("auth_license")} maxLength={256}
      required autoComplete="off" disabled={busy} value={key} onChange={e=>{setKey(e.target.value);setPreview(null);setMessage("");}}/>
    {preview && <div className="sub-record">
      <strong>{label(t,preview.duration)} · {role(t,preview.role)}</strong>
      <Facts items={[[t("sub_effective"),date(preview.effective)],[t("sub_expires"),preview.expires?date(preview.expires):t("sub_unlimited")]]}/>
      {preview.role==="viewer" && <p>{t("sub_roleCap")}</p>}
      <small>{t("sub_confirmDate")}</small>
    </div>}
    {message && <p role="status">{message}</p>}
    <div className="row gap wrap">
      <Button type="submit" busy={busy} icon={LuKeyRound}>{t(preview?"sub_confirm":"sub_activate")}</Button>
      {preview && <Button variant="secondary" onClick={()=>setPreview(null)}>{t("cancel")}</Button>}
    </div>
  </form>;
}

export function Expired({state,account,logout}) {
  const {t}=useI18n();
  return <main className="auth-page sub-expired">
    <section className="auth-card">
      <LuCalendarClock size={40}/>
      <h2>{t("sub_expired")}</h2>
      <p>{t("sub_intro")}</p>
      <p>{label(t,state.status)} · {date(state.expires)}</p>
      <Activate state={state}/>
      <div className="stack gap">
        <Contact requested={state.requested}/>
        <a href="#/projects">{t("sub_view")}</a>
        <button type="button" onClick={account}>{t("auth_manage")}</button>
        <button type="button" onClick={logout}>{t("logout_action")}</button>
      </div>
    </section>
  </main>;
}

export function Subscription({state:s}) {
  const {t}=useI18n();
  const now=useClock(s.server_time);
  const [history,setHistory]=useState([]);
  const [error,setError]=useState("");
  const owner=s.status==="UNLIMITED_OWNER";
  useEffect(()=>{
    auth("license/history").then(setHistory).catch(e=>setError(errorText(t,e)));
  },[s.activated,s.status,s.through,t]);
  const plan=s.plan==="TRIAL" ? t("sub_trial") : label(t,s.plan);
  const progress=s.expires && s.effective ? Math.max(0,Math.min(1,(s.expires-now)/(s.expires-s.effective))) : 0;
  return <div className="sub-stack stack gap">
    <div className="sub-plan">
      <strong>{label(t,s.status)} · {plan}</strong>
      <p>{t("auth_role")} · {role(t,s.role)} · {t("sub_access")} · {role(t,s.access_role)}</p>
      {s.expires && s.active && <>
        <progress max={1} value={progress} aria-label={t("sub_remaining")}/>
        <p>{left(t,s.expires-now)}</p>
      </>}
      {s.through && s.through!==s.expires && <p>{t("sub_remaining")} · {left(t,s.through-now)}</p>}
    </div>
    <Facts items={[[t("sub_started"),date(s.trial_started)],[t("sub_trialEnd"),date(s.trial_expires)],
      [t("sub_activated"),date(s.activated)],[t("sub_expires"),s.legacy||owner?t("sub_unlimited"):date(s.license_expires)]]}/>
    {s.notices.length>0 && <section className="sub-record">
      <strong>{t("sub_warnings")}</strong>
      {s.notices.map(e=><p key={e.id}>{label(t,e.event)} · {date(e.happened)}</p>)}
      <Button small onClick={()=>auth("subscription/read",{through:s.notices[0].id}).then(refresh).catch(e=>setError(errorText(t,e)))}>{t("sub_mark")}</Button>
    </section>}
    {!owner && !s.legacy && <Activate state={s}/>}
    {!owner && <Contact requested={s.requested}/>}
    {error && <p role="alert">{error}</p>}
    <strong>{t("sub_licenseHistory")}</strong>
    {history.length===0 && <p>{t("sub_noHistory")}</p>}
    {history.map(k=><KeyHistory key={k.id} item={k} now={now}/>)}
  </div>;
}

export function Licenses() {
  const {t}=useI18n();
  const [data,setData]=useState(null), [members,setMembers]=useState([]);
  const [issued,setIssued]=useState([]), [copied,setCopied]=useState(-1);
  const [busy,setBusy]=useState(false), [error,setError]=useState("");
  const [query,setQuery]=useState(""), [filter,setFilter]=useState("all"), [people,setPeople]=useState(false);
  const [limit,setLimit]=useState(20);
  const now=useClock(data?.server_time || 0);
  async function load() {
    const [records,accounts]=await Promise.all([auth("admin/licenses"),auth("admin/subscriptions")]);
    setData(records);setMembers(accounts);
  }
  useEffect(()=>{load().catch(e=>setError(errorText(t,e)));},[]);
  async function action(path,body) {
    if(busy) return;
    setBusy(true);
    setError("");
    try {
      if(path==="licenses/revoke" && !(await ask(t("sub_revoke"),{danger:true}))) return;
      const result=await auth("admin/"+path,body);
      if(result.keys){setIssued(result.keys);setCopied(-1);setPeople(false);setFilter("all");setQuery("");}
      if(path==="licenses/revoke") setIssued([]);
      await load();
    } catch(e){setError(errorText(t,e));}
    finally{setBusy(false);}
  }
  const matches=(people?members:data?.items || []).filter(row=>
    (filter==="all" || filter===row.status) &&
    [row.username,row.note,row.suffix,row.duration,row.role].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  return <div className="sub-stack stack gap">
    <div className="sub-stats">{stats.map(k=><div key={k}><strong>{data?.counts[k]??"—"}</strong>{label(t,k)}</div>)}</div>
    <form className="stack gap sub-record" onSubmit={e=>{
      e.preventDefault();
      const values=Object.fromEntries(new FormData(e.currentTarget));
      action("licenses/generate",{...values,count:Number(values.count)});
    }}>
      <p>{t("sub_ownerHint")}</p>
      <div className="sub-controls">
        <label>{t("sub_duration")}<select name="duration" defaultValue="MONTHLY">{plans.map(p=><option key={p} value={p}>{label(t,p)}</option>)}</select></label>
        <label>{t("sub_access")}<select name="role"><option value="creator">{t("auth_creator")}</option><option value="viewer">{t("auth_viewer")}</option></select></label>
        <label>{t("sub_count")}<input name="count" type="number" defaultValue={1} min={1} max={50} required/></label>
      </div>
      <input name="note" maxLength={160} placeholder={t("sub_note")} aria-label={t("sub_note")}/>
      <Button type="submit" icon={LuKeyRound} busy={busy} disabled={issued.length>0}>{t("auth_generateKey")}</Button>
    </form>
    {!!issued.length && <section className="sub-record stack gap">
      <strong>{t("auth_copyKey")}</strong>
      {issued.map((key,i)=><div className="row gap" key={i}>
        <input readOnly value={key} aria-label={t("auth_license")} onFocus={e=>e.target.select()}/>
        <Button small onClick={async e=>{
          const input=e.currentTarget.previousElementSibling;
          try{ await navigator.clipboard.writeText(key);setCopied(i); } catch {input.select();}
        }}>{t(copied===i?"auth_copied":"lq_copy")}</Button>
      </div>)}
      <Button variant="secondary" onClick={()=>setIssued([])}>{t("close")}</Button>
    </section>}
    {error && <p role="alert">{error}</p>}
    <div className="row gap wrap">
      {[false,true].map(v=><Button key={String(v)} small variant={v===people?"primary":"secondary"} onClick={()=>{
        setPeople(v);setFilter("all");setQuery("");setLimit(20);
      }}>{t(v?"sub_subscribers":"sub_licenseHistory")}</Button>)}
      <Button variant="ghost" small onClick={()=>load().catch(e=>setError(errorText(t,e)))}>{t("tr_refresh")}</Button>
    </div>
    <div className="row gap wrap">
      <input className="grow" type="search" aria-label={t("sub_search")} placeholder={t("sub_search")} value={query} onChange={e=>setQuery(e.target.value)}/>
      <select value={filter} aria-label={t("status")} onChange={e=>setFilter(e.target.value)}>
        {["all",...(people?["TRIAL_ACTIVE","TRIAL_EXPIRED","LICENSE_ACTIVE","LICENSE_EXPIRED","LICENSE_REVOKED","ACCOUNT_DISABLED","UNLIMITED_OWNER"]:stats.slice(1,6))]
          .map(k=><option key={k} value={k}>{label(t,k)}</option>)}
      </select>
    </div>
    {!people && members.some(u=>u.requested) && <strong>{t("sub_requests")} · {members.filter(u=>u.requested).length}</strong>}
    {matches.slice(0,limit).map(row=>people?<div className="sub-record" key={row.id}>
      <strong>{row.username} · {label(t,row.status)}</strong>
      <p>{role(t,row.role)} · {date(row.through)}</p>
      {row.requested && <Button small disabled={busy} onClick={()=>action("subscriptions/resolve",{id:row.id})}>
        <LuMail/> {t("sub_resolve")} · {date(row.requested)}
      </Button>}
    </div>:<KeyHistory item={row} key={row.id} now={now} onRevoke={k=>action("licenses/revoke",{id:k.id})}/>)}
    {limit<matches.length && <Button variant="secondary" onClick={()=>setLimit(limit+20)}>{t("sub_all")} ({matches.length})</Button>}
  </div>;
}
