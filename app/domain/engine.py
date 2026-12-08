from .lexicon import recognize


PAPERS = {"gauze", "cotton", "coated"}


def bounded(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label}须是 1–{limit} 字的文字")
    return value.strip()


def evaluate(query, records, policy, context):
    raw = bounded(query.get("text"), "寻图词", 160)
    paper = query.get("paper")
    if paper is not None and (not isinstance(paper, str) or paper not in PAPERS):
        raise ValueError("用纸材质应为 gauze/cotton/coated")
    min_match = policy.get("min_match")
    if type(min_match) is not int or not 1 <= min_match <= 10 or policy.get("required_status") != "teaching":
        raise ValueError("寻图阈值无效或策略扩大了教学借阅范围")
    phrases, uncovered = recognize(raw, policy["terms"])
    requested = {entry["term"] for entry in phrases}
    results = []
    for entry in records:
        if entry.get("type") != "image" or entry["status"] != policy["required_status"]:
            continue
        if paper and entry["paper"] != paper:
            continue
        matches = requested.intersection(entry["motifs"])
        if len(matches) < min_match:
            continue
        precision = len(matches) / len(entry["motifs"])
        results.append(((-len(matches), -precision, entry["id"]), {
            "id": entry["id"], "title": entry["title"], "reference_image_id": entry["image"],
            "paper": entry["paper"], "matched_terms": sorted(matches),
        }))
    # 同一纹样无论抄录几份只计一次，覆盖率才与原条一致；多一个已知纹样才提高。
    known = {entry["term"] for entry in phrases}
    return {"items": [result for _, result in sorted(results)], "recognized": phrases,
            "uncovered": uncovered, "coverage": round(len(known) / max(1, len(known) + len(uncovered)), 4)}


def _teaching_images(records, status):
    images = {}
    for entry in records:
        if entry.get("type") != "image" or entry.get("status") != status:
            continue
        for motif in entry["motifs"]:
            images.setdefault(motif, set()).add(entry["id"])
    return images


def plan_strip(items, records, policy):
    if policy.get("required_status") != "teaching":
        raise ValueError("课堂条只允许教学借阅范围")
    images = _teaching_images(records, policy["required_status"])
    ready, pending = [], []
    for item in items:
        phrases, uncovered = recognize(item, policy["terms"])
        motifs = sorted({entry["term"] for entry in phrases})
        missing_images = [motif for motif in motifs if motif not in images]
        if motifs and not uncovered and not missing_images:
            base = sorted({image for motif in motifs for image in images[motif]})
            ready.append({"item": item, "motifs": motifs, "images": base[:8]})
            continue
        # 每项只能归一边：合画缺任一部分，整项都算待开，不拆计分量。
        entry = {"item": item}
        if motifs:
            entry["motifs"] = motifs
        if uncovered:
            entry["unverified"] = uncovered
        if missing_images:
            entry["missing_images"] = missing_images
        if not motifs and not uncovered:
            entry["unverified"] = [item]
        pending.append(entry)
    total = len(ready) + len(pending)
    coverage = round(len(ready) / max(1, total), 4)
    return {"items": total, "ready": ready, "pending": pending,
            "coverage": coverage, "open": coverage > 0.5}
