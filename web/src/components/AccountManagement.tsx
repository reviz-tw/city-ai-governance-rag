import {useEffect, useRef, useState} from 'react';
import {api} from '../lib/api';
import {useLocale} from '../lib/locale';
import {AccountAdmission} from './AccountAdmission';
import {accountText} from '../lib/account-copy';
type Account = {email:string; role:string; active:boolean; pending_request?:{id:string;kind:'register';reason:string}};
const roles = ['reader', 'editor', 'admin'] as const;
function LoginHistory({email}:{email:string}) {
  const {lang,t,error:errorText}=useLocale();
  const [open,setOpen]=useState(false);
  const [visibleCount,setVisibleCount]=useState(50);
  const [times,setTimes]=useState<number[]|null>(null);
  const [error,setError]=useState<unknown>(null);
  useEffect(()=>{
    if(!open)return;
    let active=true;
    setTimes(null);
    setVisibleCount(50);
    setError(null);
    api(`/api/accounts/${encodeURIComponent(email)}/login-history`)
      .then(rows=>{if(active)setTimes(rows);})
      .catch(e=>{if(active)setError(e);});
    return ()=>{active=false;};
  },[open,email]);
  return <details onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary>{accountText(lang,'loginHistory')}</summary>
    {open&&(error?<p role="alert">{errorText(error)}</p>:times===null?<p>{t('loading')}</p>:
      times.length?<><ul>{times.slice(0,visibleCount).map((time,i)=><li key={i}><time dateTime={new Date(time*1000).toISOString()}>
        {new Date(time*1000).toLocaleString(lang==='zh'?'zh-TW':lang)}</time></li>)}</ul>
      {times.length>visibleCount&&<button className="btn btn-secondary" onClick={()=>setVisibleCount(count=>count+50)}>{accountText(lang,'olderLogins')}</button>}</>:<p>{accountText(lang,'noLogins')}</p>)}
  </details>;
}
export function AccountManagement({email, onClose}:{email:string; onClose:()=>void}) {
  const {t, lang, error:errorText} = useLocale();
  const [accounts,setAccounts]=useState<Account[]>([]);
  const [newEmail,setNewEmail]=useState('');
  const [role,setRole]=useState('reader');
  const [error,setError]=useState<unknown>(null);
  const [busy,setBusy]=useState(false);
  const [ready,setReady]=useState(false);
  const loadId=useRef(0);
  const load=async()=>{
    const id=++loadId.current;
    const rows=await api('/api/accounts');
    if(id===loadId.current){setAccounts(rows);setReady(true);}
  };
  useEffect(()=>{
    const refresh=()=>{if(!document.hidden)load().catch(setError);};
    refresh();
    const timer=window.setInterval(refresh,30000);
    document.addEventListener('visibilitychange',refresh);
    return ()=>{++loadId.current;window.clearInterval(timer);document.removeEventListener('visibilitychange',refresh);};
  },[]);
  const save=async(path:string, method:string, body?:unknown)=>{
    setBusy(true);setError(null);
    try {await api(path,{method,headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});await load();if(path==='/api/accounts'&&method==='POST')setNewEmail('');}
    catch(e:any){setError(e);}finally{setBusy(false);}
  };
  return <section className="account-management account-admin" aria-label={t('accounts')}>
    <div className="account-heading"><h2>{t('accounts')}</h2><button className="btn btn-secondary" onClick={onClose}>{t('close')}</button></div>
    <p className="account-intro">{t('accountIntro')}</p>

    {error != null && <p role="alert">{errorText(error)}</p>}
    <form onSubmit={e=>{e.preventDefault();save('/api/accounts','POST',{email:newEmail,role,active:true});}} className="account-create">
      <label>{t('email')}<input className="input" type="email" required maxLength={320} value={newEmail} onChange={e=>setNewEmail(e.target.value)}/></label>
      <label>{t('accountRole')}<select className="input" value={role} onChange={e=>setRole(e.target.value)}>{roles.map(value=><option key={value} value={value}>{t(`role_${value}`)}</option>)}</select></label>
      <button className="btn btn-primary" disabled={busy||!ready}>{t('addAccount')}</button>
    </form>
    {!ready && error == null && <p role="status">{t('loading')}</p>}
    <div className="account-list">{accounts.map(a=><article key={a.email} className="account-row">
      <div className="account-identity">
        <strong>{a.email}</strong>
        <LoginHistory email={a.email}/>
        {a.pending_request?.reason&&<span>{a.pending_request.reason}</span>}
      </div>
      <label>{t('accountRole')}<select className="input" aria-label={t('accountRoleLabel',{email:a.email})} value={a.role} disabled={busy||a.email===email||a.pending_request?.kind==='register'} onChange={e=>save(`/api/accounts/${encodeURIComponent(a.email)}`,'PATCH',{role:e.target.value,active:a.active})}>{roles.map(value=><option key={value} value={value}>{t(`role_${value}`)}</option>)}</select></label>
      <label>{accountText(lang,'status')}<select className="input" aria-label={a.email+' '+accountText(lang,'status')}
        value={a.pending_request?.kind==='register'?'pending':a.active?'active':'inactive'} disabled={busy||a.email===email}
        onChange={e=>{
          if(a.pending_request?.kind==='register'){
            save(`/api/accounts/requests/${a.pending_request.id}/review`,'POST',{decision:'approve',note:accountText(lang,'approved')});
          }else{
            save(`/api/accounts/${encodeURIComponent(a.email)}`,'PATCH',{role:a.role,active:e.target.value==='active'});
          }
        }}>
        {a.pending_request?.kind==='register'&&<option value="pending">{accountText(lang,'applying')}</option>}
        <option value="active">{t('accountActive')}</option>
        {a.pending_request?.kind!=='register'&&<option value="inactive">{t('accountInactive')}</option>}
      </select></label>
      <button className="btn btn-secondary" disabled={busy||a.email===email} onClick={()=>{if(window.confirm(t('deleteAccountPrompt',{email:a.email})))save(`/api/accounts/${encodeURIComponent(a.email)}`,'DELETE');}}>{t('delete')}</button>
    </article>)}</div>
    <AccountAdmission onChange={load}/>
  </section>;
}
