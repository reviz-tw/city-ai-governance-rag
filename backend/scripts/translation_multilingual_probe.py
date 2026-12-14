"""Live 7-language x 10-chunk probe; reuses published source samples, no DB writes."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import threading
import time
from google import genai
from google.genai import types
from google.oauth2.credentials import Credentials
from app.core.config import settings
from app.services import gemini
from app.services.gemini_translation import GeminiTranslator
from app.services.translations import TranslationError

TARGETS = ['ja', 'fr', 'es', 'ru', 'zh-CN', 'ko', 'de']
def gc(*args):
    return subprocess.check_output(['gcloud', *args, '--quiet'], text=True).strip()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    prior = json.loads(Path(args.samples).read_text())
    rows = []
    for lang in ['zh-TW', 'en']:
        group = [r for r in prior['results'] if r['source_language'] == lang][:5]
        assert len(group) == 5
        rows.extend(group)
    assert len({(r['document_id'], r['chunk_id']) for r in rows}) == 10
    service = json.loads(gc('run', 'services', 'describe', 'city-rag-backend-dev', '--region=asia-east1', '--project=tdf-ocf', '--format=json'))
    env = {v['name']:v.get('value') for v in service['spec']['template']['spec']['containers'][0]['env']}
    assert env.get('TRANSLATION_RUNTIME') == 'gemini'
    for key in ['GCP_PROJECT_ID', 'GEMINI_PROVIDER', 'GEMINI_LOCATION', 'TRANSLATION_MODEL', 'TRANSLATION_MODEL_REVISION', 'TRANSLATION_RULES_VERSION']:
        if env.get(key):setattr(settings, key, env[key])
    assert settings.GEMINI_PROVIDER == 'vertex'
    settings.TRANSLATION_VERIFICATION_ENABLED = False
    settings.TRANSLATION_GEMINI_TIMEOUT_MS = 60000
    credentials = Credentials(gc('auth', 'print-access-token'))
    state, lock, clients = threading.local(), threading.Lock(), []
    original_client, original_generate = gemini.client, gemini.generate
    @contextmanager
    def authenticated_client():
        if not hasattr(state, 'client'):
            state.client = genai.Client(vertexai=True, project=settings.GCP_PROJECT_ID, location=settings.GEMINI_LOCATION, credentials=credentials, http_options=types.HttpOptions(timeout=60000))
            with lock:clients.append(state.client)
        yield state.client
    def capture(*a, **kw):
        value = original_generate(*a, **kw)
        state.raw.append(value)
        return value
    gemini.client, gemini.generate = authenticated_client, capture
    report = dict(started_at=datetime.now(timezone.utc).isoformat(), model=settings.TRANSLATION_MODEL,
        location=settings.GEMINI_LOCATION, deployed_revision=service['status']['latestReadyRevisionName'],
        source_commit=subprocess.check_output(['git','rev-parse','HEAD'], text=True).strip(),
        verification_enabled=False, database_writes=False, cache_used=False, concurrency=3,
        targets=TARGETS, expected_calls=70, retries=0,
        method='Same 10 published chunks per target, one live adapter call each; no retries or cache reads.',
        sampling='First five zh-TW and first five en metadata samples from prior purposive verification probe; not a random corpus sample.',
        probe_source=Path(__file__).read_text(), results=[])
    output = Path(args.output)
    def save():
        report['summary'] = {lang:dict(tested=len(rr := [r for r in report['results'] if r['target_language']==lang]),
            completed=sum(r['status']=='completed' for r in rr),
            errors=dict(Counter(r['status'] for r in rr if r['status']!='completed'))) for lang in TARGETS}
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    def run(row, target):
        result = {k:row[k] for k in ['document_id','title','source_language','version','chunk_id','original','category']}
        result.update(target_language=target, source_sha256=hashlib.sha256(row['original'].encode()).hexdigest())
        state.raw = []
        tick = time.monotonic()
        try:
            result['translation'] = GeminiTranslator().translate(row['original'], row['source_language'], target)
            result['status'] = 'completed'
        except Exception as exc:
            result['status'] = str(exc) if isinstance(exc, TranslationError) else type(exc).__name__
            result['diagnostic'] = getattr(exc, 'diagnostic', None)
        result['seconds'] = round(time.monotonic()-tick, 2)
        result['raw_responses'] = state.raw
        return result
    tick = time.monotonic()
    try:
        save()
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(run, row, target) for target in TARGETS for row in rows]
            for future in as_completed(futures):
                result = future.result()
                report['results'].append(result)
                save()
                print(json.dumps(dict(done=len(report['results']), target=result['target_language'], chunk=result['chunk_id'], status=result['status'], seconds=result['seconds'])), flush=True)
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        report['wall_seconds'] = round(time.monotonic()-tick, 2)
        save()
        print('SUMMARY '+json.dumps(report['summary']), flush=True)
    finally:
        gemini.client, gemini.generate = original_client, original_generate
        for api in clients:api.close()

if __name__ == '__main__':
    main()
