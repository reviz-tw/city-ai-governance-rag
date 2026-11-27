import hashlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.services import docling_pipeline
from docling_worker import execution, verify_runtime
from docling_worker.quality import OCR_POLICY


@pytest.mark.parametrize('policy', [None, 'rapidocr-scan-fullpage-preserve-v1', OCR_POLICY])
def test_parser_bridge_rejects_old_pdf_worker(monkeypatch, policy):
    monkeypatch.setattr(settings, 'DOCLING_PYTHON', '/isolated/python')
    monkeypatch.delenv('DOCLING_PERSISTENT', raising=False)
    result = dict(original_hash=hashlib.sha256(b'Policy').hexdigest(), schema_version=1,
                  ocr_policy=policy, blocks=[dict(id='b', text='Policy', page=1, kind='paragraph')],
                  chunks=[dict(id='c', order=0, content='Policy', refs=[dict(block_id='b', start=0, end=6, page=1)])])
    async def convert(*args, **kwargs):
        return result
    monkeypatch.setattr(execution, 'run_conversion', convert)
    if policy == OCR_POLICY:
        assert docling_pipeline.parse(b'Policy', 'scan.pdf') == result
    else:
        with pytest.raises(HTTPException, match='obsolete'):
            docling_pipeline.parse(b'Policy', 'scan.pdf')


@pytest.mark.parametrize('package', ['docling', 'rapidocr', 'rapidocr_onnxruntime', 'paddleocr', 'paddlepaddle'])
def test_stale_worker_base_rejected_before_ocr(monkeypatch, package):
    monkeypatch.setattr(verify_runtime, 'distributions', lambda: [SimpleNamespace(metadata={'Name': package})])
    with pytest.raises(RuntimeError, match='Forbidden OCR'):
        verify_runtime.inventory()
