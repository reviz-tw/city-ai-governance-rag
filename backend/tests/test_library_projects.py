import pytest
from fastapi import HTTPException
from app.api.workspace import change_project, ProjectChange
from app.services import documents
from app.services.auth import User, current_user
from app.services.library_projects import project_for


@pytest.mark.parametrize('title,meta,expected', [
    ('北市府人事處訪談', {}, '臺北市 · 人事數位助理'),
    ('個案二_AI號誌控制', {'city':'桃園市'}, '桃園市 · AI 交通號誌'),
    ('11508焦點數據.pdf', {'source_path':'台中市/陳情整合平台的參考資料'}, '臺中市 · 陳情整合平台與 1999'),
    ('高雄市應用說明：燈塔計畫、AI智慧客服、1999', {}, '高雄市 · 共用資料'),
    ('高雄市1999話務', {'project':''}, ''),
    ('臺北市1999', {'project':'自訂'}, '自訂'),
    ('手冊', {}, ''),
])
def test_catalogue_project(title, meta, expected):
    assert project_for(title, meta) == expected


def test_move_preserves_source_and_prevents_stale_changes(source):
    key = source['id']
    before = documents.get(key)
    request = ProjectChange(previous='', project='  新專案 ')
    assert change_project(key, request) == {'project':'新專案'}
    assert documents.list_documents()[0]['project'] == '新專案'
    after = documents.get(key)
    assert after.metadata_json == {**before.metadata_json, 'project':'新專案'}
    assert (before.draft_revision, before.draft, before.index_status) == (after.draft_revision, after.draft, after.index_status)
    with pytest.raises(HTTPException) as exc:
        change_project(key, request)
    assert exc.value.status_code == 409
    token = current_user.set(User('other','reader@example.test'))
    try:
        with pytest.raises(HTTPException) as exc:
            change_project(key, ProjectChange(previous='新專案', project=''))
        assert exc.value.status_code == 404
    finally:
        current_user.reset(token)
