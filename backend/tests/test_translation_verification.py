from unittest.mock import Mock

import pytest
from app.core.config import Settings, settings
from app.services import translations as tr
from app.translation_worker import process_one
from test_translations import publish


def test_verification_defaults_off_and_can_be_enabled_by_environment(monkeypatch):
    monkeypatch.delenv('TRANSLATION_VERIFICATION_ENABLED', raising=False)
    assert Settings(_env_file=None).TRANSLATION_VERIFICATION_ENABLED is False
    monkeypatch.setenv('TRANSLATION_VERIFICATION_ENABLED', 'true')
    assert Settings(_env_file=None).TRANSLATION_VERIFICATION_ENABLED is True
    monkeypatch.setenv('TRANSLATION_VERIFICATION_ENABLED', 'false')
    assert Settings(_env_file=None).TRANSLATION_VERIFICATION_ENABLED is False


@pytest.mark.parametrize('original,translated,reason', [
    ('20 cases', '25 件', 'numbers_mismatch'),
    ('See https://example.test/a', 'See https://example.test/b', 'links_mismatch'),
    ('name\tvalue\nA\t20', '名前\t値\nA 20', 'table_structure_mismatch'),
])
def test_shared_validator_only_compares_content_when_enabled(monkeypatch, original, translated, reason):
    monkeypatch.setattr(settings, 'TRANSLATION_VERIFICATION_ENABLED', False)
    assert tr.validate_translation(original, translated) == translated
    monkeypatch.setattr(settings, 'TRANSLATION_VERIFICATION_ENABLED', True)
    with pytest.raises(tr.TranslationError, match=reason):
        tr.validate_translation(original, translated)


@pytest.mark.parametrize('enabled', [False, True])
def test_empty_output_is_always_rejected(monkeypatch, enabled):
    monkeypatch.setattr(settings, 'TRANSLATION_VERIFICATION_ENABLED', enabled)
    with pytest.raises(tr.TranslationError, match='empty_output'):
        tr.validate_translation('20 cases', ' \n\t')


def test_switching_verification_separates_results_and_exhausted_failures(source, monkeypatch):
    monkeypatch.setattr(settings, 'TRANSLATION_MAX_ATTEMPTS', 1)
    monkeypatch.setattr(settings, 'TRANSLATION_VERIFICATION_ENABLED', False)
    publish(source, contents='20 cases')
    tr.read(source['id'], 'ja', enqueue=True)
    translator = Mock()
    translator.translate.return_value = '25 件'
    assert process_one(translator, source['id'], 'ja')
    unchecked = tr.read(source['id'], 'ja')
    assert unchecked['complete'] and not unchecked['verification_enabled']

    monkeypatch.setattr(settings, 'TRANSLATION_VERIFICATION_ENABLED', True)
    assert tr.read(source['id'], 'ja')['chunks'][0]['status'] == 'missing'
    tr.read(source['id'], 'ja', enqueue=True)
    assert process_one(translator, source['id'], 'ja')
    checked = tr.read(source['id'], 'ja')
    assert checked['chunks'][0]['status'] == 'failed'
    assert checked['chunks'][0]['error'] == 'numbers_mismatch'
    assert checked['rules_version'] != unchecked['rules_version']

    # Disabling verification does not leave readers stuck on an old strict failure.
    monkeypatch.setattr(settings, 'TRANSLATION_VERIFICATION_ENABLED', False)
    assert tr.read(source['id'], 'ja', enqueue=True) == unchecked
    assert translator.translate.call_count == 2
