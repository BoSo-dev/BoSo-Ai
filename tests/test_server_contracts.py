"""BOSO_SERVER_ROOT를 명시한 경우에만 실제 형제 서버 코드로 수행하는 로컬 계약 검증."""

import importlib
import io
import json
import os
import runpy
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from uuid import uuid4

import pytest
from test_backend import envelope
from test_backend import transport as _transport

from boso_ai.backend import analyze_policy
from boso_ai.llm_client import GeminiClient, LLMSettings

transport = _transport


@pytest.fixture
def server(monkeypatch):
    configured = os.environ.get("BOSO_SERVER_ROOT")
    if not configured:
        pytest.skip("BOSO_SERVER_ROOT 미설정: 실제 서버 계약 검증은 별도 실행")
    root = Path(configured).resolve()
    if not (root / "app/modules/chat/client.py").is_file():
        pytest.fail("BOSO_SERVER_ROOT의 서버 소스를 확인하세요.")
    # 형제 서버에는 pyc도 쓰지 않는다. 서버 의존성은 실행 환경에 설치되어 있어야 한다.
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.syspath_prepend(str(root))
    app = importlib.import_module("app")
    if Path(app.__file__).resolve().parent != root / "app":
        pytest.fail("다른 app 패키지가 로드되어 서버 계약을 확인할 수 없습니다.")
    modules = {
        "db": "app.core.db",
        "models": "app.models",
        "errors": "app.core.errors",
        "policies": "app.modules.policies.service",
        "policy_schema": "app.modules.policies.schemas",
        "todos": "app.modules.todos.service",
        "chat": "app.modules.chat.service",
        "chat_client": "app.modules.chat.client",
        "chat_schema": "app.modules.chat.schemas",
        "chat_config": "app.modules.chat.config",
        "orm": "sqlalchemy.orm",
        "sql": "sqlalchemy",
    }
    loaded = {key: importlib.import_module(name) for key, name in modules.items()}
    review = Path(__file__).resolve().parents[1] / "integration/server_chat_client.py"
    loaded["generate"] = runpy.run_path(str(review))["generate"]
    return SimpleNamespace(root=root, **loaded)


@pytest.fixture
def graph(server, tmp_path, monkeypatch):
    today = date(2026, 11, 29)
    monkeypatch.setattr(server.chat, "today_kst", lambda: today)
    monkeypatch.setattr(server.todos, "today_kst", lambda: today)
    monkeypatch.setattr(server.policies, "today_kst", lambda: today)
    monkeypatch.setattr(server.chat, "limiter", server.chat.ChatLimiter())
    engine = server.db.make_engine(f"sqlite:///{tmp_path / 'integration.db'}")
    server.db.Base.metadata.create_all(engine)
    # 실제 서버의 기존 테스트처럼 가상 문서를 비예시 스키마 형태로 검증한다.
    # 임시 SQLite만 사용하며 공식 자료 검수나 운영 등록을 의미하지 않는다.
    item = json.loads((server.root / "examples/policies.example.json").read_text(encoding="utf-8"))[
        "policies"
    ][0]
    item.update(
        is_example=False,
        version=1,
        lifecycle="active",
        effective_from="2026-11-01",
        reviewed_on="2026-11-29",
        reviewed_by="테스트 검수 담당",
        content="[가상 테스트] 안내 확인은 2026-12-31까지입니다.",
    )
    for source in item["sources"]:
        source.update(kind="official_page", checked_on="2026-11-29")
    item["actions"][0]["due_date"] = "2026-12-31"
    item["actions"][0]["url"] = item["sources"][0]["url"]
    item["eligibility"] = {
        "age_min": 19,
        "age_max": 150,
        "region_codes": ["seoul"],
        "transport_cards": [],
        "transport_modes": [],
        "additional_requirements": [],
        "requires_confirmation": False,
    }
    settings = server.chat_config.ChatSettings(
        _env_file=None,
        gemini_api_key="integration-test-secret",
        gemini_model="gemini-test",
        gemini_max_output_tokens=128,
    )
    monkeypatch.setattr(server.chat, "get_chat_settings", lambda: settings)
    monkeypatch.setattr(server.chat_client, "generate", server.generate)
    try:
        with server.orm.Session(engine) as db, db.begin():
            user = server.models.User(
                email="integration@example.invalid", password_hash="test-only"
            )
            db.add(user)
            db.flush()
            owner = user.id
            db.add(
                server.models.UserProfile(
                    user_id=owner, birth_date=date(2000, 1, 1), region_code="seoul"
                )
            )
            batch = server.policy_schema.PolicyImportFile.model_validate(
                {"schema_version": 1, "policies": [item]}
            )
            server.policies.import_policies(db, batch)
            db.flush()
            policy_id = db.scalar(server.sql.select(server.models.Policy.id))
            server.todos.synchronize(db, owner, reference_date=today)
            todo_id = db.scalar(server.sql.select(server.models.UserTodo.id))
            conversation = server.chat.create_conversation(
                db, owner, server.chat_schema.ConversationCreate()
            )
            conversation_id = conversation.id
        yield SimpleNamespace(
            engine=engine,
            owner=owner,
            policy_id=policy_id,
            todo_id=todo_id,
            conversation_id=conversation_id,
            today=today,
            item=item,
            settings=settings,
        )
    finally:
        engine.dispose()


def test_actual_snapshot_analysis_and_reviewed_import_preserve_todo_identity(
    server, graph, transport
):
    with server.orm.Session(graph.engine) as db:
        snapshot = server.policies.get_policy_context(db, graph.policy_id, graph.today)
    source = snapshot.sources[0]
    summary = {
        "summary": "가상 테스트 안내를 확인하세요.",
        "change_summary": None,
        "source_keys": [source.source_key],
        "needs_review": True,
        "review_reasons": ["가상 테스트이므로 등록 전에 검수해야 합니다."],
    }
    actions = [action.model_dump(mode="json", exclude={"id"}) for action in snapshot.actions]
    todos = {
        "eligibility": snapshot.eligibility.model_dump(),
        "actions": actions,
        "evidence": [
            {
                "action_key": action["action_key"],
                "source_key": source.source_key,
                "quote": snapshot.content,
            }
            for action in actions
        ],
        "needs_review": True,
        "review_reasons": ["테스트 후보 검수 필요"],
    }
    requests = transport([envelope(summary), envelope(todos)])
    result = analyze_policy(
        client=GeminiClient(LLMSettings(api_key="test", model="gemini-test")),
        reference_date=graph.today,
        policy=snapshot.model_dump(),
    )
    assert result.context.policy.version_id == snapshot.version_id
    assert result.context.policy.sources[0].url == source.url
    assert result.todos.actions[0].due_date == "2026-12-31"
    # 사람 검수 후 허용 필드만 옮기는 시험. 이 변환은 운영 자동 등록 함수가 아니다.
    reviewed = snapshot.model_dump(
        mode="json", include=set(server.policy_schema.PolicyVersionInput.model_fields)
    )
    reviewed.update(
        version=2,
        summary=result.summary.summary,
        change_summary="검수한 가상 테스트 새 버전입니다.",
        eligibility=result.todos.eligibility.model_dump(),
        actions=[action.model_dump() for action in result.todos.actions],
    )
    batch = server.policy_schema.PolicyImportFile.model_validate(
        {"schema_version": 1, "policies": [reviewed]}
    )
    with server.orm.Session(graph.engine) as db, db.begin():
        server.policies.import_policies(db, batch)
        server.todos.synchronize(db, graph.owner, reference_date=graph.today)
        rows = server.todos.list_todos(db, graph.owner, "all")
        assert rows.total == 1
        assert rows.items[0].id == graph.todo_id
        assert rows.items[0].due_date == date(2026, 12, 31)
    assert len(requests) == 2


@pytest.fixture
def http_api(server, graph, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", str(graph.engine.url))
    monkeypatch.setenv("MIGRATION_DATABASE_URL", str(graph.engine.url))
    monkeypatch.setenv("AUTH_JWT_KEY", "test-only-jwt-" + "a" * 48)
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-only-csrf-" + "b" * 48)
    config = importlib.import_module("app.core.config")
    config.get_settings.cache_clear()
    application = importlib.import_module("app.main").create_app()

    def database():
        with server.orm.Session(graph.engine) as db, db.begin():
            yield db

    auth = importlib.import_module("app.modules.auth.dependencies")
    application.dependency_overrides[server.db.get_db] = database
    # 실제 JWT 발급 검증은 서버 테스트 책임. 인증된 사용자 의존성만 주입한다.
    application.dependency_overrides[auth.current_user] = lambda: SimpleNamespace(id=graph.owner)
    try:
        with importlib.import_module("fastapi.testclient").TestClient(application) as client:
            yield client
    finally:
        config.get_settings.cache_clear()


def test_actual_http_chat_history_duplicate_id_and_provider_rollback(
    server, graph, http_api, transport
):
    def answer(request):
        sent = json.loads(json.loads(request.data)["contents"][0]["parts"][0]["text"])
        policy = sent["policies"][0]
        assert str(graph.owner) not in json.dumps(sent)
        assert "birth_date" not in json.dumps(sent)
        return envelope(
            {
                "answer": "가상 테스트 정책 안내입니다.",
                "references": [
                    {"version_id": policy["version_id"], "source_key": policy["source_keys"][0]}
                ],
                "needs_more_info": False,
            }
        )

    failure = HTTPError("https://provider.invalid", 503, "secret", {}, io.BytesIO(b"secret"))
    requests = transport([answer, answer, failure])
    url = f"/api/v1/chat/conversations/{graph.conversation_id}/messages"
    body = {
        "request_id": str(uuid4()),
        "question": "가상 정책 알려주세요.",
        "policy_ids": [str(graph.policy_id)],
    }
    first = http_api.post(url, json=body)
    assert first.status_code == 201, first.text
    assert first.json()["external_used"]
    assert first.json()["related_todos"][0]["id"] == str(graph.todo_id)
    assert first.json()["sources"][0]["url"] == graph.item["sources"][0]["url"]
    repeated = http_api.post(url, json=body)
    assert repeated.json()["id"] == first.json()["id"]
    assert len(requests) == 1
    second = http_api.post(
        url, json={**body, "request_id": str(uuid4()), "question": "절차도 알려주세요."}
    )
    assert second.status_code == 201
    sent = json.loads(json.loads(requests[1][0].data)["contents"][0]["parts"][0]["text"])
    assert sent["conversation"] == [
        {"question": body["question"], "answer": first.json()["answer"]}
    ]
    failed = http_api.post(url, json={**body, "request_id": str(uuid4())})
    assert failed.status_code == 503
    assert failed.json()["code"] == "CHAT_PROVIDER_UNAVAILABLE"
    assert set(failed.json()) == {"code", "message", "details", "request_id"}
    assert "secret" not in failed.text
    assert len(http_api.get(url).json()["items"]) == 2
