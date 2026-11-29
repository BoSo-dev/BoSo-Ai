"""요약·행동 후보·정책 상담의 공통 Gemini REST 호출. 공개 API와 독립적이다."""

import json
import math
import os
import random
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

from pydantic import ValidationError

from boso_ai.chat_context import FALLBACK, ChatContext, ground_chat_reply, prepare_chat_context
from boso_ai.policy_context import PolicyContext, PolicyContextError, prepare_policy_context
from boso_ai.prompts import CHAT_INSTRUCTION, SUMMARY_INSTRUCTION, TODO_INSTRUCTION
from boso_ai.results import ChatReply, SummaryCandidate, TodoCandidate, validate_grounding

Task = Literal["summary", "todos", "chat"]
_MODELS = {"summary": SummaryCandidate, "todos": TodoCandidate, "chat": ChatReply}
_LIMIT = 262144
_MESSAGES = {
    "LLM_NOT_CONFIGURED": "모델 설정을 확인하세요.",
    "LLM_INVALID_INPUT": "정책 입력 또는 작업 형식을 확인하세요.",
    "LLM_AUTH_ERROR": "모델 접근 권한을 확인하세요.",
    "LLM_REQUEST_REJECTED": "모델이 호출 설정을 거부했습니다.",
    "LLM_RATE_LIMITED": "모델 호출 한도에 도달했습니다. 잠시 후 다시 시도하세요.",
    "LLM_UNAVAILABLE": "모델에 연결하지 못했습니다.",
    "LLM_TIMEOUT": "모델 호출 제한 시간을 초과했습니다.",
    "LLM_INVALID_RESPONSE": "모델 응답의 형식 또는 근거를 확인할 수 없습니다.",
    "LLM_BLOCKED": "모델이 입력 또는 응답을 차단했습니다.",
}


class LLMError(RuntimeError):
    """내부 오류만 제공한다. 키·원문·외부 오류 본문은 포함하지 않는다."""

    def __init__(self, code: str, *, attempts: int = 0):
        self.code = code
        self.attempts = attempts
        super().__init__(_MESSAGES[code])


@dataclass(frozen=True)
class LLMSettings:
    api_key: str = field(repr=False)
    model: str
    timeout_seconds: float = 10
    max_attempts: int = 3
    total_timeout_seconds: float = 35
    max_output_tokens: int = 4096

    def __post_init__(self):
        if (
            not isinstance(self.api_key, str)
            or not self.api_key
            or any(ord(char) < 33 or ord(char) > 126 for char in self.api_key)
            or not isinstance(self.model, str)
            or not re.fullmatch(r"gemini-[a-zA-Z0-9._-]{1,80}", self.model)
            or type(self.max_attempts) is not int
            or not 1 <= self.max_attempts <= 3
            or type(self.max_output_tokens) is not int
            or not 128 <= self.max_output_tokens <= 8192
        ):
            raise LLMError("LLM_NOT_CONFIGURED")
        for value, maximum in ((self.timeout_seconds, 120), (self.total_timeout_seconds, 300)):
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or not 0 < value <= maximum
            ):
                raise LLMError("LLM_NOT_CONFIGURED")

    @classmethod
    def from_env(cls) -> "LLMSettings":
        # .env는 자동 로드하지 않으며 키를 출력하거나 URL에 포함하지 않는다.
        try:
            return cls(
                api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
                model=os.environ.get("GEMINI_MODEL", "").strip(),
                timeout_seconds=float(os.environ.get("GEMINI_TIMEOUT_SECONDS", "10")),
                max_attempts=int(os.environ.get("LLM_MAX_ATTEMPTS", "3")),
                total_timeout_seconds=float(os.environ.get("LLM_TOTAL_TIMEOUT_SECONDS", "35")),
                max_output_tokens=int(os.environ.get("GEMINI_MAX_OUTPUT_TOKENS", "4096")),
            )
        except ValueError:
            raise LLMError("LLM_NOT_CONFIGURED") from None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _encode(value):
    if isinstance(value, (date, UUID)):
        return str(value)
    raise TypeError("unsupported policy value")


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _constant(value):
    raise ValueError("non-finite JSON number")


def _json(raw):
    return json.loads(raw, object_pairs_hook=_pairs, parse_constant=_constant)


def _retry_after(headers) -> float:
    value = headers.get("Retry-After", "") if headers else ""
    try:
        if value.isascii() and value.isdigit():
            return float(value)
        when = parsedate_to_datetime(value)
        if when.tzinfo is not None:
            return max(0, (when - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        pass
    return 0


def _generation_schema(task: Task):
    return _simplify_schema(_MODELS[task].model_json_schema())


def _simplify_schema(schema):
    # 제공자 제약 컴파일의 상태 폭증을 피한다. 실제 길이·범위·패턴 검사는
    # 응답 수신 후 기존 Pydantic 모델과 근거 검증에서 그대로 수행한다.
    constraints = {
        "allOf",
        "if",
        "then",
        "else",
        "oneOf",
        "title",
        "minItems",
        "maxItems",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "pattern",
        "format",
    }

    def simplify(value):
        if isinstance(value, dict):
            return {
                key: {name: simplify(schema) for name, schema in item.items()}
                if key in {"properties", "$defs"}
                else simplify(item)
                for key, item in value.items()
                if key not in constraints
            }
        if isinstance(value, list):
            return [simplify(item) for item in value]
        return value

    return simplify(schema)


def _response_json(raw: bytes):
    if len(raw) > _LIMIT:
        raise ValueError("response too large")
    data = _json(raw)
    if data.get("promptFeedback", {}).get("blockReason") not in (None, "BLOCK_REASON_UNSPECIFIED"):
        raise LLMError("LLM_BLOCKED")
    candidates = data["candidates"]
    if not isinstance(candidates, list) or len(candidates) != 1:
        raise ValueError("one candidate required")
    candidate = candidates[0]
    if candidate.get("finishReason") in ("SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "RECITATION"):
        raise LLMError("LLM_BLOCKED")
    if candidate.get("finishReason") != "STOP":
        raise ValueError("incomplete response")
    parts = candidate["content"]["parts"]
    if not isinstance(parts, list) or not parts:
        raise ValueError("missing text parts")
    chunks = []
    for part in parts:
        if part.get("thought") is True:
            continue
        if not isinstance(part.get("text"), str) or "functionCall" in part:
            raise ValueError("text required")
        chunks.append(part["text"])
    return _json("".join(chunks))


def _structured_generation_schema(schema, payload):
    """미검수 응답의 생성 문법만 좁힌다. 수신 응답·공유 검증 Schema는 수정하지 않는다."""
    generated = _simplify_schema(schema)
    definitions = generated.get("$defs", {})
    if "evidence" not in definitions:
        return generated
    from boso_ai.collected_validation import leaves, safe_url

    properties = definitions["evidence"]["properties"]
    paths = sorted(
        {
            path
            for side in ("before", "after")
            for path, value in leaves(payload.get(side))
            if isinstance(value, str) and len(path) <= 512
        }
    )
    if paths:
        properties["field_path"]["enum"] = paths
    targets = ["/summary", "/change_summary", "/additional_checks"]
    if "extraction_data" in definitions:
        targets = [
            "/target_description",
            "/eligibility",
            "/benefits",
            "/application_method",
            "/additional_checks",
        ]
        for period in ("effective_period", "application_period"):
            targets.extend([f"/{period}", f"/{period}/start_date", f"/{period}/end_date"])
        for i in range(schema["$defs"]["extraction_data"]["properties"]["actions"]["maxItems"]):
            targets.extend([f"/actions/{i}", f"/actions/{i}/due_date", f"/actions/{i}/url"])
        targets.extend(
            path
            for i in range(schema["$defs"]["extraction_data"]["properties"]["changes"]["maxItems"])
            for path in (
                f"/changes/{i}",
                f"/changes/{i}/before",
                f"/changes/{i}/after",
                f"/changes/{i}/description",
            )
        )
        urls = sorted(
            {
                value
                for _, value in leaves(payload.get("after"))
                if isinstance(value, str) and safe_url(value)
            }
        )
        definitions["action"]["properties"]["url"] = (
            {"anyOf": [{"type": "string", "enum": urls}, {"type": "null"}]}
            if urls
            else {"type": "null"}
        )
    properties["targets"]["minItems"] = 1
    properties["targets"]["items"]["enum"] = targets
    return generated


def _parse(raw: bytes, task: Task, context: PolicyContext | ChatContext):
    result = _MODELS[task].model_validate(_response_json(raw))
    if task == "chat":
        return ground_chat_reply(result, context)
    if task == "summary" and context.policy.is_example and not result.needs_review:
        # 가상 자료 여부는 모델 추론이 아닌 검증된 입력 메타데이터로 보장한다.
        result = SummaryCandidate.model_validate(
            {
                **result.model_dump(),
                "needs_review": True,
                "review_reasons": [
                    "가상 자료이므로 실제 정책에 사용하기 전 별도 검수가 필요합니다."
                ],
            }
        )
    validate_grounding(result, context)
    return result


class GeminiClient:
    def __init__(self, settings: LLMSettings):
        self.settings = settings
        self._opener = build_opener(_NoRedirect())

    def generate(
        self, context: PolicyContext | ChatContext, *, task: Task, allow_examples: bool = False
    ) -> SummaryCandidate | TodoCandidate | ChatReply:
        """공통 형식 확인용 호출. 후보는 자동 등록하거나 사용자에게 적용하지 않는다."""
        if (
            not isinstance(task, str)
            or task not in _MODELS
            or not isinstance(context, ChatContext if task == "chat" else PolicyContext)
        ):
            raise LLMError("LLM_INVALID_INPUT")
        try:
            if task == "chat":
                context = prepare_chat_context(context.model_dump())
                if not context.policies:
                    return ChatReply(answer=FALLBACK, references=[], needs_more_info=True)
                payload = context.model_dump(mode="json")
                instruction = CHAT_INSTRUCTION
            else:
                context = prepare_policy_context(**asdict(context), allow_examples=allow_examples)
                payload = asdict(context)
                instruction = SUMMARY_INSTRUCTION if task == "summary" else TODO_INSTRUCTION
            body = {
                "systemInstruction": {
                    "parts": [
                        {
                            "text": (
                                instruction
                                + f"작업: {task}. 반환 JSON의 모든 필수 필드를 지키세요."
                            )
                        }
                    ]
                },
                "contents": [
                    {
                        "role": "user",
                        "parts": [
                            {
                                "text": json.dumps(
                                    payload,
                                    ensure_ascii=False,
                                    default=_encode,
                                    allow_nan=False,
                                )
                            }
                        ],
                    }
                ],
                "generationConfig": {
                    "candidateCount": 1,
                    "maxOutputTokens": self.settings.max_output_tokens,
                    "responseMimeType": "application/json",
                    "responseJsonSchema": _generation_schema(task),
                },
            }
            encoded = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(encoded) > 131072:
                raise ValueError("input too large")
        except (PolicyContextError, TypeError, ValueError, RecursionError):
            raise LLMError("LLM_INVALID_INPUT") from None
        return self._send(encoded, lambda raw: _parse(raw, task, context))

    def generate_structured(self, *, payload, instruction, schema):
        """미검수 분석의 작업별 JSON만 생성한다. 구조·근거 검증은 호출자가 수행한다."""
        body = {
            "systemInstruction": {"parts": [{"text": instruction}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": json.dumps(payload, ensure_ascii=False, allow_nan=False)}],
                }
            ],
            "generationConfig": {
                "candidateCount": 1,
                "maxOutputTokens": self.settings.max_output_tokens,
                "responseMimeType": "application/json",
                "responseJsonSchema": _structured_generation_schema(schema, payload),
            },
        }
        encoded = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return self._send(encoded, _response_json)

    def _send(self, encoded, parse):
        endpoint = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            + self.settings.model
            + ":generateContent"
        )
        deadline = time.monotonic() + self.settings.total_timeout_seconds
        for attempt in range(1, self.settings.max_attempts + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LLMError("LLM_TIMEOUT", attempts=attempt - 1)
            request = Request(
                endpoint,
                data=encoded,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.settings.api_key,
                },
                method="POST",
            )
            retry_delay = 0
            try:
                with self._opener.open(
                    request, timeout=min(self.settings.timeout_seconds, remaining)
                ) as response:
                    raw = response.read(_LIMIT + 1)
                if time.monotonic() >= deadline:
                    raise LLMError("LLM_TIMEOUT", attempts=attempt)
                try:
                    return parse(raw)
                except LLMError as exc:
                    raise LLMError(exc.code, attempts=attempt) from None
                except (
                    ValidationError,
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                    RecursionError,
                ):
                    raise LLMError("LLM_INVALID_RESPONSE", attempts=attempt) from None
            except HTTPError as exc:
                status = exc.code
                retry_delay = _retry_after(exc.headers)
                exc.close()
                if status in (401, 403):
                    raise LLMError("LLM_AUTH_ERROR", attempts=attempt) from None
                if status not in (429, 500, 502, 503, 504):
                    raise LLMError("LLM_REQUEST_REJECTED", attempts=attempt) from None
                code = "LLM_RATE_LIMITED" if status == 429 else "LLM_UNAVAILABLE"
            except TimeoutError:
                code = "LLM_TIMEOUT"
            except URLError as exc:
                code = "LLM_TIMEOUT" if isinstance(exc.reason, TimeoutError) else "LLM_UNAVAILABLE"
            except (OSError, HTTPException):
                code = "LLM_UNAVAILABLE"
            if attempt == self.settings.max_attempts:
                raise LLMError(code, attempts=attempt) from None
            delay = max(retry_delay, 0.5 * 2 ** (attempt - 1) + random.uniform(0, 0.25))
            if delay >= deadline - time.monotonic():
                raise LLMError(code, attempts=attempt) from None
            time.sleep(delay)
        raise AssertionError("unreachable")
