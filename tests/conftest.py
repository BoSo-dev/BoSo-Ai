"""기본 테스트에서 실제 urllib 전송을 금지한다. 모델 응답은 통신 대역을 사용한다."""

from urllib.request import OpenerDirector

import pytest


@pytest.fixture(autouse=True)
def block_real_http(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("실제 HTTP 호출은 기본 pytest에서 허용하지 않습니다.")

    monkeypatch.setattr(OpenerDirector, "open", blocked)
