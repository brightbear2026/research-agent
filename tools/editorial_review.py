"""A reader's view of each original question, before and after editing.

Recompute the view from the two manuscripts in the existing review packet.
Similar wording is not a failure. The editor may retain it with a specific reason.
"""
from __future__ import annotations

import re
import unicodedata

if __package__:
    from . import question_alignment, synthesis
else:
    import question_alignment
    import synthesis


def _words(text):
    # Formatting, footnote renumbering, titles and punctuation are not a rewrite.
    text = re.sub(r"\[\d+\]", "", unicodedata.normalize("NFKC", text))
    return "".join(ch for ch in text if ch.isalnum())


def _key(paragraphs):
    return _words("".join(paragraphs))


def inspect(brief, baseline, final):
    before, _ = synthesis._passages(baseline, brief, reader_only=True)
    after, _ = synthesis._passages(final, brief, reader_only=True)
    notes = synthesis.summary_notes(final)
    report = {}
    for key, link in brief["question_map"].items():
        question = brief["questions"][int(key[1:])-1]
        title = synthesis.question_key(question)
        report[key] = {
            "question": question,
            "probe": synthesis.INTENTS[link["intent"]][0],
            "unchanged": _key(before[key]) == _key(after[key]),
            "before": before[key][:1],
            "passages": after[key],
            "signals": [note for name, note in notes if name == title],
        }
        if "question_understanding" in brief:
            check = question_alignment.inspect(brief["question_understanding"][key], after[key])
            report[key]["alignment"] = check
            report[key]["signals"].extend(question_alignment.prompts(check))
    return report


def prepare(form, view):
    for key, check in view.items():
        fields = {"unchanged": check["unchanged"], "why": "",
                  "checks": [{"prompt": note, "passage": "", "reason": ""} for note in check["signals"]]}
        if check["unchanged"]:
            fields["keep_reason"] = ""
        intent = form["originals"][key]["context"]["intent"]
        if intent in ("compare", "design", "evaluate", "forecast"):
            fields["implication"] = ""
        form["originals"][key]["editorial"] = fields


def _reason(value):
    return (synthesis._text(value) and len(_words(value)) >= 6
            and _words(value) not in {"已经检查通过", "已核查无问题", "确认无需修改"})


def validate(form, view, result):
    """Check the supplied passages, never infer the truth of the editor's answers."""
    retained, seen = [], set()
    for key, check in view.items():
        row = form["originals"][key]
        if row.get("status") == "rework":  # synthesis.validate has already requested revision.
            continue
        edit = row.get("editorial")
        if not isinstance(edit, dict) or edit.get("unchanged") is not check["unchanged"]:
            raise ValueError(f"{key} 总编辑复核与稿件不符，请重新对照组装稿和终稿")
        passages = check["passages"]
        quotes = [row.get("answer"), edit.get("why"), row.get("limit")]
        if row["context"]["intent"] in ("compare", "design", "evaluate", "forecast"):
            quotes.append(edit.get("implication"))
        if not all(synthesis._anchor(q, passages) and len(_words(q)) >= 4 for q in quotes):
            raise ValueError(f"{key} 请从本题读者正文分别摘录回答、理由 why、限制和表中要求的含义 implication")
        if "alignment" in check:
            question_alignment.verify_answer(key, row["context"]["understanding"], row, check["alignment"])
        words = [_words(q) for q in quotes]
        if any(a in b or b in a for i, a in enumerate(words) for b in words[:i]):
            raise ValueError(f"{key} 回答、理由、限制与含义不能反复摘录同一段话，请分别指出依据")
        if check["unchanged"]:
            reason = edit.get("keep_reason")
            if (not _reason(reason) or _words(reason) in seen or _words(reason) in words):
                raise ValueError(f"{key} 题下文字沿用组装稿，请在 keep_reason 说明本题为何可以保留原文")
            retained.append(key)
            seen.add(_words(reason))
        checks = edit.get("checks")
        if not isinstance(checks, list) or len(checks) != len(check["signals"]):
            raise ValueError(f"{key} 摘要复核提示不全，请逐项处理")
        for item, prompt in zip(checks, check["signals"], strict=True):
            if (not isinstance(item, dict) or item.get("prompt") != prompt
                    or not synthesis._anchor(item.get("passage"), passages)
                    or not _reason(item.get("reason"))):
                raise ValueError(f"{key} 请改稿，或引用本题原句并解释保留理由。{prompt}")
    result["editorial"] = {"retained": retained, "questions": len(view),
                           "signals": sum(len(c["signals"]) for c in view.values())}
