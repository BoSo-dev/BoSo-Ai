"""미검수 분석 계약의 합성 사례 평가. --live 명시 전에는 외부 호출하지 않는다."""

import argparse
import hashlib
import json
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from boso_ai.backend import analyze_collected_policy
from boso_ai.collected_analysis import PROMPT_VERSION
from boso_ai.collected_context import prepare_collected_policy
from boso_ai.collected_validation import EvidenceError, validate_evidence
from boso_ai.llm_client import GeminiClient, LLMError, LLMSettings

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/policy-ai-analysis-v1.examples.json"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument(
        "--case",
        action="append",
        choices=[
            "new_policy",
            "changed_policy",
            "insufficient_information",
        ],
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("기존 증빙 파일을 덮어쓰지 않습니다. 새 경로를 지정하세요.")
    examples = json.loads(FIXTURE.read_text(encoding="utf-8"))["examples"]
    selected = [
        e
        for e in examples
        if e["name"]
        in (
            args.case
            or [
                "new_policy",
                "changed_policy",
                "insufficient_information",
            ]
        )
    ]
    for case in selected:
        prepare_collected_policy(case["input"], case["output"]["candidate_id"], PROMPT_VERSION)
    try:
        client = (
            GeminiClient(replace(LLMSettings.from_env(), max_attempts=1)) if args.live else None
        )
    except LLMError as exc:
        print(exc.code)
        return 1
    revision = subprocess.run(
        ["git", "-c", f"safe.directory={ROOT.as_posix()}", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    report = {
        "mode": "live" if args.live else "dry_run",
        "data_kind": "synthetic_contract_examples",
        "created_at": datetime.now(UTC).isoformat(),
        "contract_commit": "969a305ccbb045afd311f966ddddec386fb1f807",
        "base_commit": revision.stdout.strip() if revision.returncode == 0 else None,
        "working_tree": "includes_uncommitted_implementation",
        "source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT / "src/boso_ai").glob("*.py"))
        },
        "model": client.settings.model if client else None,
        "settings": {
            "max_attempts": client.settings.max_attempts,
            "max_output_tokens": client.settings.max_output_tokens,
            "timeout_seconds": client.settings.timeout_seconds,
            "total_timeout_seconds": client.settings.total_timeout_seconds,
        }
        if client
        else None,
        "prompt_version": PROMPT_VERSION,
        "cases": [],
    }
    for example in selected:
        entry = {
            "name": example["name"],
            "input": example["input"],
            "expected": example["output"],
            "manual_review": "pending",
            "actual": None,
        }
        if client:
            responses = []
            generate = client.generate_structured

            def record_response(_generate=generate, _responses=responses, **kwargs):
                response = _generate(**kwargs)
                _responses.append(response)
                return response

            client.generate_structured = record_response
            result = analyze_collected_policy(
                client=client,
                packet=example["input"],
                candidate_id=example["output"]["candidate_id"],
            )
            client.generate_structured = generate
            entry["model_responses"] = responses
            entry["evidence_diagnostics"] = []
            if len(responses) == 2:
                item = prepare_collected_policy(
                    example["input"], example["output"]["candidate_id"], PROMPT_VERSION
                )
                for task, response in zip(("summary", "extraction"), responses, strict=True):
                    try:
                        validate_evidence(task, response, item)
                        detail = "passed"
                    except (ValueError, TypeError, KeyError, IndexError) as exc:
                        detail = str(exc) if isinstance(exc, EvidenceError) else type(exc).__name__
                    entry["evidence_diagnostics"].append({"task": task, "check": detail})
            entry["actual"] = result.model_dump(mode="json")
            print(
                json.dumps(
                    {
                        "case": entry["name"],
                        "status": result.status,
                        "summary": result.summary["status"],
                        "extraction": result.extraction["status"],
                    }
                ),
                flush=True,
            )
        report["cases"].append(entry)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    return int(any(e["actual"] and e["actual"]["status"] != "success" for e in report["cases"]))


if __name__ == "__main__":
    raise SystemExit(main())
