"""정책 원문과 모델 계약을 확인하는 명시적 실행 진입점."""

import argparse
import json
import sys
from pathlib import Path

from boso_ai.llm_client import GeminiClient, LLMError, LLMSettings
from boso_ai.policy_context import prepare_policy_context


def main() -> int:
    # 리디렉션·cp1252 환경에서도 한국어 안내와 JSON을 UTF-8로 출력한다.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description="BoSo AI 정책 원문 호출 확인")
    parser.add_argument("--input", type=Path, help="reference_date/policy/previous JSON")
    parser.add_argument("--task", choices=("summary", "todos"), default="summary")
    parser.add_argument("--allow-examples", action="store_true", help="가상 자료 허용")
    parser.add_argument("--live", action="store_true", help="설정한 Gemini에 원문 전송")
    args = parser.parse_args()
    if args.input is None:
        if args.live:
            parser.error("--live에는 --input이 필요합니다.")
        parser.print_help()
        return 0
    try:
        # 별도 수집·본문 출력·출처 URL 접속 없이 기존 입력 검증을 재사용한다.
        with args.input.open("rb") as stream:
            raw = stream.read(131073)
        if len(raw) > 131072:
            raise ValueError("input too large")
        payload = json.loads(raw)
        if not isinstance(payload, dict) or set(payload) - {"reference_date", "policy", "previous"}:
            raise ValueError("invalid input object")
        context = prepare_policy_context(**payload, allow_examples=args.allow_examples)
    except (OSError, ValueError, TypeError, RecursionError):
        print("LLM_INVALID_INPUT: 정책 입력 파일과 예시 허용 여부를 확인하세요.", file=sys.stderr)
        return 1
    if not args.live:
        print("BoSo AI: 정책 입력 검증 완료. 모델은 호출하지 않았습니다 (--live 필요).")
        return 0
    try:
        result = GeminiClient(LLMSettings.from_env()).generate(
            context, task=args.task, allow_examples=args.allow_examples
        )
    except LLMError as exc:
        print(f"{exc.code}: {exc} (attempts={exc.attempts})", file=sys.stderr)
        return 1
    print(result.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
