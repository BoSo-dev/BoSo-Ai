"""공유 Gov24 raw를 보존한 평가용 계약 봉투 생성. DB/검수 초안은 사용하지 않는다."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from boso_ai.collected_context import business_payload, digest, prepare_collected_policy

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT.parent / "BoSo-server/data/policies/raw/policy-candidates-20261129.json"
source = json.loads(SOURCE.read_text(encoding="utf-8"))
template = json.loads(
    (ROOT / "evidence/collected-policy-quality/dataset.json").read_text(encoding="utf-8")
)["cases"][0]["packet"]
criteria = {
    "161300000104": {
        "age_min": 19,
        "benefits_contains": ["20%", "30%", "53%"],
        "all_due_null": True,
        "effective_dates_null": True,
    },
    "339000000104": {"age_min": None, "checks_required": True, "all_due_null": True},
    "401000000512": {
        "age_min": 65,
        "regions": ["gyeonggi"],
        "action_kinds": ["application"],
        "all_due_null": True,
    },
    "626000000651": {"age_min": 6, "age_max": 12, "regions": [], "all_due_null": True},
    "641000000139": {
        "age_min": 6,
        "age_max": 18,
        "regions": ["gyeonggi"],
        "action_kinds": ["application"],
        "all_due_null": True,
        "effective_dates_null": True,
    },
    "650000000301": {
        "benefits_contains": ["항공료", "도선료"],
        "action_kinds": ["application"],
        "all_due_null": True,
        "checks_required": True,
    },
}
cases = []
for candidate in source["candidates"]:
    external_id = candidate["external_id"]
    if external_id not in criteria:
        continue
    packet = deepcopy(template)
    item = packet["items"][0]
    raw = {key: deepcopy(candidate[key]) for key in ("listing", "detail", "support_conditions")}
    candidate_id = str(uuid5(NAMESPACE_URL, "boso-quality-evaluation-only:" + external_id))
    item.update(
        external_id=external_id,
        candidate_id=candidate_id,
        after=raw,
        after_hash=digest(business_payload(raw)),
        after_raw_hash=digest(raw),
    )
    prepare_collected_policy(packet, candidate_id, "collected-policy-v1")
    cases.append(
        {
            "id": "gov24_" + external_id,
            "data_kind": "real_gov24_raw_evaluation_envelope",
            "packet": packet,
            "candidate_id": candidate_id,
            "expect": criteria[external_id],
        }
    )
report = {
    "version": 1,
    "frozen_before_evaluation": True,
    "source_commit": "21720897d7d30e29244385238f5a8b128c6b205a",
    "source_path": "data/policies/raw/policy-candidates-20261129.json",
    "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
    "provenance": (
        "실제 수집 raw 3개 절을 변경 없이 복사. draft 제외. 후보 UUID·new 봉투는 평가용이며 "
        "실제 신규 감지나 DB 후보를 주장하지 않음. 실제 변경 전후 쌍 없음."
    ),
    "cases": cases,
}
output = Path(__file__).with_name("dataset-real.json")
with output.open("x", encoding="utf-8", newline="\n") as stream:
    json.dump(report, stream, ensure_ascii=False, indent=2)
    stream.write("\n")
print(json.dumps({"cases": len(cases), "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}))
