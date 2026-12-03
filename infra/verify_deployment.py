"""Check the candidate and promote the exact build revision on the existing service."""
import json
import hashlib
from pathlib import Path
import subprocess
import sys
import urllib.request
import urllib.error

service, region, project, revision, expected_url = sys.argv[1:6]
expected_web = Path(sys.argv[6]) if len(sys.argv) > 6 else None


def describe():
    return json.loads(subprocess.check_output([
        'gcloud', 'run', 'services', 'describe', service, '--region', region,
        '--project', project, '--format=json'], text=True))


def check_identity(state):
    if state['status']['url'] != expected_url:
        raise SystemExit('Service URL changed; refusing promotion')
    if state['status']['latestCreatedRevisionName'] != revision:
        raise SystemExit('A newer deployment exists; refusing to promote an older build')


def check_web(url):
    if expected_web is None:
        return
    # Compare bytes from the candidate with the exact tested image, including
    # its entry HTML and all assets, before it can receive production traffic.
    for file in sorted(expected_web.rglob('*')):
        if not file.is_file():
            continue
        path = '/' + file.relative_to(expected_web).as_posix()
        with urllib.request.urlopen(url + path, timeout=60) as response:
            actual = response.read()
        if hashlib.sha256(actual).digest() != hashlib.sha256(file.read_bytes()).digest():
            raise SystemExit('Deployed web asset differs from the tested image: ' + path)
    for path in ['/', '/admin/']:
        with urllib.request.urlopen(url + path, timeout=60) as response:
            if response.read() != (expected_web / 'index.html').read_bytes():
                raise SystemExit('Deployed HTML differs from the tested image: ' + path)


state = describe()
check_identity(state)
candidate = next(t['url'] for t in state['status']['traffic']
                 if t.get('tag') == 'candidate' and t.get('revisionName') == revision)
for path in ['/api/health', '/api/auth/config', '/api/auth/policies', '/admin/']:
    with urllib.request.urlopen(candidate + path, timeout=60) as response:
        body = response.read().decode()
        if path == '/admin/' and '/assets/' not in body:
            raise SystemExit('Admin route did not serve the authenticated application')
        if path == '/api/health' and json.loads(body).get('status') != 'ok':
            raise SystemExit('Candidate health check failed')
        if response.headers.get('X-Content-Type-Options') != 'nosniff' or response.headers.get('X-Frame-Options') != 'DENY':
            raise SystemExit('Candidate response protection missing')
        if 'frame-ancestors' not in response.headers.get('Content-Security-Policy', ''):
            raise SystemExit('Candidate CSP missing')
        if path == '/api/auth/policies':
            policy = json.loads(body)
            if not all(policy.get(key) for key in ['terms_version', 'privacy_version', 'policy_hash', 'zh', 'en']):
                raise SystemExit('Candidate consent policies missing')
try:
    urllib.request.urlopen(candidate + '/api/library', timeout=60)
except urllib.error.HTTPError as error:
    if error.code != 401:
        raise
else:
    raise SystemExit('Document library must require authentication')
check_web(candidate)
check_identity(describe())
subprocess.run(['gcloud', 'run', 'services', 'update-traffic', service, '--region', region,
                '--project', project, '--to-revisions', revision + '=100', '--quiet'], check=True)
state = describe()
check_identity(state)
if not any(t.get('revisionName') == revision and t.get('percent') == 100 for t in state['status']['traffic']):
    raise SystemExit('The verified revision is not serving all traffic')
check_web(expected_url)
print('Verified deployment on the unchanged service URL: ' + expected_url)
