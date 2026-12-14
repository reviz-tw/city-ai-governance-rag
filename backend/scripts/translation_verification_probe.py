"""Bounded live Gemini comparison on shared published chunks; no database writes.

Run from an authenticated Cloud Shell with cloud-sql-python-connector[pg8000].
Each chunk makes exactly one real model call. Both verification modes then use
the identical raw response, avoiding model variation and duplicate API charges.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import time
from urllib.parse import urlparse, unquote

from app.core.config import settings
from app.services import gemini
from app.services.gemini_translation import GeminiTranslator
from app.services.translations import TranslationError
from app.services.languages import LANG_NAMES


def command(*args):
    return subprocess.check_output(['gcloud', *args, '--quiet'], text=True).strip()


def candidates(credentials):
    from google.cloud.sql.connector import Connector
    # Keep the secret and access token in memory; never include them in output.
    url = urlparse(command('secrets', 'versions', 'access', 'latest',
                          '--secret=city-governance-database-url', '--project=tdf-ocf'))
    with Connector(credentials=credentials, refresh_strategy='LAZY') as connector:
        conn = connector.connect('tdf-ocf:asia-east1:city-governance-postgres', 'pg8000',
                                 user=unquote(url.username), password=unquote(url.password),
                                 db=url.path.lstrip('/'), timeout=30)
        try:
            cursor = conn.cursor()
            cursor.execute('SET TRANSACTION READ ONLY')
            cursor.execute("SET LOCAL statement_timeout = '30s'")
            cursor.execute("""
                SELECT d.id, d.title, d.language, p.version, c->>'id', c->>'content',
                    EXISTS(SELECT 1 FROM chunk_translations t
                        WHERE t.document_id=d.id AND t.version=p.version
                        AND t.chunk_id=c->>'id' AND t.status='failed'
                        AND t.language=CASE WHEN d.language IN ('zh-TW','zh-CN') THEN 'en' ELSE 'zh-TW' END
                        AND t.error IN ('numbers_mismatch','links_mismatch','table_structure_mismatch'))
                FROM documents d JOIN publications p
                    ON p.document_id=d.id AND p.version=d.published_version,
                    LATERAL jsonb_array_elements(p.chunks::jsonb) c
                WHERE d.shared=true AND p.status='published'
                    AND char_length(c->>'content') BETWEEN 300 AND 5000
                    AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements_text(d.extraction_warnings::jsonb) w
                                    WHERE w LIKE 'OCR_REQUIRED%%')
                ORDER BY md5(d.id || (c->>'id')) LIMIT 2000
            """)
            return [dict(document_id=r[0], title=r[1], source_language=r[2], version=r[3],
                         chunk_id=r[4], original=r[5], historical_verification_failure=r[6],
                         target_language='en' if r[2] in ('zh-TW', 'zh-CN') else 'zh-TW')
                    for r in cursor.fetchall() if r[2] in LANG_NAMES]
        finally:
            conn.rollback()
            conn.close()


def select_samples(rows, limit):
    selected, seen, docs, languages = [], set(), Counter(), Counter()
    def take(row, category):
        key = (row['document_id'], row['chunk_id'])
        if key in seen or len(selected) >= limit:
            return False
        selected.append({**row, 'category':category})
        seen.add(key); docs[row['document_id']] += 1; languages[row['source_language']] += 1
        return True
    per_group = max(1, limit//3)
    for label, predicate in [('historical_failure', lambda r:r['historical_verification_failure']),
                              ('table', lambda r:'\t' in r['original'])]:
        count = 0
        for row in rows:
            if predicate(row) and docs[row['document_id']] < 2 and take(row, label):
                count += 1
                if count >= per_group:
                    break
    while len(selected) < limit:
        remaining = [r for r in rows if (r['document_id'], r['chunk_id']) not in seen]
        if not remaining:
            break
        row = min(remaining, key=lambda r:(languages[r['source_language']], docs[r['document_id']]))
        take(row, 'language_diversity')
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=12, choices=range(1, 25))
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    from google.oauth2.credentials import Credentials
    from google import genai
    from google.genai import types
    credentials = Credentials(command('auth', 'print-access-token'))
    service = json.loads(command('run', 'services', 'describe', 'city-rag-backend-dev',
                                '--region=asia-east1', '--project=tdf-ocf', '--format=json'))
    env = {v['name']:v.get('value') for v in service['spec']['template']['spec']['containers'][0]['env']}
    if env.get('TRANSLATION_RUNTIME') != 'gemini':
        raise SystemExit('The deployed translation runtime is not Gemini; no calls made.')
    for name in ('GCP_PROJECT_ID', 'GEMINI_PROVIDER', 'GEMINI_LOCATION', 'TRANSLATION_MODEL',
                 'TRANSLATION_MODEL_REVISION', 'TRANSLATION_RULES_VERSION'):
        if env.get(name):
            setattr(settings, name, env[name])
    settings.TRANSLATION_GEMINI_TIMEOUT_MS = 60000
    if settings.GEMINI_PROVIDER != 'vertex':
        raise SystemExit('Expected the deployed Vertex provider; no calls made.')
    rows = select_samples(candidates(credentials), args.limit)
    report = dict(started_at=datetime.now(timezone.utc).isoformat(),
                  deployed_revision=service['status']['latestReadyRevisionName'],
                  model=settings.TRANSLATION_MODEL, location=settings.GEMINI_LOCATION,
                  source_commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
                  sampling='Purposive: prior verification failures, tables and diverse languages; not a corpus estimate.',
                  method='One real Gemini response per chunk; replay identical response through both adapter modes.',
                  database_writes=False, results=[])
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    api = genai.Client(vertexai=True, project=settings.GCP_PROJECT_ID, location=settings.GEMINI_LOCATION,
                       credentials=credentials, http_options=types.HttpOptions(timeout=60000))
    @contextmanager
    def authenticated_client():
        yield api
    original_client, original_generate = gemini.client, gemini.generate
    gemini.client = authenticated_client
    def save():
        results = report['results']
        report['summary'] = dict(tested=len(results),
            verification_off_success=sum(r['off_status']=='completed' for r in results),
            verification_on_success=sum(r['on_status']=='completed' for r in results),
            recovered_by_disabling=sum(r['off_status']=='completed' and r['on_status']!='completed' for r in results),
            off_errors=dict(Counter(r['off_status'] for r in results if r['off_status']!='completed')),
            on_errors=dict(Counter(r['on_status'] for r in results if r['on_status']!='completed')))
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({'selected':[{'title':r['title'],'chunk_id':r['chunk_id'],
        'source':r['source_language'],'target':r['target_language'],'category':r['category']} for r in rows]},ensure_ascii=False),flush=True)
    started = time.monotonic()
    try:
        for index, row in enumerate(rows, 1):
            if time.monotonic()-started > 600:
                report['stop_reason'] = 'ten_minute_budget'; break
            result = {**row, 'source_sha256':hashlib.sha256(row['original'].encode()).hexdigest()}
            raw = []
            def capture(*a, **kw):
                value = original_generate(*a, **kw)
                raw.append(value)
                return value
            gemini.generate = capture
            settings.TRANSLATION_VERIFICATION_ENABLED = False
            tick = time.monotonic()
            try:
                result['translation'] = GeminiTranslator().translate(row['original'],row['source_language'],row['target_language'])
                result['off_status'] = 'completed'
            except Exception as exc:
                result['off_status'] = str(exc) if isinstance(exc, TranslationError) else type(exc).__name__
            result['seconds'] = round(time.monotonic()-tick, 2)
            if raw:
                result['raw_response'] = raw[0]
                gemini.generate = lambda *a, **kw:raw[0]
                settings.TRANSLATION_VERIFICATION_ENABLED = True
                try:
                    GeminiTranslator().translate(row['original'],row['source_language'],row['target_language'])
                    result['on_status'] = 'completed'
                except Exception as exc:
                    result['on_status'] = str(exc) if isinstance(exc, TranslationError) else type(exc).__name__
                    result['verification_diagnostic'] = getattr(exc, 'diagnostic', None)
            else:
                result['on_status'] = result['off_status']
            report['results'].append(result)
            save()
            print(json.dumps({'index':index,'chunk':row['chunk_id'],'title':row['title'],
                'off':result['off_status'],'on':result['on_status'],'seconds':result['seconds']},ensure_ascii=False),flush=True)
        save()
        print('SUMMARY '+json.dumps(report['summary'],ensure_ascii=False),flush=True)
    finally:
        gemini.client, gemini.generate = original_client, original_generate
        api.close()


if __name__ == '__main__':
    main()
