#!/usr/bin/env python3
"""生成声明账本，并审计总编辑前后的事实锚点漂移。"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any


if __package__:
    from . import meaning, report_visuals
else:
    import meaning
    import report_visuals


LEDGER_VERSION = 2
# Only used to verify a v1 ledger against its original assembled Markdown.
_V1_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9])[-+]?\d{1,3}(?:,\d{3})*(?:\.\d+)?(?:人民币|亿美元|亿元|万元|美元|%|％|万|亿|兆|倍|个|项|家|年|月|日|元|GB|TB|PB|MW|GW)?"
    r"|(?<![A-Za-z0-9])[-+]?\d+(?:\.\d+)?(?:人民币|亿美元|亿元|万元|美元|%|％|万|亿|兆|倍|个|项|家|年|月|日|元|GB|TB|PB|MW|GW)"
)
NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    r"(?:人民币|亿美元|亿元|万元|美元|%|％|万|亿|兆|倍|个|项|家|年|月|日|元|GB|TB|PB|MW|GW)?"
)
_OLD_DATE_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?:[-/.年](?:0?[1-9]|1[0-2]))?(?:[-/.月](?:0?[1-9]|[12]\d|3[01]))?日?")
DATE_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?:[-/.年](?:1[0-2]|0?[1-9])(?!\d))?(?:[-/.月](?:3[01]|[12]\d|0?[1-9])(?!\d))?日?")
_CN_DATE = re.compile(
    r"(?<!\d)(?:(?:19|20)\d{2}[ \t　]*年(?:[ \t　]*\d{1,2}[ \t　]*月)?"
    r"|\d{1,2}[ \t　]*月)(?:[ \t　]*\d{1,2}[ \t　]*日)?"
)
LATIN_ENTITY_RE = re.compile(r"\b(?:[A-Z]{2,}[A-Z0-9.+-]*|[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\b")
CHINESE_ENTITY_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9·]{2,24}(?:公司|集团|大学|学院|研究院|协会|委员会|政府|部门|实验室|基金会)")
CITATION_RE = re.compile(r"\[(\d{1,4})\]")

CERTAINTY_TERMS = ("必然", "一定", "确定无疑", "完全证明", "均已", "全部", "所有", "绝不会", "必将")
CAUSAL_TERMS = ("导致", "造成", "源于", "驱动了", "因此证明", "直接决定")
LIMITATION_TERMS = ("限制", "局限", "反证", "争议", "不确定", "仅适用", "适用条件", "可能", "尚未", "无法确认")


def _clean_markdown(text: str) -> str:
    text = re.sub(r"\A---\s*\n.*?\n---\s*\n", "", text, flags=re.DOTALL)
    text = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    text = re.sub(r"</?[A-Za-z/?!][^>]*>", " ", text)  # 仅剥离真实 HTML 标签，避免把「<7%」等正文误当标签吞掉大段文本
    text = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", text)
    return text


def _normal_number(token: str) -> str:
    return token.replace(",", "").replace("％", "%")


def _compact_dates(text: str) -> str:
    # Only inside a date. In particular, never merge adjacent measurements.
    return _CN_DATE.sub(lambda m: "".join(m[0].split()), text)


def extract_anchors(text: str, *, number_re: re.Pattern = NUMBER_RE,
                    legacy: bool = False) -> dict[str, list[str] | dict[str, int]]:
    clean = _clean_markdown(text)
    legacy = legacy or number_re is _V1_NUMBER_RE
    numeric = clean if legacy else _compact_dates(clean)
    date_re = _OLD_DATE_RE if legacy else DATE_RE
    numbers = sorted({_normal_number(match.group(0)) for match in number_re.finditer(numeric)})
    dates = sorted({match.group(0).replace("/", "-").replace(".", "-") for match in date_re.finditer(numeric)})
    entities = {match.group(0).strip() for match in LATIN_ENTITY_RE.finditer(clean)}
    entities.update(match.group(0).strip() for match in CHINESE_ENTITY_RE.finditer(clean))
    certainty = {term: clean.count(term) for term in CERTAINTY_TERMS if term in clean}
    causal = {term: clean.count(term) for term in CAUSAL_TERMS if term in clean}
    limitations = {term: clean.count(term) for term in LIMITATION_TERMS if term in clean}
    return {
        "numbers": numbers,
        "dates": dates,
        "entities": sorted(entities),
        "certainty_terms": certainty,
        "causal_terms": causal,
        "limitation_terms": limitations,
    }


def _bindings(text: str, *, known: dict | None = None, legacy: bool = False) -> dict[str, list[list[str]]]:
    """Keep numbers and references in order within a stable sentence or table row.

    Mask only values, never the surrounding subjects or predicates. Whole-sentence
    moves and copy edits are allowed. No inference about a rewritten sentence.
    """
    clean = _clean_markdown(text)
    if not legacy:
        clean = _compact_dates(clean)
    clean = re.split(r"(?m)^#{1,3}\s+(?:参考文献|参考资料)\s*$", clean, maxsplit=1)[0]
    # The project accepts both 结论[1]。 and 结论。[1].
    clean = re.sub(r"([。！？])([ \t]*(?:\[\d{1,4}\][ \t]*)+)", r"\2\1", clean)
    result: dict[str, list[list[str]]] = {}
    for sentence in re.split(r"[。！？\n]+", clean):
        if not sentence.strip() or sentence.lstrip().startswith("#"):
            continue
        values: list[str] = []

        def number(m: re.Match) -> str:
            values.append(_normal_number(m[0]))
            return "〈数〉"

        def citation(m: re.Match) -> str:
            values.append(m[0])
            return "〈引〉"

        # Process each intervening text segment before its citation so that
        # references can't be misread as measurements.
        chunks = re.split(r"(\[\d{1,4}\])", sentence.replace("**", ""))
        skeleton = "".join(CITATION_RE.sub(citation, part) if i % 2 else NUMBER_RE.sub(number, part)
                           for i, part in enumerate(chunks))
        key = re.sub(r"\s+", "", skeleton)
        if values and re.search(r"[a-zA-Z\u4e00-\u9fff]", key.replace("〈数〉", "").replace("〈引〉", "")):
            result.setdefault(key, []).append(values)
            # Avoid reporting the same numeric change again as a clause change.
            if known is not None and key in known:
                continue
            # A subject swap within one sentence can change the sentence key.
            # Also compare the ordered values for each distinct named clause.
            clauses = re.split(r"[，；]", CITATION_RE.sub("", sentence.replace("**", "")))
            if len(clauses) > 1:
                labels = [re.sub(r"\s+", "", NUMBER_RE.sub("〈数〉", part)) for part in clauses]
                pairs = [(label, [_normal_number(m[0]) for m in NUMBER_RE.finditer(part)])
                         for part, label in zip(clauses, labels) if "〈数〉" in label]
                if len(pairs) >= 2 and len(set(labels)) == len(labels):
                    ordered = [n for _, nums in sorted(pairs) for n in nums]
                    result.setdefault("分句·" + "，".join(sorted(labels)), []).append(ordered)
    return result


def _editor_checks(text: str) -> dict:
    # Recompute from the authenticated assembly for old and new ledgers alike.
    return {"meaning_rows": meaning.rows(text), "visual_rows": report_visuals.signatures(text),
            "plain_entities": extract_anchors(text.replace("**", ""))["entities"]}


def audit_baseline(ledger: dict, text: str) -> dict:
    """Never read paths supplied by an old ledger. Use the caller's local baseline."""
    version = ledger.get("ledger_version")
    if version == 1:
        if extract_anchors(text, number_re=_V1_NUMBER_RE) != ledger.get("baseline_anchors"):
            raise ValueError("旧声明账本与组装稿不一致，请从原稿重新核实")
        return {**ledger, "baseline_anchors": extract_anchors(text), "bindings": _bindings(text),
                **_editor_checks(text)}
    if version != LEDGER_VERSION or ledger.get("baseline_digest") != hashlib.sha256(text.encode()).hexdigest():
        raise ValueError("声明账本与组装稿版本不一致，请核实编辑基线")
    bindings, anchors = _bindings(text), extract_anchors(text)
    if ledger.get("bindings") != bindings or ledger.get("baseline_anchors") != anchors:
        # Existing v2 ledgers predate date normalization. Verify both fields using
        # the same old algorithm before upgrading the verified baseline in memory.
        if (ledger.get("bindings") != _bindings(text, legacy=True)
                or ledger.get("baseline_anchors") != extract_anchors(text, legacy=True)):
            raise ValueError("声明账本的逐句对应关系或事实锚点与组装稿不一致")
        ledger = {**ledger, "bindings": bindings, "baseline_anchors": anchors}
    return {**ledger, **_editor_checks(text)}


def _citation_contexts(text: str) -> list[dict[str, Any]]:
    clean = _clean_markdown(text)
    sentences = [part.strip() for part in re.split(r"(?<=[。！？!?])|\n+", clean) if part.strip()]
    contexts: list[dict[str, Any]] = []
    for sentence in sentences:
        citations = sorted({int(value) for value in CITATION_RE.findall(sentence)})
        if not citations:
            continue
        contexts.append({
            "citations": citations,
            "text": sentence[:1000],
            "anchors": extract_anchors(sentence),
        })
    return contexts


def _meta_claims(chapters: Any) -> list[dict[str, Any]]:
    if not isinstance(chapters, list):
        return []
    records: list[dict[str, Any]] = []
    for chapter in chapters:
        if not isinstance(chapter, dict):
            continue
        evidence = {str(item.get("evidence_id")): item for item in chapter.get("data_points", []) if isinstance(item, dict)}
        for claim in chapter.get("claims", []):
            if not isinstance(claim, dict):
                continue
            support = [str(item) for item in claim.get("supporting_evidence_ids", [])]
            oppose = [str(item) for item in claim.get("opposing_evidence_ids", [])]
            records.append({
                "chapter_id": chapter.get("chapter_id"),
                "claim_id": claim.get("claim_id"),
                "text": claim.get("text"),
                "source_ids": claim.get("source_ids", []),
                "supporting_evidence_ids": support,
                "opposing_evidence_ids": oppose,
                "confidence": claim.get("confidence"),
                "limitations": claim.get("limitations", []),
                "evidence_anchors": {
                    item_id: extract_anchors(str(evidence[item_id].get("value", "")))
                    for item_id in support + oppose if item_id in evidence
                },
            })
    return records


def build_ledger(baseline_text: str, chapters: Any, baseline_path: str = "") -> dict[str, Any]:
    return {
        "ledger_version": LEDGER_VERSION,
        "baseline_path": baseline_path,
        "baseline_digest": hashlib.sha256(baseline_text.encode()).hexdigest(),
        "bindings": _bindings(baseline_text),
        **_editor_checks(baseline_text),
        "baseline_anchors": extract_anchors(baseline_text),
        "citation_contexts": _citation_contexts(baseline_text),
        "claims": _meta_claims(chapters),
    }


def _counter(value: Any) -> Counter[str]:
    return Counter({str(k): int(v) for k, v in value.items()}) if isinstance(value, dict) else Counter()


def audit_text(final_text: str, ledger: dict[str, Any]) -> dict[str, list[str]]:
    baseline = ledger.get("baseline_anchors", {})
    final = extract_anchors(final_text)
    errors: list[str] = []
    warnings: list[str] = []

    for key, label in (("numbers", "数字/数量"), ("dates", "日期"), ("entities", "实体")):
        old = set(baseline.get(key, []))
        new = set(final.get(key, []))
        if key == "entities" and "plain_entities" in ledger:
            # Bold markers can split a Chinese organization name in two.
            old = set(ledger["plain_entities"])
            new = set(extract_anchors(final_text.replace("**", ""))["entities"])
        introduced = sorted(new - old)
        removed = sorted(old - new)
        if introduced:
            errors.append(f"编辑阶段引入组装稿不存在的{label}：{introduced[:20]}")
        if removed:
            warnings.append(f"编辑阶段删除了{label}锚点：{removed[:20]}")

    if "visual_rows" in ledger:
        try:
            if ledger["visual_rows"] != report_visuals.signatures(final_text):
                errors.append("图表的类型、表头、行关系或来源发生变化，请先更新数据再组装")
        except ValueError as exc:
            errors.append(str(exc))
    rows = ledger.get("meaning_rows")
    if rows is not None:
        if not isinstance(rows, list) or not all(
            isinstance(r, list) and len(r) == 2 and type(r[0]) is int and isinstance(r[1], str) for r in rows
        ):
            raise ValueError("声明账本的语义核对记录格式错误")
        errors.extend(meaning.compare(rows, meaning.rows(final_text)))
    else:
        warnings.append("缺少语义核对记录，请提供 --baseline 组装稿")

    frozen = ledger.get("bindings")
    if isinstance(frozen, dict):
        for key, values in _bindings(final_text, known=frozen).items():
            if key not in frozen:
                continue
            old_values = {tuple(row) for row in frozen[key]}
            for row in values:
                if tuple(row) not in old_values:
                    errors.append(f"原句数字或引用对应关系变化：{key[:96]}，原值 {frozen[key][:3]}，终稿 {row}")
    else:
        warnings.append("旧账本缺少逐句对应关系，请结合组装稿复核")

    for key, label in (("certainty_terms", "确定性表述"), ("causal_terms", "因果表述")):
        old = _counter(baseline.get(key, {}))
        new = _counter(final.get(key, {}))
        increased = {term: new[term] - old[term] for term in new if new[term] > old[term]}
        if increased:
            errors.append(f"编辑阶段增强了{label}：{increased}")

    old_limits = _counter(baseline.get("limitation_terms", {}))
    new_limits = _counter(final.get("limitation_terms", {}))
    reduced = {term: old_limits[term] - new_limits[term] for term in old_limits if new_limits[term] < old_limits[term]}
    if reduced:
        warnings.append(f"编辑阶段减少了限制/不确定性表述：{reduced}")
    return {"errors": errors, "warnings": warnings}


def write_ledger(path: Path, ledger: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="声明账本生成与编辑漂移审计")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="从组装稿和 chapter_meta 生成账本")
    build.add_argument("--baseline", required=True)
    build.add_argument("--chapter-meta", required=True)
    build.add_argument("--out", required=True)
    audit = sub.add_parser("audit", help="用账本审计终稿")
    audit.add_argument("--ledger", required=True)
    audit.add_argument("--final", required=True)
    audit.add_argument("--baseline", help="旧账本升级复核时指定原组装稿")
    args = parser.parse_args()

    try:
        if args.command == "build":
            baseline_path = Path(args.baseline).resolve()
            meta_path = Path(args.chapter_meta).resolve()
            ledger = build_ledger(
                baseline_path.read_text(encoding="utf-8"),
                json.loads(meta_path.read_text(encoding="utf-8")),
                str(baseline_path),
            )
            write_ledger(Path(args.out).resolve(), ledger)
            print(f"✓ 声明账本已生成：{args.out}（{len(ledger['claims'])} 条声明）")
            return 0
        ledger = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
        if not isinstance(ledger, dict):
            raise ValueError("声明账本格式错误")
        if args.baseline:
            ledger = audit_baseline(ledger, Path(args.baseline).read_text(encoding="utf-8"))
        elif ledger.get("ledger_version") == 1:
            raise ValueError("旧账本请用 --baseline 指定原组装稿")
        result = audit_text(Path(args.final).read_text(encoding="utf-8"), ledger)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"✗ 声明账本处理失败：{exc}", file=sys.stderr)
        return 2
    for message in result["warnings"]:
        print(f"! {message}")
    for message in result["errors"]:
        print(f"✗ {message}", file=sys.stderr)
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
