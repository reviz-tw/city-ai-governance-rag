import {useEffect, useRef, useState} from 'react';
import {api, jsonRequest} from '../lib/api';
import {useLocale} from '../lib/locale';

type Folder = {id:string;name:string;path:string[];parent_id:string|null};
type Project = {id:string;name:string;city:string;description:string};
export type Catalogue = {revision:string;folders:Folder[];projects:Project[]};
export type Selection = {folder_ids:string[];project_ids:string[]};

export function ClassificationPicker({catalogue,value,onChange}:{
  catalogue:Catalogue;value:Selection;onChange:(v:Selection)=>void
}) {
  const {t}=useLocale();
  const [search,setSearch]=useState('');
  // Keep initially checked rows visible without jumping when a box is toggled.
  const initial=useRef(value);
  const match=(s:string)=>s.toLowerCase().replace(/台/g,'臺').includes(search.trim().toLowerCase().replace(/台/g,'臺'));
  const choices=(field:keyof Selection, rows:(Folder|Project)[])=>{
    const ids=value[field];
    return <fieldset>
      <legend>{t(field==='folder_ids'?'sourceFolders':'project')} ({ids.length})</legend>
      <div className="classification-list">
        {[...rows].sort((a,b)=>Number(initial.current[field].includes(b.id))-Number(initial.current[field].includes(a.id))).map(row=>{
          const title='path' in row?row.path.join(' / '):row.name;
          const checked=ids.includes(row.id);
          if(!match(title)&&!checked)return null;
          return <label key={row.id} title={'description' in row?row.description:title}>
            <input type="checkbox" checked={checked} onChange={()=>onChange({...value,
              [field]:checked?ids.filter(id=>id!==row.id):[...ids,row.id]})}/>{title}
          </label>;
        })}
      </div>
    </fieldset>;
  };
  return <>
    <input type="search" aria-label={t('categorySearch')} placeholder={t('categorySearch')} value={search} onChange={e=>setSearch(e.target.value)}/>
    <div className="classification-grid">
      {choices('folder_ids',catalogue.folders)}
      {choices('project_ids',catalogue.projects)}
    </div>
  </>;
}

function CategoryForm({catalogue,save}:{catalogue:Catalogue;save:(data:object)=>void}) {
  const {t}=useLocale();
  const [kind,setKind]=useState<'folder'|'project'>('folder');
  const [id,setId]=useState('');
  const folder=kind==='folder';
  const rows=folder?catalogue.folders:catalogue.projects;
  const currentFolder=catalogue.folders.find(f=>f.id===id);
  const currentProject=catalogue.projects.find(p=>p.id===id);
  return <>
    <div className="classification-grid">
      <label>{t('categoryType')}<select value={kind} onChange={e=>{setKind(e.target.value as typeof kind);setId('');}}>
        <option value="folder">{t('sourceFolders')}</option><option value="project">{t('project')}</option>
      </select></label>
      <label>{t('categoryTarget')}<select value={id} onChange={e=>setId(e.target.value)}>
        <option value="">{t(folder?'newFolder':'newProject')}</option>
        {rows.map(row=><option key={row.id} value={row.id}>{'path' in row?row.path.join(' / '):row.name}</option>)}
      </select></label>
    </div>
    <form key={kind+id} onSubmit={event=>{
      event.preventDefault();
      save({kind,id:id||null,revision:catalogue.revision,...Object.fromEntries(new FormData(event.currentTarget))});
    }}>
      <label>{t('categoryName')}<input required name="name" maxLength={folder?200:120}
        pattern={folder?'[^/]+':undefined} defaultValue={folder?currentFolder?.name:currentProject?.name}/></label>
      {folder?<label>{t('parentFolder')}<select name="parent_id" defaultValue={currentFolder?.parent_id||''}>
        <option value="">{t('rootFolder')}</option>
        {catalogue.folders.filter(f=>!currentFolder||!currentFolder.path.every((part,i)=>part===f.path[i]))
          .map(f=><option key={f.id} value={f.id}>{f.path.join(' / ')}</option>)}
      </select></label>:<>
        <label>{t('cityMetadata')}<input name="city" maxLength={100} defaultValue={currentProject?.city}/></label>
        <label>{t('projectDescription')}<textarea name="description" maxLength={4000} defaultValue={currentProject?.description}/></label>
      </>}
      <button className="btn btn-primary">{t('saveClassification')}</button>
    </form>
  </>;
}

export function ClassificationDialog({catalogue,document:doc,close,updated,changed}:{
  catalogue:Catalogue;document?:any;close:()=>void;updated:(data:Catalogue)=>Promise<void>;changed:(id:string,data:any)=>void
}) {
  const {t,error}=useLocale();
  const dialog=useRef<HTMLDialogElement>(null);
  const [busy,setBusy]=useState(false);
  const [failure,setFailure]=useState('');
  const [value,setValue]=useState<Selection>({folder_ids:doc?.folder_ids||[],project_ids:doc?.project_ids||[]});
  useEffect(()=>{const panel=dialog.current!;panel.showModal();return ()=>panel.close();},[]);
  const save=async(data:any)=>{
    setBusy(true);setFailure('');
    try {
      if(doc){
        const result=await api('/api/library/'+encodeURIComponent(doc.id)+'/classification',
          jsonRequest({...value,revision:doc.classification_revision},'PATCH'));
        changed(doc.id,result);
      }else{
        if(data.parent_id==='')data.parent_id=null;
        await updated(await api('/api/classification',jsonRequest(data)));
      }
      close();
    }catch(e){setFailure(error(e));setBusy(false);}
  };
  return <dialog ref={dialog} className="classification-dialog library-controls" aria-labelledby="classification-title"
    onCancel={e=>{e.preventDefault();if(!busy)close();}}>
    <fieldset disabled={busy}>
      <div className="classification-heading"><h2 id="classification-title">{t(doc?'editClassification':'manageClassification')}</h2>
        <button type="button" className="btn" onClick={close}>{t('close')}</button></div>
      {doc?<><strong>{doc.title}</strong><p>{t('selectionHelp')}</p>
        <ClassificationPicker catalogue={catalogue} value={value} onChange={setValue}/>
        <button className="btn btn-primary" disabled={!value.folder_ids.length} onClick={()=>save(value)}>{t('saveClassification')}</button>
      </>:<CategoryForm catalogue={catalogue} save={save}/>}
      {failure&&<p role="alert">{failure}</p>}
    </fieldset>
  </dialog>;
}
