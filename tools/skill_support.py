"""Opt-in probes and offline SVG export for explicitly selected local skills."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET

if __package__:
    from .diagram_assets import validate_diagram_html
else:
    from diagram_assets import validate_diagram_html


# Only run trusted scripts explicitly supplied by the operator, never a path from
# a topic, a generated manifest, a downloaded source or the process working dir.
def _run(skill: Path, filename: str, *args: str, lines: list[str] | None = None):
    root = skill.expanduser().resolve()
    script = (root / "scripts" / filename).resolve()
    if not (root / "SKILL.md").is_file() or not script.is_relative_to(root) or not script.is_file():
        raise ValueError(f"所选目录缺少 SKILL.md 或 scripts/{filename}")
    command = [sys.executable, "-I"]
    if lines is not None:
        command.extend(["-c", (
            "import json,runpy,sys; m=runpy.run_path(sys.argv[1]); "
            "print(json.dumps([h[:5] for h in m['scan'](json.load(sys.stdin),0,False)]))"
        )])
    with tempfile.TemporaryDirectory() as cwd:
        try:
            proc = subprocess.run([*command, str(script), *args], cwd=cwd, timeout=20,
                                  text=True, encoding="utf-8", capture_output=True,
                                  input=json.dumps(lines) if lines is not None else "")
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"{filename} 运行超时") from exc
    if proc.returncode and not (filename == "verify_geometry.py" and proc.returncode == 1 and
                                re.search(r"Summary: .* [1-9]\d* finding\(s\)\.", proc.stdout)):
        raise ValueError(f"{filename} 运行失败，退出码 {proc.returncode}")
    return proc.stdout


def writing_notes(skill: Path, lines: list[tuple[str, str]], protected: set[str]) -> list[str]:
    if __package__:
        from .terminology import _pattern
    else:
        from terminology import _pattern
    terms = _pattern(protected) if protected else None
    prose = []
    for _, line in lines:
        if terms:
            line = terms.sub(" ", line)
        prose.append(re.sub(r"(?<=\d)[×—](?=\d)", " ", line))
    hits = json.loads(_run(skill, "lint_redlines.py", lines=prose))
    if not isinstance(hits, list):
        raise ValueError("写作检查结果格式异常")
    notes = {}
    for hit in hits:
        if not (isinstance(hit, list) and len(hit) == 5 and type(hit[3]) is int and
                1 <= hit[3] <= len(lines) and isinstance(hit[4], str) and hit[4] in prose[hit[3]-1]):
            raise ValueError("写作检查返回无效行号或词条")
        _, rule, label, index, word = hit
        loc = lines[index-1][0]
        advice = "保留原有证据限制，按语境决定是否改写" if rule == "16" else "核对表达，勿改动事实或原话"
        notes[loc, word] = f"{loc} “{word}” {label}。{advice}"
    return list(notes.values())


def _canvas_notes(root: ET.Element) -> list[str]:
    # Only test absolute anchors in the root coordinate system. Font metrics,
    # CSS layout, transformed text and nested viewports require visual review.
    x, y, width, height = map(float, re.split(r"[\s,]+", root.get("viewBox", "").strip()))
    if width <= 0 or height <= 0 or not all(map(math.isfinite, (x, y, width, height))):
        raise ValueError("viewBox 尺寸无效")
    notes = []
    def visit(node):
        tag = node.tag.split("}")[-1]
        if (tag in {"svg", "defs", "symbol", "clipPath", "mask", "marker", "pattern"}
                or "transform" in node.attrib or "transform" in node.get("style", "")):
            return
        if tag == "text" and "x" in node.attrib and "y" in node.attrib:
            try:
                px, py = float(node.get("x")), float(node.get("y"))
            except ValueError:
                return
            if not (x <= px <= x + width and y <= py <= y + height):
                notes.append(f"文字定位点在画布外 ({px:g}, {py:g})")
        for child in node:
            visit(child)
    if "transform" not in root.attrib:
        for child in root:
            visit(child)
    return notes


def _parse_svg(svg: str) -> ET.Element:
    if re.search(r"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet|@import|url\(\s*['\"]?(?!#)[^'\")\s]", svg, re.I):
        raise ValueError("导出图含外部资源或不支持的引用")
    try:
        doc = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise ValueError("导出图不是完整的 SVG") from exc
    if doc.tag != "{http://www.w3.org/2000/svg}svg":
        raise ValueError("导出图缺少 SVG 根元素或命名空间")
    for node in doc.iter():
        if node.tag.split("}")[-1].lower() in {"script", "foreignobject", "iframe", "animate", "set", "image", "object"}:
            raise ValueError("离线导出只支持静态矢量图")
        for attr, val in node.attrib.items():
            name = attr.split("}")[-1].lower()
            if name.startswith("on") or (name in {"href", "src", "base"} and not val.strip().startswith("#")):
                raise ValueError("导出图含事件或外部引用")
    return doc


def export_svg(skill: Path, source: Path, output: Path) -> list[str]:
    if output.suffix.lower() != ".svg" or source.suffix.lower() != ".html":
        raise ValueError("请指定 HTML 源稿与新的 .svg 文件")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"输出路径已存在 {output}")
    with tempfile.TemporaryDirectory() as tmp:
        original = Path(tmp) / "diagram.html"
        original.write_bytes(source.read_bytes())
        if errors := validate_diagram_html(original):
            raise ValueError(" / ".join(errors))
        geometry = _run(skill, "verify_geometry.py", str(original))
        if not re.search(r"Summary: 1 file\(s\) checked, \d+ finding\(s\)\.", geometry):
            raise ValueError("无法确认几何检查是否完成")
        notes = [s.replace(str(original), source.name) for s in geometry.splitlines()
                 if s.strip() and not s.startswith("Summary:")]
        target = Path(tmp) / "out.svg"
        _run(skill, "export_svg.py", str(original), str(target), "--system-fonts")
        svg = target.read_text(encoding="utf-8")
        doc = _parse_svg(svg)
        count = len(re.findall(r"<(?:\w+:)?text\b", original.read_text(encoding="utf-8")))
        if sum(1 for _ in doc.iter("{http://www.w3.org/2000/svg}text")) != count:
            raise ValueError("导出后文字元素数量变化，请核对源稿")
        notes.extend(_canvas_notes(doc))
        with output.open("x", encoding="utf-8") as f:
            f.write(svg)
        return notes


def main():
    p = argparse.ArgumentParser(description="仅从显式指定的受信目录试运行可选工具，不自动安装")
    p.add_argument("--writing-skill", type=Path)
    p.add_argument("--diagram-skill", type=Path)
    p.add_argument("--export", nargs=2, type=Path, metavar=("INPUT.html", "OUTPUT.svg"))
    args = p.parse_args()
    if args.export and not args.diagram_skill:
        p.error("--export 需要 --diagram-skill")
    result = {"writing": "内置术语和中文检查", "diagram": "内置关系图和可编辑源稿"}
    failed = False
    if args.writing_skill:
        try:
            notes = writing_notes(args.writing_skill, [("sample", "本方案旨在赋能用户。")], set())
            if not notes:
                raise ValueError("未识别示例中的套话")
            result["writing"] = "中文样句检查通过"
        except (OSError, ValueError) as exc:
            failed = True
            result["writing_error"] = str(exc)
    if args.diagram_skill:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                if args.export:
                    src, dst = args.export
                else:
                    src, dst = Path(tmp) / "demo.html", Path(tmp) / "demo.svg"
                    src.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 100" '
                                   'role="img" aria-labelledby="t d"><title id="t">测试</title>'
                                   '<desc id="d">确认文字和箭头</desc><text x="10" y="40">甲</text>'
                                   '<path d="M50 35H130l-8 -5M130 35l-8 5" stroke="black"/>'
                                   '<text x="150" y="40">乙</text></svg>', encoding="utf-8")
                result["review"] = export_svg(args.diagram_skill, src, dst)
                result["diagram"] = "已导出 SVG" if args.export else "离线 SVG 样图导出通过"
        except (ValueError, OSError) as exc:
            failed = True
            result["diagram_error"] = str(exc)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
