import {useEffect,useState} from 'react';
import {api,jsonRequest} from '../lib/api';
import {useLocale} from '../lib/locale';
import {accountText,AccountKey} from '../lib/account-copy';
export function AccountProfile({onClose}:{onClose:()=>void}) {
  const {lang,t}=useLocale();const c=(key:AccountKey)=>accountText(lang,key);
  const [data,setData]=useState<any>(null);const [kind,setKind]=useState('deactivate');
  const [busy,setBusy]=useState(false);const [error,setError]=useState(false);
  const load=async()=>setData(await api('/api/account'));
  useEffect(()=>{load().catch(()=>setError(true));},[]);
  const act=async(path:string,options:RequestInit)=>{setBusy(true);setError(false);try{await api(path,options);await load();}catch{setError(true);}finally{setBusy(false);}};
  return <section className="account-management" aria-label={c('profile')}>
    <div className="account-heading"><h2>{c('profile')}</h2><button className="btn btn-secondary" onClick={onClose}>{t('close')}</button></div>
    {error&&<p role="alert">{c('failed')}</p>}
    {!data?<p role="status">{t('loading')}</p>:<>
      <dl><dt>{t('email')}</dt><dd>{data.email}</dd><dt>{c('name')}</dt><dd>{data.display_name}</dd><dt>{c('subject')}</dt><dd>{data.subject}</dd><dt>{t('accountRole')}</dt><dd>{t(data.role==='admin'?'role_admin':data.role==='editor'?'role_editor':'role_reader')}</dd></dl>
      <h3>{c('consents')}</h3>{data.consents.map((r:any)=><p key={r.accepted_at}>{c('terms')}: {r.terms_version} · {c('privacy')}: {r.privacy_version} · {new Date(r.accepted_at*1000).toLocaleString(lang==='zh'?'zh-TW':lang)}</p>)}
      <h3>{c('requests')}</h3><p>{c('warning')}</p>
      <form onSubmit={e=>{e.preventDefault();if(window.confirm(c('confirm')))void act('/api/account/requests',jsonRequest({kind}));}}>
        <select className="input" aria-label={c('requests')} value={kind} onChange={e=>setKind(e.target.value)}>{(['deactivate','delete_personal_data'] as const).map(k=><option key={k} value={k}>{c(k)}</option>)}</select>
        <button className="btn btn-primary" disabled={busy||data.requests.some((r:any)=>['pending','processing'].includes(r.status))}>{c('send')}</button>
      </form>
      {data.requests.map((r:any)=><article className="account-request" key={r.id}><strong>{c(r.kind)}</strong><p>{c(r.status)}</p><p>{r.review_note}</p>{r.status==='pending'&&<button className="btn btn-secondary" disabled={busy} onClick={()=>act(`/api/account/requests/${r.id}`,{method:'DELETE'})}>{c('cancel')}</button>}</article>)}
    </>}
  </section>;
}
