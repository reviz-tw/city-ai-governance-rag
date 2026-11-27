"""Prevent a newly built backend from inheriting an obsolete OCR runtime."""
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]


def test_batch_and_http_worker_use_parser_built_from_same_checkout():
    pipeline = yaml.safe_load((ROOT / 'infra/cloudbuild.yaml').read_text())
    steps = pipeline['steps']
    built_images = {}
    pushed_images = set()
    batch_base = None
    http_image = None
    for step in steps:
        args = step.get('args', [])
        if step['name'] == 'gcr.io/cloud-builders/docker' and args[0] == 'build':
            dockerfile = args[args.index('-f') + 1]
            if dockerfile.endswith('Dockerfile.batch'):
                batch_base = next(arg.split('DOCLING_IMAGE=', 1)[1] for arg in args
                                  if arg.startswith('--build-arg=DOCLING_IMAGE='))
                assert built_images.get(batch_base) == 'backend/docling_worker/Dockerfile'
                assert '${BUILD_ID}' in batch_base
                assert batch_base in pushed_images
            for index, arg in enumerate(args[:-1]):
                if arg == '-t':
                    built_images[args[index + 1]] = dockerfile
        elif step['name'] == 'gcr.io/cloud-builders/docker' and args[0] == 'push':
            if '--all-tags' not in args:
                pushed_images.add(args[1])
        elif args[:3] == ['run', 'services', 'update']:
            http_image = next(arg.removeprefix('--image=') for arg in args if arg.startswith('--image='))
            assert http_image in pushed_images
    assert batch_base is not None
    assert http_image == batch_base


def test_both_images_keep_ocr_safety_gate_and_worker_runs_real_smoke_test():
    worker = (ROOT / 'backend/docling_worker/Dockerfile').read_text()
    batch = (ROOT / 'backend/docling_worker/Dockerfile.batch').read_text()
    assert 'RUN pip check' in worker
    assert 'RUN python -m docling_worker.verify_runtime' in worker
    assert 'RUN python -m docling_worker.smoke_test' in worker
    assert 'RUN /usr/local/bin/python -m docling_worker.verify_runtime' in batch
