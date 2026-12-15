import {useEffect,useState} from 'react';
import {api,jsonRequest} from '../lib/api';
import {useLocale} from '../lib/locale';
import {accountText,AccountKey} from '../lib/account-copy';
export function AccountAdmission({onChange}:{onChange:()=>Promise<void>}) {
  const {lang}=useLocale();const c=(key:AccountKey)=>accountText(lang,key);
  const [requests,setRequests]=useState<any[]>([]);
  const [busy,setBusy]=useState(false);const [error,setError]=useState(false);const [saved,setSaved]=useState(false);
  const [selected,setSelected]=useState('');const [note,setNote]=useState('');
  const load=async()=>setRequests(await api('/api/accounts/requests?kind=delete_personal_data&pending_only=true'));
  useEffect(()=>{load().catch(()=>setError(true));},[]);
  const act=async(path:string,options:RequestInit)=>{setBusy(true);setError(false);setSaved(false);try{await api(path,options);await load();await onChange();setSelected('');setNote('');setSaved(true);}catch{setError(true);}finally{setBusy(false);}};
  const review=(decision:string)=>{if(note.trim()&&window.confirm(c('confirmReview')))void act(`/api/accounts/requests/${selected}/review`,jsonRequest({decision,note}));};
  if(!requests.length&&!error)return null;
  return <div className="account-admission">
    <h3>{c('delete_personal_data')}</h3>{error&&<p role="alert">{c('failed')}</p>}{saved&&<p role="status">{c('saved')}</p>}
    {!requests.length&&<p>{c('noRequests')}</p>}
    {requests.map(r=><article key={r.id} className="account-request"><div className="request-description">
        <strong>{r.email}</strong><p>{c(r.kind)} · {c(r.status)}</p>
        {r.review_note&&<p>{r.review_note}</p>}
      </div>
      {r.status==='pending'&&<button className="btn btn-secondary" disabled={busy} onClick={()=>{setSelected(r.id);setNote('');}}>{c('review')}</button>}
      {selected===r.id&&<div className="request-review"><label>{c('note')}<textarea className="input" maxLength={1000} required value={note} onChange={e=>setNote(e.target.value)}/></label><div className="review-actions"><button className="btn btn-primary" disabled={busy||!note.trim()} onClick={()=>review('approve')}>{c('approve')}</button><button className="btn btn-secondary" disabled={busy||!note.trim()} onClick={()=>review('reject')}>{c('reject')}</button></div></div>}
    </article>)}
  </div>;
}
