from hashlib import sha256
import json

from .engine import bounded, evaluate, plan_strip
from .lexicon import normalize, phrase_index


def _record_lookup(payload, records, policy, context):
    lookup = bounded(payload.get("lookup"), "查图登记号", 100)
    actor = context.get("actor", "demo-viewer")
    identifier = "FS-LOG-" + sha256(json.dumps([actor, lookup]).encode()).hexdigest()[:24]
    for row in records:
        if row["id"] == identifier:
            return {"response": row}
    result = evaluate(payload, records, policy, context)
    record = {
        "id": identifier, "type": "lookup", "actor": actor,
        "recognized_terms": sorted({entry["term"] for entry in result["recognized"]}),
        "uncovered": result["uncovered"], "images_seen": len(result["items"]),
        "revision": context.get("revision", 0),
    }
    return {"changes": [record], "response": record}


def _plan_strip(payload, records, policy, context):
    actor = context.get("actor", "demo-viewer")
    strip = payload.get("strip")
    if strip is not None:
        strip = bounded(strip, "扇样条名号", 80)
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= 24:
        raise ValueError("扇样条须列 1–24 个画项")
    items = [bounded(item, "扇样条画项", 60) for item in raw_items]
    plan = plan_strip(items, records, policy)
    identifier = "FS-PLAN-" + sha256(json.dumps([actor, strip, items]).encode()).hexdigest()[:24]
    for row in records:
        if row["id"] == identifier:
            return {"response": row}
    record = {
        "id": identifier, "type": "strip_plan", "actor": actor, "strip": strip,
        "coverage": plan["coverage"], "open": plan["open"],
        "ready": [entry["item"] for entry in plan["ready"]],
        "pending": [entry["item"] for entry in plan["pending"]],
        "unverified": sorted({word for entry in plan["pending"] for word in entry.get("unverified", [])}),
        "revision": context.get("revision", 0),
    }
    return {"changes": [record], "response": {**plan, "strip": strip, "plan_id": identifier}}


def _approve_alias(payload, policy, context):
    if context.get("role") not in {"editor", "publisher"}:
        raise ValueError("需要档案编辑权限")
    canonical = bounded(payload.get("term"), "规范纹样", 60)
    alias = bounded(payload.get("alias"), "待审别称", 50)
    if canonical not in policy["terms"]:
        raise ValueError("必须绑定已有的规范纹样")
    existing = phrase_index(policy["terms"])
    normalized = normalize(alias)
    if not normalized or (len(normalized) == 1 and len(normalized[0]) < 4):
        raise ValueError("别称须为至少两个汉字或词，或一个四字符以上的单词")
    if normalized in existing:
        if existing[normalized] != canonical:
            raise ValueError("该别称已归属另一纹样")
        return {"response": {"term": canonical, "alias": alias, "changed": False}}
    terms = dict(policy["terms"])
    terms[canonical] = terms[canonical] + [alias]
    return {"policy": {**policy, "terms": terms},
            "response": {"term": canonical, "alias": alias, "changed": True}}


def apply(command, payload, records, policy, context):
    if command == "record_lookup":
        return _record_lookup(payload, records, policy, context)
    if command == "plan_strip":
        return _plan_strip(payload, records, policy, context)
    if command == "approve_alias":
        return _approve_alias(payload, policy, context)
    raise ValueError("未知扇样档案操作")
