import {useEffect, useRef, useState} from 'react';
import {api, ApiError, jsonRequest} from '../lib/api';
import {loadGoogleIdentity} from '../lib/google-identity';
import {useLocale} from '../lib/locale';
import {InterfaceLanguage, INTERFACE_LANGUAGES, normalizeInterfaceLanguage} from '../lib/languages';
import {researchCopy} from '../lib/research-copy';
import {STRINGS} from '../i18n';
import {accountText} from '../lib/account-copy';
import {acceptLoginResult} from '../lib/account-login';
export function Login({onLogin, onLangChange}: {onLogin: (user: any) => void; onLangChange?: (lang: InterfaceLanguage) => void}) {
  const {lang,t,error:errorText} = useLocale();
  const root = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<unknown>(null);
  const [notConfigured, setNotConfigured] = useState(false);
  type ConsentStep = {
    credential:string; email:string; application:boolean; needsConsent:boolean;
    policy:{terms_version:string;privacy_version:string;zh:{terms:string[];privacy:string[]};en:{terms:string[];privacy:string[]}};
  };
  const [consent,setConsent]=useState<ConsentStep|null>(null);
  const [reason,setReason]=useState('');
  const [submitting,setSubmitting]=useState(false);
  const policy=consent?.policy;
  const [terms,setTerms]=useState(false);
  const [privacy,setPrivacy]=useState(false);
  const [admission,setAdmission]=useState<any>(null);
  const c=(key:Parameters<typeof accountText>[1])=>accountText(lang,key);
  function handleIdentity(result:any, credential:string) {
    setError(null);
    setTerms(false);
    setPrivacy(false);
    setReason('');
    if(result.access_status==='consent_required'||result.access_status==='application_required'){
      setAdmission(null);
      setConsent({credential,email:result.email,policy:result.policy,needsConsent:result.consent_required!==false,application:result.access_status==='application_required'});
      return;
    }
    setConsent(null);
    acceptLoginResult(result,onLogin,setAdmission);
  }
  async function confirmConsent() {
    if(!consent || (consent.needsConsent && (!terms || !privacy)) || submitting || (consent.application && !reason.trim()))return;
    setSubmitting(true);
    setError(null);
    try {
      const result=await api('/api/auth/login',jsonRequest({credential:consent.credential,
        ...(consent.needsConsent?{terms_version:consent.policy.terms_version,privacy_version:consent.policy.privacy_version}:{}),...(consent.application?{application_reason:reason.trim()}:{})}));
      handleIdentity(result,consent.credential);
    } catch(e) {
      if(e instanceof ApiError && (e.status===401 || e.status===428)){
        setConsent(null);
        setTerms(false);
        setPrivacy(false);
      }
      setError(e);
    } finally {setSubmitting(false);}
  }
  useEffect(() => {
    root.current?.replaceChildren();
    if(consent)return;
    let active = true;
    setNotConfigured(false);
    const initialize = async () => {
      try {
        await loadGoogleIdentity();
        const config = await api('/api/auth/config');
        if (!active) return;
        if (!config.client_id) {setNotConfigured(true); return;}
        window.google.accounts.id.initialize({client_id:config.client_id, callback: async ({credential}: {credential:string}) => {
          if (!active) return;
          try {
            const user=await api('/api/auth/login', jsonRequest({credential}));
            if(active)handleIdentity(user,credential);
          } catch (e: any) {if(active)setError(e);}
        }});
        root.current?.replaceChildren();
        window.google.accounts.id.renderButton(root.current, {theme:'outline', size:'large', shape:'pill', text:'signin_with', locale:lang==='zh'?'zh-TW':lang, width:Math.min(400, root.current?.clientWidth || 300)});
      } catch (e: any) {if(active)setError(e);}
    };
    void initialize();
    return () => {active = false;};
  }, [onLogin,lang,consent]);
  return <main className="login-page"><div className="login-card">
    {onLangChange && <select className="input interface-language" aria-label={researchCopy(lang).languageLabel} value={lang} onChange={e=>onLangChange(normalizeInterfaceLanguage(e.target.value))}>{Object.entries(INTERFACE_LANGUAGES).map(([code,name])=><option key={code} value={code}>{name}</option>)}</select>}
    <p className="eyebrow">{STRINGS[lang].brandSub}</p>
    <h1>{STRINGS[lang].brand}</h1>
    <p className="login-description">{consent ? consent.email : t('loginDescription')}</p>
    {policy&&<form className="account-policies" onSubmit={e=>{e.preventDefault();void confirmConsent();}}>
      {consent?.application&&<><h2>{c('register')}</h2><label>{c('applicationReason')}<textarea className="input" required maxLength={1000} value={reason} onChange={e=>setReason(e.target.value)}/></label></>}
      {consent?.needsConsent&&<>{(['terms','privacy'] as const).map(kind=><details key={kind}><summary>{c(kind)} · {policy[`${kind}_version`]}</summary>{policy.zh[kind].map((p:string,i:number)=><p lang="zh-TW" key={`zh-${i}`}>{p}</p>)}{lang!=='zh'&&policy.en[kind].map((p:string,i:number)=><p lang="en" key={`en-${i}`}>{p}</p>)}</details>)}
      <label><input type="checkbox" checked={terms} onChange={e=>setTerms(e.target.checked)}/>{c('agreeTerms')}</label>
      <label><input type="checkbox" checked={privacy} onChange={e=>setPrivacy(e.target.checked)}/>{c('agreePrivacy')}</label></>}
      <div className="review-actions">
        <button className="btn btn-primary" disabled={(consent?.needsConsent&&(!terms||!privacy))||submitting||(consent?.application&&!reason.trim())}>{c(consent?.application?'send':'acceptContinue')}</button>
        <button type="button" className="btn btn-secondary" disabled={submitting} onClick={()=>{setConsent(null);setError(null);}}>{t('cancel')}</button>
      </div>
    </form>}
    {admission&&<div role="status"><p>{admission.access_status==='pending'||(admission.request?.kind==='register'&&admission.request.status==='pending')?c('awaiting'):t('accountInactive')}</p>{admission.request&&<><p>{c(admission.request.kind)} · {c(admission.request.status)}</p><p>{admission.request.review_note}</p></>}</div>}
    {!consent&&<div className="google-signin" ref={root}/>}
    {notConfigured && <p role="alert">{t('loginNotConfigured')}</p>}
    {error != null && <p role="alert">{errorText(error)}</p>}
    <p className="login-note">{t('loginNote')}</p>
  </div></main>;
}
