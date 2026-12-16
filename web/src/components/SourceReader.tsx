import {WorkspacePanel} from './WorkspacePanel';
import {useEffect, useRef, useState} from 'react';
import {api, ApiError, jsonRequest} from '../lib/api';
import {watchTranslations} from '../lib/translation-polling';
import {selectableContentLanguages, CONTENT_LANGUAGES} from '../lib/languages';
import {useLocale} from '../lib/locale';
import {Citation, ChunkTranslationResult} from '../types';
import {sourceDisplayText} from '../lib/source-display';
import {TranslationPassages} from './TranslationPassages';

function SavedExcerpt({citation,path,target}:{citation:Citation;path:string;target:string}) {
  const {t,error:errorText}=useLocale();
  const [text,setText]=useState<string>();
  const [error,setError]=useState<unknown>();
  const [attempt,setAttempt]=useState(0);
  useEffect(()=>{
    const controller=new AbortController();
    setError(undefined);
    api(path,{...jsonRequest({language:target}),signal:controller.signal})
      .then(value=>{if(!controller.signal.aborted)setText(value.text);})
      .catch(reason=>{if(!controller.signal.aborted)setError(reason);});
    return ()=>controller.abort();
  },[path,target,attempt]);
  return <section className="source-block">
    <strong>{t('savedExcerpt')}</strong>
    <p className="source-passage" dir="auto">{sourceDisplayText(citation.snippet || '')}</p>
    {text ? <p className="source-passage" dir="auto">{sourceDisplayText(text)}</p>
      : error ? <><p role="alert">{errorText(error)}</p><button className="btn btn-secondary" onClick={()=>setAttempt(v=>v+1)}>{t('retry')}</button></>
      : <p role="status">{t('translationRunning')}</p>}
  </section>;
}

export function SourceReader({citation,sessionId,turnId,onMissing,onClose}: {citation:Citation;sessionId:string;turnId:string;onMissing:()=>Promise<void>;onClose:()=>void}) {
  const {lang, t, error:errorText} = useLocale();
  const id = citation.document_id;
  const [doc,setDoc] = useState<any>();
  const [target,setTarget] = useState<string>(lang === 'zh' ? 'zh-TW' : lang);
  const [result,setResult] = useState<ChunkTranslationResult>();
  const [error,setError] = useState<unknown>();
  const [docError,setDocError] = useState<unknown>();
  const [useSaved,setUseSaved] = useState(false);
  const [refresh,setRefresh] = useState(0);
  const retryRequested=useRef(false);
  const selectionKey = JSON.stringify([id,citation.chunk_id,citation.block_ids,citation.version]);
  useEffect(()=>{
    let active=true;setDoc(undefined);setDocError(undefined);
    if(!id)return;
    api(`/api/library/${encodeURIComponent(id)}`).then(value=>{if(active)setDoc(value);}).catch(e=>{if(active)setDocError(e);});
    return()=>{active=false;};
  },[id]);
  useEffect(()=>{
    if(docError instanceof ApiError && docError.status===404)onMissing().catch(setError);
  },[docError,onMissing]);
  useEffect(()=>{
    setResult(undefined);setError(undefined);
    if(useSaved || !doc || (!citation.chunk_id&&!citation.block_ids?.length))return;
    const body = {
      language:target,
      retry_failed:retryRequested.current,
      version:citation.chunk_id&&citation.version?Number(citation.version):undefined,
      original_hash:!citation.chunk_id?citation.version:undefined,
      chunk_ids:citation.chunk_id?[citation.chunk_id]:[],
      block_ids:citation.chunk_id?[]:citation.block_ids||[],
    };
    retryRequested.current=false;
    const path=`/api/library/${encodeURIComponent(id)}/translations`;
    return watchTranslations(path,body,setResult,reason=>{
      if(citation.snippet && reason instanceof ApiError && [404,409,422].includes(reason.status))setUseSaved(true);
      else setError(reason);
    });
  },[doc,selectionKey,target,refresh,useSaved]);
  const blocks = (doc?.blocks || []).filter((b:any)=>citation.block_ids?.includes(b.id));
  const saved = Boolean(citation.snippet) && (!id ||
    (doc && !citation.chunk_id && !citation.block_ids?.length) ||
    useSaved);
  const languageSelector = <label>{t('translateTarget')}<select value={target} onChange={e=>setTarget(e.target.value)}>{selectableContentLanguages.map(([code,name])=><option key={code} value={code}>{name}</option>)}</select></label>;
  return <WorkspacePanel title={t('readerTitle')} onClose={onClose}>
    {!saved&&error&&<p role="alert">{errorText(error)}</p>}
    {!saved&&docError&&<p role="alert">{errorText(docError)}</p>}
    {!saved&&!doc&&!docError&&<p role="status">{t('loading')}</p>}
    {saved && <>
      <h2>{citation.title}</h2>
      {languageSelector}
      <SavedExcerpt key={target} citation={citation} target={target}
        path={`/api/sessions/${encodeURIComponent(sessionId)}/turns/${encodeURIComponent(turnId)}/citations/${citation.citation_id}/translation`}/>
    </>}
    {!saved&&doc&&<>
      <h2>{doc.title}</h2>
      <p>{t('sourceLanguage')}: {CONTENT_LANGUAGES[doc.language as keyof typeof CONTENT_LANGUAGES]||doc.language} · {t('version')}: {result?.version??doc.published_version}</p>
      <a className="btn btn-secondary" href={`/api/library/${encodeURIComponent(id)}/original`} target="_blank" rel="noreferrer">{t('openOriginal')}</a>
      {languageSelector}
      <p>{t('translationNote')}</p>
      {result?<TranslationPassages result={result}/>:<>
        {!error&&(citation.chunk_id||citation.block_ids?.length)?<p role="status">{t('loading')}</p>:null}
        {blocks.length?blocks.map((b:any)=><section key={b.id} className="source-block" dir="auto"><small>{t('page')} {b.page??t('unknownPage')} · {b.id}</small><p className="source-passage">{sourceDisplayText(b.text)}</p></section>):<blockquote className="source-passage" dir="auto">{sourceDisplayText(citation.snippet||'')}</blockquote>}
      </>}
      <button className="btn btn-secondary" onClick={()=>setRefresh(v=>v+1)}>{t('refresh')}</button>
      {result?.runtime==='gemini'&&result.chunks.some(c=>c.status==='failed')&&
        !result.chunks.some(c=>c.status==='queued'||c.status==='running')&&
        <button className="btn btn-secondary" onClick={()=>{retryRequested.current=true;setRefresh(v=>v+1);}}>{t('retry')}</button>}
    </>}
  </WorkspacePanel>;
}
