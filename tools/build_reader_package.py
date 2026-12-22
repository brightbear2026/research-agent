#!/usr/bin/env python3
"""build_reader_package.py — 把两份报告做成匿名的读者对读包（PDF + 问卷）。

用法:
  uv run python -m tools.build_reader_package --out <目录> --title "<中性标题>" \
      --questions <baseline.json> \
      --draft A=<report.md>[@<项目根>] --draft B=<report.md>[@<项目根>]

- 两份稿子写入相同的中性标题和副标题，去掉生成日期，读者无法从版式判断新旧。
- PDF 用真实 Chromium 打印，图片按项目相对路径解析，读者不需要拿到 images/。
- 输出 稿A.pdf、稿B.pdf、读者问卷.md（发给读者）和 说明.md（含映射，不要发给读者）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from tools.browser_runtime import launch_chromium
from tools.render_html import TEMPLATE_DIR, render, split_frontmatter

SUBTITLE = "内部评审稿"


def neutralize(md_path: Path, root: Path, label: str, title: str) -> tuple[Path, Path]:
    meta, body = split_frontmatter(md_path.read_text(encoding="utf-8"))
    meta.update({"title": title, "subtitle": SUBTITLE, "research_topic": title})
    for key in ("created_date", "version", "target_audience"):
        meta.pop(key, None)
    out_dir = md_path.parent
    tmp_md = out_dir / f"_reader_{label}.md"
    tmp_html = out_dir / f"_reader_{label}.html"
    tmp_md.write_text(
        "---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False) + "---\n" + body,
        encoding="utf-8",
    )
    render(tmp_md, tmp_html, root, TEMPLATE_DIR / "report.html.j2")
    return tmp_md, tmp_html


def print_pdf(html_path: Path, pdf_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = launch_chromium(p)
        page = browser.new_page()
        page.goto(html_path.resolve().as_uri(), wait_until="load", timeout=60_000)
        try:
            page.wait_for_load_state("networkidle", timeout=15_000)
        except Exception:
            pass  # 外链图表脚本不可达时按静态内容打印
        page.pdf(path=str(pdf_path), format="A4", print_background=True,
                 margin={"top": "12mm", "bottom": "14mm", "left": "12mm", "right": "12mm"})
        browser.close()


def load_questions(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    # questions_reader 是给读者看的白话版；questions 是登记的原始题，供计分对照。
    questions = (data.get("questions_reader") or data.get("questions")) if isinstance(data, dict) else data
    if not questions:
        sys.exit("✗ 题目文件里没有 questions_reader 或 questions")
    return [str(q) for q in questions]


def write_package(out: Path, title: str, labels: list[str], questions: list[str]) -> None:
    numbered = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))
    for name, seq in (("顺序" + "".join(labels), labels), ("顺序" + "".join(reversed(labels)), list(reversed(labels)))):
        (out / f"读者问卷-{name}.md").write_text(
            f"# 《{title}》阅读记录\n\n"
            "请按下面的顺序阅读两份稿子。每读完一份再回答一次下面的问题，"
            "不要回看另一份，也不要讨论。请记录每份稿子的开始和结束时间。\n\n"
            f"## 稿件顺序：{' → '.join('稿' + l for l in seq)}\n\n"
            + "".join(
                f"## 稿{label}\n\n开始时间：____  结束时间：____\n\n{numbered}\n\n"
                "读完后，用一两句话写下：这份稿子最让你记得住的判断是什么？\n\n> \n\n"
                for label in seq
            )
            + "## 其他\n\n两份稿子各有什么让你读不下去或看不懂的地方？（可选）\n",
            encoding="utf-8",
        )
    (out / "说明.md").write_text(
        f"# 对读包说明（不要发给读者）\n\n"
        f"- 稿{labels[0]} 和 稿{labels[1]} 的映射见下方生成记录。\n"
        f"- 读者 1 发 稿{labels[0]}、稿{labels[1]} 和《读者问卷-顺序{labels[0]}{labels[1]}.md》；"
        f"读者 2 发同样的两份 PDF 和《读者问卷-顺序{labels[1]}{labels[0]}.md》。\n"
        "- 只发 PDF 和对应顺序的问卷。不要发项目目录、Markdown 原稿或本文件。\n"
        "- 评分要点在 test-results.md，读者交回后按要点逐题计分并记录用时。\n",
        encoding="utf-8",
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="生成匿名读者对读包")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--title", required=True, help="两份稿子共用的中性标题")
    ap.add_argument("--questions", required=True, help="含 questions 列表的 JSON")
    ap.add_argument("--draft", action="append", required=True, metavar="LABEL=md[@root]")
    args = ap.parse_args()

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    questions = load_questions(Path(args.questions))
    labels: list[str] = []
    for spec in args.draft:
        label, _, rest = spec.partition("=")
        md_part, _, root_part = rest.partition("@")
        md_path = Path(md_part).resolve()
        root = Path(root_part).resolve() if root_part else md_path.parent.parent
        labels.append(label)
        tmp_md, tmp_html = neutralize(md_path, root, label, args.title)
        try:
            print_pdf(tmp_html, out / f"稿{label}.pdf")
        finally:
            tmp_md.unlink(missing_ok=True)
            tmp_html.unlink(missing_ok=True)
        size = (out / f"稿{label}.pdf").stat().st_size
        print(f"  ✓ 稿{label}.pdf ← {md_path} ({size // 1024} KB)")

    write_package(out, args.title, labels, questions)
    mapping = "\n".join(f"- 稿{label} ← {Path(s.partition('=')[2].partition('@')[0]).resolve()}"
                        for label, s in zip(labels, args.draft))
    with (out / "说明.md").open("a", encoding="utf-8") as f:
        f.write("\n## 生成记录\n\n" + mapping + "\n")
    print(f"\n输出目录: {out}")


if __name__ == "__main__":
    main()
