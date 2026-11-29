"""미검수 원본 분석. 서버 계약 969a305를 따르며 저장·승인·재시도하지 않는다."""

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Literal

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError as SchemaError
from pydantic import model_validator

from boso_ai.collected_context import (
    HASHES,
    SOURCE_URL,
    CollectedInputError,
    hash_string,
    prepare_collected_policy,
    uuid_string,
)
from boso_ai.collected_validation import (
    OUTPUT_VALIDATOR,
    leaves,
    task_schema,
    validate_evidence,
)
from boso_ai.llm_client import GeminiClient, LLMError
from boso_ai.prompts import (
    COLLECTED_EXTRACTION_INSTRUCTION as EXTRACTION_INSTRUCTION,
)
from boso_ai.prompts import (
    COLLECTED_SUMMARY_INSTRUCTION as SUMMARY_INSTRUCTION,
)
from boso_ai.results import CandidateModel

PROMPT_VERSION = "collected-policy-v1"
MESSAGES = {
    "AI_INVALID_INPUT": "분석 입력 계약을 확인하세요.",
    "AI_INPUT_TOO_LARGE": "분석 입력 크기 제한을 초과했습니다.",
    "AI_NOT_CONFIGURED": "모델 설정을 확인하세요.",
    "AI_PROVIDER_AUTH_ERROR": "모델 접근 권한을 확인하세요.",
    "AI_PROVIDER_REQUEST_REJECTED": "모델 호출 설정을 확인하세요.",
    "AI_PROVIDER_RATE_LIMITED": "모델 호출 한도에 도달했습니다.",
    "AI_PROVIDER_TIMEOUT": "모델 호출 제한 시간을 초과했습니다.",
    "AI_PROVIDER_UNAVAILABLE": "모델에 연결하지 못했습니다.",
    "AI_PROVIDER_BLOCKED": "모델의 안전 정책으로 분석을 완료하지 못했습니다.",
    "AI_RESPONSE_INVALID": "분석 응답 형식을 확인할 수 없습니다.",
    "AI_EVIDENCE_INVALID": "분석 결과의 근거를 확인할 수 없습니다.",
    "AI_INTERNAL_ERROR": "분석을 완료하지 못했습니다.",
}
LLM_CODES = {
    "LLM_NOT_CONFIGURED": "AI_NOT_CONFIGURED",
    "LLM_AUTH_ERROR": "AI_PROVIDER_AUTH_ERROR",
    "LLM_REQUEST_REJECTED": "AI_PROVIDER_REQUEST_REJECTED",
    "LLM_RATE_LIMITED": "AI_PROVIDER_RATE_LIMITED",
    "LLM_TIMEOUT": "AI_PROVIDER_TIMEOUT",
    "LLM_UNAVAILABLE": "AI_PROVIDER_UNAVAILABLE",
    "LLM_BLOCKED": "AI_PROVIDER_BLOCKED",
    "LLM_INVALID_RESPONSE": "AI_RESPONSE_INVALID",
}


class CollectedPolicyAnalysis(CandidateModel):
    contract_version: Literal[1]
    candidate_id: str | None
    normalization_version: Literal[1] | None
    input_hashes: dict
    status: Literal["success", "partial", "failed"]
    model: str | None
    prompt_version: str | None
    needs_review: Literal[True]
    summary: dict
    extraction: dict
    error: dict | None

    @model_validator(mode="after")
    def shared_schema(self):
        if not OUTPUT_VALIDATOR.is_valid(self.model_dump(mode="json")):
            raise ValueError("analysis output violates shared contract")
        return self


def error_value(code):
    return {
        "code": code,
        "message": MESSAGES[code],
        "retryable": code
        in {
            "AI_PROVIDER_RATE_LIMITED",
            "AI_PROVIDER_TIMEOUT",
            "AI_PROVIDER_UNAVAILABLE",
        },
    }


def task_result(status="not_run", data=None, evidence=None, code=None):
    return {
        "status": status,
        "data": data,
        "evidence": evidence or [],
        "error": error_value(code) if code else None,
    }


def _run_task(client, item, task, prompt_version):
    try:
        schema = task_schema(task)
        response = client.generate_structured(
            payload={
                **{
                    key: deepcopy(item[key])
                    for key in ("before", "after", "status", "collected_on")
                },
                "source_paths": {
                    side: [
                        path
                        for path, value in leaves(item[side])
                        if isinstance(value, str) and len(path) <= 512
                    ]
                    for side in ("before", "after")
                },
            },
            instruction=SUMMARY_INSTRUCTION if task == "summary" else EXTRACTION_INSTRUCTION,
            schema=schema,
        )
        try:
            Draft202012Validator(schema, format_checker=FormatChecker()).validate(response)
        except SchemaError:
            return task_result("failed", code="AI_RESPONSE_INVALID")
        try:
            validate_evidence(task, response, item)
        except (ValueError, TypeError, KeyError, IndexError):
            return task_result("failed", code="AI_EVIDENCE_INVALID")
        return task_result(
            "success",
            response["data"],
            [{**e, "source_key": "gov24", "source_url": SOURCE_URL} for e in response["evidence"]],
        )
    except LLMError as exc:
        code = LLM_CODES.get(exc.code, "AI_INTERNAL_ERROR")
        if code == "AI_NOT_CONFIGURED":
            code = "AI_INTERNAL_ERROR"  # 유효한 공통 설정 확인 후의 작업 구성 오류
        return task_result("failed", code=code)
    except Exception:
        return task_result("failed", code="AI_INTERNAL_ERROR")


def analyze_collected_policy(
    *,
    client: GeminiClient,
    packet: Mapping,
    candidate_id: str,
    prompt_version: str = PROMPT_VERSION,
) -> CollectedPolicyAnalysis:
    """서버 envelope에서 후보 하나를 선택한다. 두 작업은 독립 실행하며 재시도하지 않는다."""
    item = None
    hashes = dict.fromkeys(HASHES)
    # 잘못된 입력에서도 읽을 수 있는 식별자만 안전하게 보존한다.
    try:
        for row in packet.get("items", []):
            if isinstance(row, Mapping) and row.get("candidate_id") == candidate_id:
                hashes = {
                    key: row.get(key) if hash_string(row.get(key)) else None for key in HASHES
                }
                break
    except (AttributeError, TypeError):
        pass
    try:
        configured_model = client.settings.model
        if not isinstance(configured_model, str) or not re.fullmatch(
            r"gemini-[a-zA-Z0-9._-]{1,80}", configured_model
        ):
            configured_model = None
    except Exception:
        configured_model = None
    metadata = {
        "contract_version": 1,
        "candidate_id": candidate_id if uuid_string(candidate_id) else None,
        "normalization_version": 1
        if isinstance(packet, Mapping)
        and type(packet.get("normalization_version")) is int
        and packet.get("normalization_version") == 1
        else None,
        "input_hashes": hashes,
        "model": configured_model,
        "prompt_version": prompt_version
        if isinstance(prompt_version, str)
        and 0 < len(prompt_version) <= 100
        and prompt_version.strip()
        else None,
        "needs_review": True,
    }
    try:
        item = prepare_collected_policy(packet, candidate_id, prompt_version)
    except CollectedInputError as exc:
        return CollectedPolicyAnalysis(
            **metadata,
            status="failed",
            error=error_value(exc.code),
            summary=task_result(),
            extraction=task_result(),
        )
    metadata.update(
        candidate_id=item["candidate_id"],
        normalization_version=1,
        input_hashes={key: item[key] for key in HASHES},
    )
    try:
        settings = client.settings
        if settings.max_attempts != 1:
            raise LLMError("LLM_NOT_CONFIGURED")
        settings.__post_init__()
        metadata["model"] = settings.model
    except Exception:
        return CollectedPolicyAnalysis(
            **metadata,
            status="failed",
            error=error_value("AI_NOT_CONFIGURED"),
            summary=task_result(),
            extraction=task_result(),
        )
    summary = _run_task(client, item, "summary", prompt_version)
    extraction = _run_task(client, item, "extraction", prompt_version)
    count = sum(task["status"] == "success" for task in (summary, extraction))
    return CollectedPolicyAnalysis(
        **metadata,
        status={2: "success", 1: "partial", 0: "failed"}[count],
        summary=summary,
        extraction=extraction,
        error=None,
    )
