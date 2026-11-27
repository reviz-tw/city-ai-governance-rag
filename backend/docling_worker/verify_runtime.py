"""Build-time OCR inventory; also rejects stale batch base images."""
import argparse
import hashlib
import json
import os
import subprocess
from importlib.metadata import distributions, version
from pathlib import Path

from .quality import OCR_LANGUAGES, OCR_POLICY


def inventory():
    installed = {d.metadata['Name'].lower().replace('_', '-') for d in distributions()}
    forbidden = installed & {'docling', 'rapidocr', 'rapidocr-onnxruntime', 'paddleocr', 'paddlepaddle', 'paddlepaddle-gpu'}
    if forbidden:
        raise RuntimeError('Forbidden OCR dependency/base image: ' + ', '.join(sorted(forbidden)))
    engine = subprocess.check_output(['tesseract', '--version'], text=True).splitlines()[0]
    languages = set(subprocess.check_output(['tesseract', '--list-langs'], text=True).splitlines())
    if not set(OCR_LANGUAGES) <= languages:
        raise RuntimeError('Missing required Tesseract language models')
    packages = ['tesseract-ocr', *('tesseract-ocr-' + lang.replace('_', '-') for lang in OCR_LANGUAGES)]
    package_versions = subprocess.check_output(
        ['dpkg-query', '-W', '-f=${Package}=${Version}\n', *packages], text=True).splitlines()
    models = []
    for package in packages[1:]:
        paths = subprocess.check_output(['dpkg-query', '-L', package], text=True).splitlines()
        files = [Path(p) for p in paths if p.endswith('.traineddata')]
        if not files:
            raise RuntimeError('No model files in ' + package)
        for path in files:
            models.append({'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    artifacts = Path(os.environ.get('DOCLING_ARTIFACTS_PATH', '/opt/docling/models'))
    if any('rapidocr' in str(p).lower() or 'paddle' in str(p).lower() for p in artifacts.rglob('*')):
        raise RuntimeError('Forbidden OCR model artifacts in base image')
    return {'ocr_policy': OCR_POLICY, 'engine': engine, 'languages': list(OCR_LANGUAGES),
            'docling_slim': version('docling-slim'), 'os_packages': package_versions,
            'traineddata': models, 'upstream': 'https://github.com/tesseract-ocr/tessdata_fast'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--manifest', type=Path)
    args = parser.parse_args()
    result = inventory()
    if args.manifest:
        args.manifest.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))
