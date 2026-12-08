import {api, ApiError, jsonRequest} from './api';
import type {ChunkTranslationResult} from '../types';

// Read cached/original passages first. POST advances at most one requested chunk;
// GET observes an existing lease without launching duplicate model calls.
export function watchTranslations(
  path:string, body:Record<string, any>,
  onResult:(result:ChunkTranslationResult)=>void, onError:(error:unknown)=>void,
  dependencies = {request:api, schedule:setTimeout, cancel:clearTimeout},
) {
  let active=true, failures=0;
  let timer:ReturnType<typeof setTimeout>;
  let timeout:ReturnType<typeof setTimeout>;
  let controller:AbortController;
  const query=new URLSearchParams({language:body.language});
  if(body.version!==undefined)query.set('version',String(body.version));
  if(body.original_hash)query.set('original_hash',body.original_hash);
  (body.chunk_ids||[]).forEach((id:string)=>query.append('chunk_ids',id));
  (body.block_ids||[]).forEach((id:string)=>query.append('block_ids',id));
  const requestBody={...body};
  const schedule=(write:boolean, delay:number)=>{
    timer=dependencies.schedule(()=>void load(write),delay);
  };
  const load=async(write:boolean)=>{
    controller=new AbortController();
    timeout=dependencies.schedule(()=>controller.abort(),150000);
    const options=write?jsonRequest(requestBody):{};
    // Never replay an explicit reset after an uncertain network outcome.
    if(write)requestBody.retry_failed=false;
    try {
      const value:ChunkTranslationResult=await dependencies.request(
        write?path:`${path}?${query}`, {...options,signal:controller.signal});
      if(!active)return;
      failures=0;
      // Pin later requests to the version first read, even for legacy citations.
      requestBody.version=value.version;
      query.set('version',String(value.version));
      onResult(value);onError(undefined);
      const needsWork=value.chunks.some(c=>c.status==='missing'||c.status==='queued'||
        (requestBody.retry_failed&&c.status==='failed'));
      if(needsWork||value.chunks.some(c=>c.status==='running'))schedule(needsWork,value.chunks.some(c=>c.status==='missing')?0:5000);
    } catch(error) {
      if(!active)return;
      onError(error);
      const transient=!(error instanceof ApiError)||error.status===408||error.status===429||error.status>=500;
      if(transient&&failures++<3)schedule(write,Math.min(2000*2**failures,30000));
    } finally {
      dependencies.cancel(timeout);
    }
  };
  void load(false);
  return()=>{active=false;dependencies.cancel(timer);dependencies.cancel(timeout);controller?.abort();};
}
