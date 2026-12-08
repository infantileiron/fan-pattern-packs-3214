from threading import Lock

from app.domain.contracts import DEMOS
from app.domain.engine import evaluate
from app.errors import BusinessError, Missing
from app.jsoncodec import dump, object_value
from app.policies import get
from app.releases import active, checked_snapshot

# 已校验的发布快照按 (generation, checksum) 缓存：发布内容不可变，
# 命中缓存等价于重新读取并校验同一份快照，千图寻图不必每次重放全部文档。
_SNAPSHOT_LIMIT = 8
_snapshots = {}
_snapshots_lock = Lock()


def _verified_rows(db, current):
    key = (current["generation"], current["checksum"])
    with _snapshots_lock:
        rows = _snapshots.get(key)
    if rows is None:
        rows = [body for _, _, body in checked_snapshot(db, current)]
        with _snapshots_lock:
            while len(_snapshots) >= _SNAPSHOT_LIMIT:
                _snapshots.pop(next(iter(_snapshots)))
            _snapshots[key] = rows
    return rows


def context_for(actor, current, query):
    context = {"actor": actor.name, "role": actor.role,
               "revision": current["revision"], "generation": current["generation"]}
    if "minute" in query:
        context["minute"] = query["minute"]
    return context


def execute(query, rows, policy, context):
    query = object_value(query, "query")
    if sum(len(str(key)) for key in query) > 1500 or len(dump(query).encode("utf-8")) > 16000:
        raise BusinessError("Query exceeds its size limit")
    try:
        result = object_value(evaluate(query, rows, policy, context), "result")
        items = result.get("items")
        if not isinstance(items, list) or any(not isinstance(item, dict) or
             not isinstance(item.get("id"), str) or not item["id"] for item in items):
            raise BusinessError("Invalid item list returned by search")
        dump(result)
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise BusinessError(str(error)[:300]) from error
    return result


def live_search(db, query, actor):
    query = object_value(query, "query")
    current = active(db)
    if current is None:
        raise Missing("Publish a catalog before searching")
    policy = get(db, current["revision"])
    context = context_for(actor, current, query)
    result = execute(query, _verified_rows(db, current), policy, context)
    return {**result, "generation": current["generation"], "revision": current["revision"],
            "snapshot": current["checksum"]}


def validate_examples(rows, policy, actor, examples=None, current=None):
    current = current or {"revision": 0, "generation": 0}
    cases = examples if examples is not None else DEMOS
    if not isinstance(cases, (list, tuple)) or not 1 <= len(cases) <= 100:
        raise BusinessError("Supply 1–100 query examples")
    output = []
    for case in cases:
        if not isinstance(case, (list, tuple)) or len(case) != 2:
            raise BusinessError("Each example is [query, expected_top_id]")
        query, expected = case
        query = object_value(query, "example query")
        if expected is not None and not isinstance(expected, str):
            raise BusinessError("Expected item ID must be a string or null")
        result = execute(query, rows, policy, context_for(actor, current, query))
        actual = result["items"][0]["id"] if result["items"] else None
        output.append({"expected": expected, "actual": actual, "pass": actual == expected})
    return {"matched": sum(row["pass"] for row in output), "total": len(output), "cases": output}
