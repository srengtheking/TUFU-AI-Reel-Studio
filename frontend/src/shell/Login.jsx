import { createContext, useEffect, useRef, useState } from "react";
import { LuArrowRight, LuEye, LuEyeOff, LuGlobe, LuKeyRound, LuLayers, LuLock, LuMail, LuMic, LuUser, LuVideo } from "react-icons/lu";
import { useI18n } from "../i18n.jsx";
import { Button } from "../components/kit.jsx";
import { Modal, Spinner } from "../components/ui.jsx";
import { ask } from "../lib/confirm.jsx";
import { setStorageUser } from "../api.js";
import { auth, errorText, Expired, Licenses, Subscription } from "./Subscriptions.jsx";
import "./login.css";

export const Logout = createContext(null);
export const Account = createContext(null);
export function canOpen(role, id) {
  if (role === "super_admin" || ["dashboard","projects"].includes(id)) return true;
  if(id === "publisher") return role === "admin";
  return role !== "viewer" && ["reels","media","long","translator","voices","editor","sound","social"].includes(id);
}
const roles = ["viewer", "creator", "admin", "super_admin"];

function sessionChanged() {
  if (typeof BroadcastChannel === "undefined") return;
  const channel = new BroadcastChannel("tufu.session");
  channel.postMessage("refresh");
  channel.close();
}

function Input({ name, label, type="text", autoComplete, icon:Icon = LuUser }) {
  const {t} = useI18n();
  const [show, toggle] = useState(false);
  const secret = type === "password";
  return <div className="auth-input">
    {secret ? <LuLock/> : <Icon/>}
    <input name={name} type={secret && show ? "text" : type} aria-label={label} placeholder={label}
      required maxLength={256} autoComplete={autoComplete} />
    {secret && <button type="button" aria-label={t(show ? "auth_hide" : "auth_show")} onClick={()=>toggle(!show)}>
      {show ? <LuEyeOff/> : <LuEye/>}
    </button>}
  </div>;
}

function NewPassword() {
  const {t} = useI18n();
  return <>
    <Input name="password" type="password" label={t("auth_newPassword")} autoComplete="new-password"/>
    <Input name="confirm" type="password" label={t("auth_confirm")} autoComplete="new-password"/>
    <small>{t("auth_policy")}</small>
  </>;
}

function Identity() {
  const {t}=useI18n();
  return <>
    <Input name="full_name" label={t("auth_full")} autoComplete="name"/>
    <Input name="username" label={t("auth_username")} autoComplete="username"/>
    <Input name="email" type="email" label={t("auth_email")} autoComplete="email" icon={LuMail}/>
    <NewPassword/>
  </>;
}

function Brand() {
  const {t} = useI18n();
  return <section className="auth-brand">
    <div className="auth-mark">
      <div className="auth-emblem"><img src="/logo_tufu_ai_reel_studio.png" alt=""/></div>
      <h1>TUFU AI <span>Reel Studio</span></h1>
    </div>
    <p>{t("auth_tag")}</p>
    <div className="auth-tools">
      {[[LuVideo,"auth_video"],[LuMic,"auth_dub"],[null,"auth_captions"],[LuLayers,"auth_reels"]].map(([Icon,key])=>
        <div key={key}><i>{Icon ? <Icon/> : "Aa"}</i>{t(key)}</div>)}
    </div>
  </section>;
}

function Welcome({info, notice}) {
  const {t, lang, setLang} = useI18n();
  const [mode, modeSet]=useState(info.setup ? "setup":"login");
  const [message, setMessage] = useState(notice);
  const [busy,setBusy]=useState(false);
  const login = mode==="login", setup=mode==="setup", reset=mode==="reset-password";
  const head = login ? "welcome" : setup ? "setup" : reset ? "reset" : "register";
  function switchTo(page, text="") { modeSet(page); setMessage(text); }
  async function action(event) {
    event.preventDefault();
    if(busy) return;
    setBusy(true);
    setMessage("");
    try {
      if(event.currentTarget.tagName==="BUTTON"){
        await auth("forgot-password",{});
        switchTo("reset-password");
        return;
      }
      const data = Object.fromEntries(new FormData(event.currentTarget));
      const result = await auth(mode,{...data, lang, remember:!!data.remember});
      if (result.user) {
        sessionChanged();
        setMessage(t("auth_success"));
        location.hash="/dashboard";
        location.reload();
        return;
      }
      switchTo("login",t(reset ? "auth_passwordChanged" : "sub_registered"));
    } catch(e) { setMessage(errorText(t,e)); }
    finally { setBusy(false); }
  }
  return <main className={login ? "auth-page auth-compact" : "auth-page auth-enroll"} lang={lang}>
    {!login && <Brand/>}
    <section className="auth-card">
      {login && <h1 className="auth-name">
        <span className="auth-emblem"><img src="/logo_tufu_ai_reel_studio.png" alt=""/></span>
        TUFU AI Reel Studio
      </h1>}
      <button className="auth-locale" type="button" aria-label={t("language")} onClick={()=>setLang(lang==="en"?"km":"en")}>
        <LuGlobe/> {lang==="en"?"ខ្មែរ":"English"}
      </button>
      <h2>{t(`auth_${head}`)}</h2>
      {mode==="register" && <p>{info.trial_days ? <>{t("sub_free")} · {info.trial_days} {t("sub_days")}</> : t("sub_noTrial")}</p>}
      {setup && <p>{t(info.legacy ? "auth_legacy":"auth_setupHint")}</p>}
      {setup && !info.legacy && <code>docker compose exec studio python -m app.auth</code>}
      {reset && <><p>{t("auth_help")}</p><details><summary>{t("auth_ownerHelp")}</summary>
        <code>docker compose exec studio python -m app.auth USERNAME</code></details></>}
      <form key={mode} onSubmit={action} method="post">
        {login ? <>
          <Input name="username" icon={LuMail} label={t("auth_identifier")} autoComplete="username"/>
          <Input name="password" type="password" label={t("login_password")} autoComplete="current-password"/>
          <div className="auth-options">
            <label><input name="remember" type="checkbox"/>{t("auth_remember")}</label>
            <button type="button" disabled={busy} onClick={action}>{t("auth_forgot")}</button>
          </div>
        </> : <>
          {(setup || reset) && <Input name="proof" type="password" label={t(setup && info.legacy ? "auth_old":"auth_proof")} autoComplete="one-time-code" icon={LuKeyRound}/>}
          {mode==="register" && <label className="row gap between">{t("sub_preferred")}<select name="lang" value={lang} onChange={e=>setLang(e.target.value)}>
            <option value="en">English</option><option value="km">ខ្មែរ</option>
          </select></label>}
          {reset ? <NewPassword/> : <Identity/>}
        </>}
        {message && <div className="auth-message" role="alert">{message}</div>}
        <button className="auth-submit" type="submit" disabled={busy}>
          {busy ? <Spinner/> : <>{t(`auth_${(login?"action":setup?"confirmSetup":head)}`)} <LuArrowRight/></>}
        </button>
      </form>
      {!setup && !login && <button className="auth-back" disabled={busy} onClick={()=>switchTo("login")}>{t("back")}</button>}
      {login && info.google && <>
        <div className="auth-divider">{t("auth_or")}</div>
        <a className="auth-google" href="/api/auth/google"><b>G</b>{t("auth_google")}</a>
      </>}
      {login && info.registration && <p>{t("auth_join")} <button disabled={busy} onClick={()=>switchTo("register")}>{t("auth_register")}</button></p>}
    </section>
  </main>;
}

function Security({info,close,initial}) {
  const {t}=useI18n();
  const [users,setUsers]=useState([]), [history,setHistory]=useState([]);
  const [message,setMessage]=useState(""), [busy,setBusy]=useState(false);
  const [tab,select]=useState(initial);
  const admin=info.user.role==="admin" || info.user.role==="super_admin";
  const choices=roles.map(r=><option key={r} value={r}>{t(`auth_${r}`)}</option>);
  useEffect(()=>{
    if(tab==="history" || tab==="users") auth(tab).then(tab==="history"?setHistory:setUsers).catch(e=>setMessage(errorText(t,e)));
  },[tab,t]);
  async function submit(path,data) {
    if(busy) return;
    setBusy(true);
    setMessage("");
    try {
      if(path.startsWith("users/") && !(await ask(t("auth_revoke")))) return;
      const result=await auth(path,data);
      if(path==="change-password") { sessionChanged(); location.reload(); return; }
      setUsers(await auth("users"));
      setMessage(result.code ? t("auth_help")+" "+result.code : t("done"));
    } catch(e) { setMessage(errorText(t,e)); }
    finally { setBusy(false); }
  }
  return <Modal title={t("auth_manage")} onClose={close} wide>
    <div className="stack pad auth-security">
      <strong>{info.user.full_name} · {t(`auth_${info.user.role}`)}</strong>
      {info.google && <a href="/api/auth/google">{t("auth_link")}</a>}
      <div className="row wrap">{["subscription","change","history",...(info.user.role==="super_admin"?["licenses"]:[]),...(admin?["users"]:[])].map(k=>
        <Button key={k} variant={tab===k?"primary":"secondary"} onClick={()=>{select(k);setMessage("");}}>{k==="subscription"?t("sub_subscription"):t(`auth_${k}`)}</Button>)}</div>
      {message && <p role="status">{message}</p>}
      {tab==="licenses" && <Licenses/>}
      {tab==="subscription" && <Subscription state={info.subscription}/>}
      {tab==="history" && history.map((r,i)=><div className="row between" key={i}>
        <span>{new Date(r.happened*1000).toLocaleString()}</span><span>{r.client}</span>{t(r.success?"auth_success":"failed")}
      </div>)}
      {tab==="users" && users.map(u=><div className="row wrap" key={u.id}>
        <span className="grow">{u.username} · {u.email}</span>
        {u.id!==info.user.id && <>
          <select aria-label={t("auth_role")+" "+u.username} disabled={busy} value={u.role} onChange={e=>submit("users/"+u.id,{role:e.target.value})}>
            {choices.filter((item,i)=>i<2 || roles[i]===u.role)}
          </select>
          <label><input type="checkbox" checked={!!u.enabled} disabled={busy || info.user.role!=="super_admin"} onChange={()=>submit("users/"+u.id,{enabled:!u.enabled})}/> {t("enabled")}</label>
          <Button disabled={busy||!u.enabled} onClick={()=>submit("users/"+u.id,{reset:true})}>{t("auth_issue")}</Button>
        </>}
      </div>)}
      {tab==="change" && <form key={tab} className="stack" method="post" onSubmit={e=>{
        e.preventDefault();
        submit("change-password", Object.fromEntries(new FormData(e.currentTarget)));
      }}>
        <Input name="current" type="password" label={t("auth_old")} autoComplete="current-password"/><NewPassword/>
        <Button type="submit" busy={busy}>{t("save")}</Button>
      </form>}
    </div>
  </Modal>;
}

export function LoginGate({children}) {
  const {t}=useI18n();
  const [info,setInfo]=useState(null), [notice,setNotice]=useState(""), [open,setOpen]=useState(false);
  const [offline,setOffline]=useState(false);
  const last=useRef(null);
  const [path,setPath]=useState(location.hash);
  useEffect(()=>{
    const route=()=>setPath(location.hash);
    window.addEventListener("hashchange",route);
    return ()=>window.removeEventListener("hashchange",route);
  },[]);
  useEffect(()=>{
    const sub=info?.subscription;
    if(!sub?.active || !sub.expires) return;
    const remaining=(sub.expires-sub.server_time)*1000;
    if(remaining>65000) return;
    const timer=setTimeout(()=>window.dispatchEvent(new Event("tufu:subscription")),Math.max(100,remaining+50));
    return ()=>clearTimeout(timer);
  },[info]);
  useEffect(()=>{
    let active=true, sequence=0;
    async function check(){
      const id=++sequence;
      try {
        const data=await auth("me");
        if(!active || id!==sequence) return;
        if(last.current && last.current!==data.user?.id) {
          if(data.user) { location.reload();return; }
          setNotice(t("auth_expired"));
          setOpen(false);
        }
        if(location.hash.includes("error=google")) setNotice(t("auth_googleError"));
        last.current=data.user?.id;
        if (data.user) setStorageUser(data.user.id);
        setInfo(data);
        setOffline(false);
      }catch{ if(active && id===sequence) setOffline(true); }
    }
    check();
    const events=["focus","pageshow","tufu:unauthorized","tufu:subscription"];
    events.forEach(e=>window.addEventListener(e,check));
    const timer=setInterval(check,60000);
    const channel=typeof BroadcastChannel==="undefined" ? null : new BroadcastChannel("tufu.session");
    if(channel) channel.onmessage=()=>location.reload();
    return ()=>{active=false;channel?.close();clearInterval(timer);events.forEach(e=>window.removeEventListener(e,check));};
  },[t]);
  async function logout(){
    try { await auth("logout",{}); sessionChanged(); location.hash="/login"; location.reload(); }
    catch { setNotice(t("auth_offline")); }
  }
  if(!info) return <main className="auth-page">{offline ? <div role="alert"><Button onClick={()=>location.reload()}>{t("auth_offline")} · {t("retry")}</Button></div>:<Spinner/>}</main>;
  if(!info.user) return <Welcome info={info} notice={notice}/>;
  const state=info.subscription;
  const account=()=>setOpen("subscription");
  const expired=!state.active && !/^#\/projects(?:\/|$|\?)/.test(path);
  const user={...info.user,role:state.access_role};
  return <Account.Provider value={{user,subscription:state,open:account}}><Logout.Provider value={logout}>
    {notice && <div role="alert">{notice}</div>}
    {open && <Security info={info} initial={open} close={()=>setOpen(false)}/>}
    {expired ? <Expired state={state} account={account} logout={logout}/> : children}
  </Logout.Provider></Account.Provider>;
}
