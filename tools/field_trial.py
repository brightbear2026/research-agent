"""Read-only, paired evaluation of specific decisions in accepted research reports."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
import secrets

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markdown_it import MarkdownIt

if __package__:
    from . import analysis_review as analysis, benchmark
else:
    import analysis_review as analysis
    import benchmark

DESIGNS = {"edit": "原稿与定向改稿", "rebuild": "同一存档重建两稿", "archive": "历史双稿复盘", "rerun": "独立运行对照"}
RATINGS = {
    "domain": ("专业深度", "是否区分容易混淆的概念，说明指标口径和适用边界？"),
    "analysis": ("分析能力", "能否解释观察结果，给出其他可能原因和区分它们的办法？"),
    "clarity": ("中文可读性", "目标读者能否看懂术语、动作主体和限制条件？"),
    "decision": ("决策价值", "读者能否确定下一步、验证方法和何时改变行动？"),
}
CHOICES = {"left": "原方案占优", "right": "对照方案占优", "tie": "相当",
           "unclear": "难判断", "pending": "待评"}
MODES = {"self": "作者自评", "peer": "他人明评", "blind": "他人匿名评阅"}
LETTERS = ("A", "B")
SIDES = benchmark.SIDES
VERSION = "3.6"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def observation_ids(entry):
    return {(f["chapter"], f["evidence"], f["source"]) for f in entry["facts"]}


def load_plan(path: Path) -> list[dict]:
    """Reuse the frozen corpus, delivery and source checks of the single-pair benchmark."""
    rows = read(path)["cases"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("请登记至少一组同题对照")
    cases, ids, questions = [], set(), set()
    required = {"id", "left", "right", "decision", "design", "baseline", "candidate", "scope"}
    for row in rows:
        if (not isinstance(row, dict) or set(row) - {"fact_review"} != required
                or not all(map(benchmark.filled, row.values()))):
            raise ValueError("请按示例填写完整的评测计划，包括两稿的范围与口径")
        cid = row["id"]
        if (not re.fullmatch(r"T[1-9]\d*", cid) or cid in ids or row["design"] not in DESIGNS
                or row["baseline"].strip() == row["candidate"].strip()):
            raise ValueError(f"{cid} 题号、实验类型或稿件标签无效")
        ids.add(cid)
        roots = [(path.parent / row[k]).resolve() for k in SIDES]
        data = benchmark.prepare(*roots, row["decision"])
        entries = [data["sides"][s]["analysis"] for s in SIDES]
        question = data["corpus"], "".join(entries[0]["question"].split())
        if question in questions:
            raise ValueError(f"{cid} 同一语料和问题不可重复计数")
        questions.add(question)
        if row["design"] in ("edit", "rebuild") and observation_ids(entries[0]) != observation_ids(entries[1]):
            raise ValueError(f"{cid} 两稿采用的观察记录不同，无法隔离改写效果")
        for folder, entry in zip(roots, entries):
            text = (folder / "report/research_report.md").read_text(encoding="utf-8")
            # A rendered reconstruction must not silently stand in for an edited passage.
            if analysis.render(entry).strip() not in text or analysis.verify_visible({row["decision"]: entry}, text):
                raise ValueError(f"{cid} 专题原句或顺序与可见终稿不一致，请复核原稿")
        prior = None
        if "fact_review" in row:
            prior = read(path.parent / row["fact_review"])
            benchmark.assess(data, prior)  # reject stale, unrelated or incomplete prior forms
        cases.append({"meta": {k: row[k] for k in required - set(SIDES)}, "data": data,
                      "prior": prior, "roots": roots})
    return cases


def reverse_order() -> bool:
    return bool(secrets.randbelow(2))


def binding(cases, order):
    return analysis.digest({"version": VERSION, "criteria": RATINGS, "order": order,
                            "inputs": [(c["meta"], c["data"], c["prior"]) for c in cases]})


def mapping(reverse):
    return dict(zip(LETTERS, SIDES[::-1] if reverse else SIDES))


def row_header(case):
    data = case["data"]
    return {"id": case["meta"]["id"], "cutoff": data["cutoff"], "scope": case["meta"]["scope"],
            "question": data["sides"]["left"]["analysis"]["question"], "registered": data.get("scope")}


def prepare(cases):
    order = {c["meta"]["id"]: reverse_order() for c in cases}
    token = binding(cases, order)
    key = {"token": token, "order": order}
    form = {"token": token, "reviewer": "", "mode": "", "cases": {}}
    packet = {"stage": "reader", "cases": []}
    for case in cases:
        cid = case["meta"]["id"]
        data = case["data"]
        match = mapping(order[cid])
        notes = benchmark.review_form(data)["sides"]
        form["cases"][cid] = {
            "ratings": {k: {"choice": "pending", "A": "", "B": "", "reason": ""} for k in RATINGS},
            "facts": {} if case["prior"] is not None else {letter: notes[side]["facts"] for letter, side in match.items()},
        }
        packet["cases"].append({**row_header(case), "sides": {
            letter: {"analysis": data["sides"][side]["analysis"]} for letter, side in match.items()}})
    return key, form, packet


def passages(entry):
    # Accept literal fragments from visible statements, not IDs, URLs or hidden comments.
    for token in MarkdownIt("commonmark").enable("table").parse(analysis.render(entry)):
        if token.type == "inline":
            yield "".join(c.content for c in token.children if c.type == "text")


def rate_pair(data, notes, match):
    if not isinstance(notes, dict) or set(notes) != set(RATINGS):
        raise ValueError("请保留全部四项评语，未评项填 pending")
    texts = {s: list(passages(data["sides"][s]["analysis"])) for s in SIDES}
    verdicts = {}
    for dimension, note in notes.items():
        if not isinstance(note, dict) or set(note) != {"choice", "reason", *LETTERS}:
            raise ValueError("评语需要判定、理由和两稿摘录栏")
        choice = note["choice"]
        if choice not in (*LETTERS, "tie", "unclear", "pending") or not all(isinstance(v, str) for v in note.values()):
            raise ValueError("请用 A、B、tie、unclear 或 pending 评阅")
        if choice != "pending" and not benchmark.filled(note["reason"]):
            raise ValueError("给出判断时须填写理由")
        if choice in LETTERS and texts["left"] == texts["right"]:
            raise ValueError("两稿专题完全相同，不能选出优胜稿")
        quotes = {}
        for letter, side in match.items():
            quote = note[letter].strip()
            if (choice in (*LETTERS, "tie") and not quote) or (quote and not any(quote in p for p in texts[side])):
                raise ValueError(f"{dimension} 的 {letter} 摘录须逐字定位到对应稿件")
            quotes[side] = quote
        verdicts[dimension] = {"choice": match.get(choice, choice), "reason": note["reason"], **quotes}
    return verdicts


def score(cases, key, form):
    order = key["order"]
    if (not isinstance(order, dict) or set(order) != {c["meta"]["id"] for c in cases}
            or not all(type(v) is bool for v in order.values())
            or key["token"] != binding(cases, order) or form["token"] != key["token"]
            or set(form["cases"]) != set(order)):
        raise ValueError("评阅表、顺序或参评稿件不匹配，请重新准备")
    if not benchmark.filled(form.get("reviewer")) or form.get("mode") not in MODES:
        raise ValueError("请说明评阅人和方式，已看过版本的作者请选择 self")
    output = {"stage": "result", "version": VERSION, "token": key["token"], "reviewer": form["reviewer"],
              "mode": form["mode"], "groups": {}, "cases": []}
    for case in cases:
        meta, data = case["meta"], case["data"]
        cid = meta["id"]
        answer = form["cases"][cid]
        match = mapping(order[cid])
        review = case["prior"]
        if review is not None:
            if answer["facts"] != {}:
                raise ValueError(f"{cid} 已绑定历史核验表，不能覆盖旧核验")
        else:
            if set(answer["facts"]) != set(LETTERS):
                raise ValueError(f"{cid} 请保留两稿的事实核对记录")
            review = benchmark.review_form(data)
            review["reviewer"] = form["reviewer"]
            for letter, side in match.items():
                review["sides"][side]["facts"] = answer["facts"][letter]
        audit = benchmark.assess(data, review)["evaluation"]
        ratings = rate_pair(data, answer["ratings"], match)
        group = output["groups"].setdefault(meta["design"], {k: dict.fromkeys(CHOICES, 0) for k in RATINGS})
        for dim, verdict in ratings.items():
            group[dim][verdict["choice"]] += 1
        sides = {s: {"analysis": data["sides"][s]["analysis"], "report": data["sides"][s]["report"],
                     "structure": data["sides"][s]["structure"], "audit": audit[s],
                     "label": meta[label]} for s, label in zip(SIDES, ("baseline", "candidate"))}
        output["cases"].append({**row_header(case), "sides": sides, "ratings": ratings,
                                "design": meta["design"], "decision": meta["decision"], "corpus": data["corpus"],
                                "prior_reviewer": review["reviewer"] if case["prior"] is not None else ""})
    return output


def html(data):
    env = Environment(loader=FileSystemLoader(Path(__file__).resolve().parents[1] / "templates"),
                      autoescape=True, undefined=StrictUndefined)
    # All external links are rendered separately, from validated source records.
    md = MarkdownIt("commonmark", {"html": False}).enable("table").disable(["image", "link", "autolink"])
    return env.get_template("field-trial.html.j2").render(
        **data, criteria=RATINGS, designs=DESIGNS, modes=MODES, choices=CHOICES, results=benchmark.RESULTS,
        dates=benchmark.DATES, scope_fields=benchmark.SCOPE_FIELDS, prose=lambda entry: md.render(analysis.render(entry)),
        url=benchmark.web_url, labels={"none": "未核对", "archive": "存档摘录", "original": "原文"})


def check_out(cases, folder):
    out = folder.resolve()
    if (any(out.is_relative_to(p) for case in cases for p in case["roots"])
            or (out.exists() and (not out.is_dir() or any(out.iterdir())))):
        raise ValueError("请使用两份课题之外的空目录，保留旧稿和已有评阅")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("prepare", "score"))
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--key", type=Path)
    parser.add_argument("--review", type=Path)
    args = parser.parse_args(argv)
    if ((args.step == "score" and not (args.key and args.review))
            or (args.step == "prepare" and (args.key or args.review))):
        parser.error("仅 score 需要同时提供 --key 和 --review")
    try:
        cases = load_plan(args.plan)
        check_out(cases, args.out)
        if args.step == "prepare":
            key, form, packet = prepare(cases)
            files = {"trial-key.json": key, "trial-form.json": form, "trial-reader.html": html(packet)}
        else:
            result = score(cases, read(args.key), read(args.review))
            files = {"trial-result.html": html(result), "trial-result.json": result}
        args.out.mkdir(parents=True, exist_ok=True)
        for name, value in files.items():
            with (args.out / name).open("x", encoding="utf-8") as f:
                f.write(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2) + "\n")
            print(args.out / name)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
