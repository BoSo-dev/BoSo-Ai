"""공유 Schema와 raw JSON Pointer 기반 근거 검사. 의미적 검수는 별도다."""

import json
import re
from copy import deepcopy
from importlib.resources import files
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker

from boso_ai.results import EligibilityCandidate

SCHEMA = json.loads(
    files("boso_ai")
    .joinpath("contracts/policy-ai-analysis-output-v1.schema.json")
    .read_text(encoding="utf-8")
)
OUTPUT_VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
AMBIGUOUS_DATE = re.compile(r"내년|올해|금년|내달|다음\s*달|연말|월말|[0-9]{1,2}월\s*말")


def task_schema(task):
    names = (
        {"evidence", "summary_data"}
        if task == "summary"
        else {
            "evidence",
            "extraction_data",
            "eligibility",
            "period",
            "action",
            "change",
        }
    )
    definitions = {name: deepcopy(SCHEMA["$defs"][name]) for name in sorted(names)}
    evidence = definitions["evidence"]
    for key in ("source_key", "source_url"):
        evidence["properties"].pop(key)
        evidence["required"].remove(key)
    evidence["properties"]["field_path"]["description"] = (
        "원문 source_paths의 JSON Pointer를 그대로 사용한다. targets와는 별개의 좌표다."
    )
    evidence["properties"]["targets"]["description"] = (
        "data 내부 사실 필드 경로. /data 접두사는 금지한다. "
        "현재 사실은 after, 비교는 before/after를 각각 연결하고 날짜·URL의 정확한 leaf를 포함한다."
    )
    if task == "extraction":
        for field in (
            "target_description",
            "eligibility",
            "benefits",
            "effective_period",
            "application_period",
            "application_method",
        ):
            definitions["extraction_data"]["properties"][field]["description"] = (
                f"값이 있으면 after 인용의 targets에 /{field}를 포함한다. "
                "기간 날짜는 정확한 start_date/end_date leaf target도 별도로 포함한다."
            )
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["data", "evidence"],
        "properties": {
            "data": {"$ref": f"#/$defs/{task}_data"},
            "evidence": {
                "type": "array",
                "items": {"$ref": "#/$defs/evidence"},
                "minItems": 1 if task == "summary" else 0,
                "maxItems": 20 if task == "summary" else 90,
            },
        },
        "$defs": definitions,
    }


class EvidenceError(ValueError):
    pass


def pointer(value, path):
    if not isinstance(path, str) or not path.startswith("/") or re.search(r"~(?![01])", path):
        raise EvidenceError("pointer")
    try:
        for token in path[1:].split("/"):
            token = token.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list):
                if not re.fullmatch(r"0|[1-9][0-9]*", token):
                    raise EvidenceError("index")
                value = value[int(token)]
            elif isinstance(value, dict):
                value = value[token]
            else:
                raise EvidenceError("leaf")
        return value
    except (KeyError, IndexError, ValueError, TypeError):
        raise EvidenceError("pointer") from None


def escape(value):
    return str(value).replace("~", "~0").replace("/", "~1")


def leaves(value, path=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from leaves(item, path + "/" + escape(key))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from leaves(item, path + "/" + str(i))
    elif value is not None and type(value) is not bool:
        yield path, value


def safe_url(value):
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and parsed.port in {None, 443}
            and not parsed.query
            and not parsed.fragment
            and not any(c.isspace() or ord(c) < 32 for c in value)
            and "\\" not in value
        )
    except ValueError:
        return False


def validate_evidence(task, response, item):
    data, evidence = response["data"], response["evidence"]
    ids = {}
    for entry in evidence:
        eid = entry["evidence_id"]
        if eid in ids:
            raise EvidenceError("duplicate evidence")
        ids[eid] = entry
        source = item[entry["side"]]
        value = pointer(source, entry["field_path"])
        if not isinstance(value, str) or entry["quote"] not in value:
            raise EvidenceError("quote")
        for target in entry["targets"]:
            pointer(data, target)
            comparison = (
                target == "/change_summary"
                or target.startswith("/changes/")
                or target == "/changes"
            )
            if entry["side"] == "before" and not comparison:
                raise EvidenceError("current fact uses previous source")

    def related(path, side="after", exact=False):
        return [
            e
            for e in evidence
            if e["side"] == side
            and any(
                path == target or (not exact and path.startswith(target + "/"))
                for target in e["targets"]
            )
        ]

    def require(path, value, side="after", exact=False):
        entries = related(path, side, exact)
        if not entries:
            raise EvidenceError("missing coverage")
        # 수치 생성은 인용 토큰과 대조한다. 문장 의미는 별도 검수 대상이다.
        numbers = re.findall(r"\d+(?:[,.]\d+)*", str(value))
        quoted = {number for e in entries for number in re.findall(r"\d+(?:[,.]\d+)*", e["quote"])}
        if not set(numbers) <= quoted:
            raise EvidenceError("unsupported number")
        return entries

    if item["before"] is None:
        if any(e["side"] == "before" for e in evidence):
            raise EvidenceError("new policy before")
        if task == "summary" and data["change_summary"] is not None:
            raise EvidenceError("new policy comparison")
        if task == "extraction" and data["changes"]:
            raise EvidenceError("new policy changes")
    if task == "summary":
        require("/summary", data["summary"])
        if data["change_summary"] is not None:
            for side in ("before", "after"):
                if not related("/change_summary", side):
                    raise EvidenceError("comparison coverage")
            all_quotes = " ".join(e["quote"] for e in evidence if "/change_summary" in e["targets"])
            if not set(re.findall(r"\d+(?:[,.]\d+)*", data["change_summary"])) <= set(
                re.findall(r"\d+(?:[,.]\d+)*", all_quotes)
            ):
                raise EvidenceError("comparison number")
        return

    EligibilityCandidate.model_validate(data["eligibility"])
    for prefix in (
        "target_description",
        "eligibility",
        "benefits",
        "effective_period",
        "application_period",
        "application_method",
    ):
        for path, value in leaves(data[prefix], "/" + prefix):
            require(path, value)
    for prefix in ("effective_period", "application_period"):
        period = data[prefix]
        if (
            period["start_date"]
            and period["end_date"]
            and period["start_date"] > period["end_date"]
        ):
            raise EvidenceError("period order")
        for key in ("start_date", "end_date"):
            value = period[key]
            if value is not None:
                entries = require(f"/{prefix}/{key}", value, exact=True)
                if not any(
                    re.search(rf"(?<!\d){re.escape(value)}(?!\d)", e["quote"]) for e in entries
                ):
                    raise EvidenceError("date")

    codes = {
        "seoul": "서울",
        "busan": "부산",
        "daegu": "대구",
        "incheon": "인천",
        "gwangju": "광주",
        "daejeon": "대전",
        "ulsan": "울산",
        "sejong": "세종",
        "gyeonggi": "경기",
        "gangwon": "강원",
        "chungbuk": "충북|충청북",
        "chungnam": "충남|충청남",
        "jeonbuk": "전북|전라북",
        "jeonnam": "전남|전라남",
        "gyeongbuk": "경북|경상북",
        "gyeongnam": "경남|경상남",
        "jeju": "제주",
        "k_pass": "K-패스|K패스|k_pass",
        "climate_card": "기후동행카드|climate_card",
        "bus": "버스|bus",
        "subway": "지하철|subway",
    }
    for key in ("region_codes", "transport_cards", "transport_modes"):
        for i, code in enumerate(data["eligibility"][key]):
            if not any(
                re.search(codes[code], e["quote"], re.I) for e in related(f"/eligibility/{key}/{i}")
            ):
                raise EvidenceError("condition code")

    keys = set()
    for i, action in enumerate(data["actions"]):
        prefix = f"/actions/{i}"
        if action["action_key"] in keys:
            raise EvidenceError("duplicate action")
        keys.add(action["action_key"])
        used = []
        for eid in action["evidence_ids"]:
            e = ids.get(eid)
            if e is None or not any(
                t == prefix or t.startswith(prefix + "/") for t in e["targets"]
            ):
                raise EvidenceError("action evidence")
            used.append(e)
        if not any(e["side"] == "after" for e in used):
            raise EvidenceError("action side")
        action_quotes = " ".join(e["quote"] for e in used if e["side"] == "after")
        if AMBIGUOUS_DATE.search(action_quotes) and (
            action["due_date"] is not None or not action["needs_review"]
        ):
            raise EvidenceError("ambiguous deadline requires review")
        verbs = (
            "신청|발급|등록|가입|갱신|인증|변경|제출|접수"
            if action["kind"] == "application"
            else "확인|검토|조회|문의|점검|알아보"
        )
        if not re.search(verbs, action_quotes) or re.search(
            "할 필요가 없|필요하지 않|해야 할 사항.*없|변경해야 할 사항.*없", action_quotes
        ):
            raise EvidenceError("unsupported action")
        for key in ("title", "description"):
            require(prefix + "/" + key, action[key])
        if action["due_date"] is not None:
            value = action["due_date"]
            entries = related(prefix + "/due_date", exact=True)
            if not any(
                e in used and re.search(rf"(?<!\d){re.escape(value)}(?!\d)", e["quote"])
                for e in entries
            ):
                raise EvidenceError("deadline")
        if action["url"] is not None:
            value = action["url"]
            entries = related(prefix + "/url", exact=True)
            if not safe_url(value) or not any(
                e in used and pointer(item["after"], e["field_path"]) == value for e in entries
            ):
                raise EvidenceError("URL")

    for i, change in enumerate(data["changes"]):
        prefix = f"/changes/{i}"
        if change["change_type"] == "modified" and change["before"] == change["after"]:
            raise EvidenceError("unchanged comparison")
        for side in ("before", "after"):
            if change[side] is not None:
                entries = require(prefix + "/" + side, change[side], side)
                if change["change_type"] in {"added", "removed"}:
                    other_side = "before" if side == "after" else "after"
                    for e in entries:
                        try:
                            other = pointer(item[other_side], e["field_path"])
                        except EvidenceError:
                            continue
                        if other not in (None, "", [], {}):
                            raise EvidenceError("addition/removal not established")
        entries = related(prefix + "/description", "before") + related(
            prefix + "/description", "after"
        )
        if not entries:
            raise EvidenceError("change description coverage")
        if not set(re.findall(r"\d+(?:[,.]\d+)*", change["description"])) <= {
            number for e in entries for number in re.findall(r"\d+(?:[,.]\d+)*", e["quote"])
        }:
            raise EvidenceError("change description number")
