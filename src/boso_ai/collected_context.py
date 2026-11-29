"""서버 969a305의 Gov24 미검수 원본 계약 v1. DB·수집·확정 정책 변환 없음."""

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

SOURCE_URL = "https://www.data.go.kr/data/15113968/openapi.do"
SECTIONS = ("listing", "detail", "support_conditions")
HASHES = ("before_hash", "after_hash", "before_raw_hash", "after_raw_hash")
METADATA = {
    "수집일",
    "수집일시",
    "검수일",
    "검수일시",
    "수정일",
    "수정일시",
    "등록일시",
    "조회수",
    "collected_on",
    "collected_at",
    "reviewed_on",
    "reviewed_at",
    "updated_at",
    "created_at",
}


class CollectedInputError(ValueError):
    def __init__(self, code="AI_INVALID_INPUT"):
        self.code = code
        super().__init__(code)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
    ).hexdigest()


def business_payload(payload):
    def normalize(value):
        if isinstance(value, dict):
            return {key: normalize(item) for key, item in value.items() if key not in METADATA}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        if isinstance(value, str):
            return " ".join(unicodedata.normalize("NFC", value).split())
        return value

    value = {key: normalize(payload[key]) for key in SECTIONS}
    value["support_conditions"].sort(key=digest)
    return value


def uuid_string(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value.lower()
    except (ValueError, AttributeError):
        return False


def hash_string(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def prepare_collected_policy(packet, candidate_id, prompt_version):
    """전체 envelope를 검증하고 선택한 후보의 고정 복사본만 반환한다."""
    try:
        if not uuid_string(candidate_id) or not isinstance(prompt_version, str):
            raise ValueError
        if not prompt_version.strip() or len(prompt_version) > 100:
            raise ValueError
        if not isinstance(packet, Mapping):
            raise ValueError
        packet = deepcopy(dict(packet))
        # JSON이 아닌 값과 NaN·무한대는 거부한다.
        json.dumps(packet, ensure_ascii=False, allow_nan=False)
        if (
            type(packet["contract_version"]) is not int
            or packet["contract_version"] != 1
            or type(packet["normalization_version"]) is not int
            or packet["normalization_version"] != 1
            or packet["source_system"] != "gov24"
            or packet["source_url"] != SOURCE_URL
            or packet["review_required"] is not True
            or packet["mode"] != "detect"
        ):
            raise ValueError
        rows = packet["items"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
            raise ValueError
        counts = {key: 0 for key in ("new", "changed", "unchanged")}
        ids, candidates, selected = set(), set(), None
        for item in rows:
            external_id = item["external_id"]
            if not isinstance(external_id, str) or not re.fullmatch(
                r"[A-Za-z0-9_-]{1,64}", external_id
            ):
                raise ValueError
            if external_id in ids:
                raise ValueError
            ids.add(external_id)
            status = item["status"]
            counts[status] += 1
            if item["comparison_kind"] != "source_comparison":
                raise ValueError
            if type(item["revision"]) is not int or item["revision"] < 1:
                raise ValueError
            cid = item["candidate_id"]
            if cid is not None:
                if not uuid_string(cid) or cid.lower() in candidates:
                    raise ValueError
                candidates.add(cid.lower())
            if status != "unchanged" and cid is None:
                raise ValueError
            if (item["policy_id"] is None) != (item["policy_key"] is None):
                raise ValueError
            if item["policy_id"] is not None and (
                not uuid_string(item["policy_id"])
                or not isinstance(item["policy_key"], str)
                or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", item["policy_key"])
            ):
                raise ValueError
            collected = date.fromisoformat(item["collected_on"])
            if (
                collected.isoformat() != item["collected_on"]
                or collected > (datetime.now(UTC) + timedelta(hours=9)).date()
            ):
                raise ValueError
            if type(item["metadata_only"]) is not bool:
                raise ValueError
            if status != "unchanged" and item["metadata_only"]:
                raise ValueError
            for side in ("before", "after"):
                raw = item[side]
                if side == "before" and raw is None:
                    if item["before_hash"] is not None or item["before_raw_hash"] is not None:
                        raise ValueError
                    continue
                if not isinstance(raw, dict) or set(raw) != set(SECTIONS):
                    raise ValueError
                if not isinstance(raw["support_conditions"], list):
                    raise ValueError
                source_rows = [raw["listing"], raw["detail"], *raw["support_conditions"]]
                if any(
                    not isinstance(row, dict) or row.get("서비스ID") != external_id
                    for row in source_rows
                ):
                    raise ValueError
                if item[side + "_raw_hash"] != digest(raw) or item[side + "_hash"] != digest(
                    business_payload(raw)
                ):
                    raise ValueError
            if status == "new" and (item["before"] is not None or item["policy_id"] is not None):
                raise ValueError
            if status == "changed" and (
                item["before"] is None or item["before_hash"] == item["after_hash"]
            ):
                raise ValueError
            fields = item["changed_fields"]
            if (
                not isinstance(fields, list)
                or len(set(fields)) != len(fields)
                or any(key not in SECTIONS for key in fields)
            ):
                raise ValueError
            if status == "unchanged" and (
                item["before"] is None or item["before_hash"] != item["after_hash"] or fields
            ):
                raise ValueError
            if status != "unchanged":
                after = business_payload(item["after"])
                before = business_payload(item["before"]) if item["before"] else None
                expected = [key for key in SECTIONS if before is None or before[key] != after[key]]
                if set(fields) != set(expected):
                    raise ValueError
            if cid is not None and cid.lower() == candidate_id.lower():
                selected = item
        if set(packet["counts"]) != set(counts) or any(
            type(packet["counts"][key]) is not int or packet["counts"][key] != count
            for key, count in counts.items()
        ):
            raise ValueError
        if selected is None or selected["status"] not in {"new", "changed"}:
            raise ValueError
        size = sum(
            len(json.dumps(selected[side], ensure_ascii=False, sort_keys=True).encode("utf-8"))
            for side in ("before", "after")
            if selected[side] is not None
        )
        if size > 256 * 1024:
            raise CollectedInputError("AI_INPUT_TOO_LARGE")
        return selected
    except CollectedInputError:
        raise
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError, OverflowError):
        raise CollectedInputError() from None
