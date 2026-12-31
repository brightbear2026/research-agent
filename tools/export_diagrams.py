"""Export existing, cited relationship tables as editable draw.io pages and D2 files.

All outputs come from the same parsed rows. The optional local renderer receives
generated code only, never an executable, command or file supplied by the study.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import math
import shutil
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET

if __package__:
    from . import relationship_visuals as rel, visual_model
    from .render_html import split_frontmatter, load_csv_dicts
else:
    import relationship_visuals as rel
    import visual_model
    from render_html import split_frontmatter, load_csv_dicts

INK, GREEN, AMBER, GRAY = "#173C36", "#206258", "#964424", "#536666"
DASHES = {"控制面", "待验证", "观察相关", "返回", "通知"}


def find_d2():
    name = "d2.exe" if sys.platform == "win32" else "d2"
    local = Path(sys.executable).parent / name
    return str(local) if local.is_file() else shutil.which(name)


def _color(mode):
    return AMBER if mode in {"控制面", "待验证", "通知"} else GRAY if mode in {"观察相关", "返回"} else GREEN


def _quote(text):
    # D2 single-quoted strings disable interpolation. Disallow line continuation.
    if not text.isprintable() or text.endswith("\\"):
        raise ValueError(f"图中文字含控制字符或行末反斜杠：{text!r}")
    return "'" + text.replace("'", "''") + "'"


def _edges(view):
    return [(*r, "交付") if len(r) == 3 else r for r in view.rows]


def _source(view):
    return "依据 " + " ".join(f"[{r}]" for r in view.refs)


def d2_source(view):
    edges = _edges(view)
    names = list(dict.fromkeys(k for a, b, *_ in edges for k in (a, b)))
    control = {a for a, _, _, mode in edges if mode == "控制面"}
    seq = view.kind == "时序图"
    ids = {label: f"n{i}" for i, label in enumerate(names)}
    _quote(view.title)
    lines = [f"# {view.kind} · {view.title} · {_source(view)}",
             "layout: sequence" if seq else "direction: right"]
    if control:
        # Orthogonal routing keeps labels apart when many policies target a single gateway.
        lines.append("vars: {d2-config: {layout-engine: elk}}")
    for group in (["policy", "business"] if control else [""]):
        if group:
            title = "控制面" if group == "policy" else "数据面"
            lines.append(f"{group}: '{title}' " + '{\n  style.fill: "#F6F8F7"')
        for label, key in ids.items():
            if group and (label in control) != (group == "policy"):
                continue
            color = AMBER if label in control else GREEN
            lines.append(("  " if group else "") + f"{key}: {_quote(label)} " +
                         '{style: {fill: "#FFFFFF"; stroke: "' + color +
                         '"; font-color: "' + INK + '"; border-radius: 2}}')
            if group:
                ids[label] = f"{group}.{key}"
        if group:
            lines.append("}")
    for a, b, label, mode in edges:
        arrow = "--" if mode == "观察相关" else "->"
        if view.kind == "因果图" or mode == "通知":
            label = f"{label} · {mode}"
        line = f"{ids[a]} {arrow} {ids[b]}: {_quote(label)}"
        dash = "; stroke-dash: 4" if mode in DASHES else ""
        lines.append(line + ' {style: {stroke: "' + _color(mode) +
                     '"; font-color: "' + INK + '"' + dash + '}}')
    return "\n".join(lines) + "\n"


def _vertex(root, ident, text, style, x, y, w, h):
    cell = ET.SubElement(root, "mxCell", id=ident, value=text, vertex="1", parent="1",
                         style="html=0;whiteSpace=wrap;fontFamily=Helvetica;" + style)
    ET.SubElement(cell, "mxGeometry", x=str(x), y=str(y), width=str(w), height=str(h),
                  attrib={"as": "geometry"})


def _line(root, ident, text, src, dst, style, points=()):
    cell = ET.SubElement(root, "mxCell", id=ident, value=text, edge="1", parent="1",
                         source=src, target=dst, style="html=0;rounded=0;fontSize=14;" + style)
    geo = ET.SubElement(cell, "mxGeometry", relative="1", attrib={"as": "geometry"})
    if points:
        # Place the label at the planned first span, even on a long connection crossing columns.
        lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
        center = lengths[0] + (lengths[1] / 2 if len(points) > 3 else 0)
        geo.set("x", str(2 * center / sum(lengths) - 1))
        path = ET.SubElement(geo, "Array", attrib={"as": "points"})
        for x, y in points[1:-1]:
            ET.SubElement(path, "mxPoint", x=str(x+40), y=str(y+72))


def drawio_page(document, view):
    """Reuse offline reader geometry. Draw.io gets editable cells, not a flattened image."""
    kind = rel.KINDS[view.kind]
    edges = _edges(view)
    seq = kind == "sequence"
    routes = {}
    w, h, svg = rel._sequence(edges) if seq else rel._network(kind, edges, routes_out=routes)
    shapes = ET.fromstring(f"<svg>{svg}</svg>")
    page = ET.SubElement(document, "diagram", id=f"v{view.number}", name=f"{view.number:02d} {view.title}")
    model = ET.SubElement(page, "mxGraphModel", pageWidth=str(w+80), pageHeight=str(h+152),
                          grid="0", page="1", background="#FFFFFF")
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", id="0")
    ET.SubElement(root, "mxCell", id="1", parent="0")
    text = f"text;strokeColor=none;fillColor=none;align=left;fontColor={INK};"
    _vertex(root, "title", view.title, text+"fontSize=19;fontStyle=1;", 40, 6, w, 62)
    _vertex(root, "refs", f"{view.kind}   ·   {_source(view)}",
            text+"fontSize=14;", 40, h+87, w, 40)
    if shapes.find('rect[@class="rel-zone"]') is not None:
        _vertex(root, "zone", "控制面", text+"fillColor=#F3F6F4;verticalAlign=top;fontSize=14;",
                40, 72, w, 166)
        _vertex(root, "data", "数据面", text+"fontSize=14;", 40, 241, w, 30)
    ids, geometry = {}, {}
    for i, node in enumerate(shapes.findall("g[@data-node]")):
        name = node.get("data-node")
        rect = node.find("rect")
        x, y, width, height = (int(rect.get(k)) for k in ("x", "y", "width", "height"))
        x, y = x + 40, y + 72
        ids[name] = f"n{i}"
        geometry[name] = (x-40, y-72, width, height)
        fill, font = (GREEN, "#FFFFFF") if "shared" in node.get("class") else ("#FFFFFF", INK)
        _vertex(root, ids[name], name,
                f"fontStyle=1;fontSize=15;fillColor={fill};fontColor={font};strokeColor={GREEN};",
                x, y, width, height)
        if seq:
            _vertex(root, f"life{i}", "", "fillColor=none;strokeColor=none;", x+width//2-1, 124, 2, h-62)
            _line(root, f"guide{i}", "", ids[name], f"life{i}",
                  f"strokeColor={GRAY};dashed=1;endArrow=none;exitX=0.5;exitY=1;entryX=0.5;entryY=1;")
    for i, (a, b, label, mode) in enumerate(edges):
        src, dst = ids[a], ids[b]
        style = f"strokeColor={_color(mode)};strokeWidth=1.6;fontColor={INK};labelBackgroundColor=#FFFFFF;"
        style += "endArrow=none;" if mode == "观察相关" else "endArrow=block;"
        if mode in DASHES:
            style += "dashed=1;"
        points = []
        if seq:
            y = (112 + i*66 - 52)/(h-62)
            src, dst = "life"+src[1:], "life"+dst[1:]
            style += f"exitX=0.5;entryX=0.5;exitY={y};entryY={y};exitPerimeter=0;entryPerimeter=0;verticalAlign=bottom;"
            edge = shapes.find(f'g[@data-edge="{i}"]')
            message = "\n".join(t.text for t in edge.findall('text[@class="rel-action"]'))
            label = f"{i+1:02d}  {message}" + ("（通知）" if mode == "通知" else "")
        else:
            points = routes[i]
            _, sy, _, sh = geometry[a]
            tx, ty, tw, th = geometry[b]
            style += "exitPerimeter=0;entryPerimeter=0;"
            if mode == "控制面":
                style += f"exitX=0.5;exitY=1;entryX={(points[-1][0]-tx)/tw};entryY=0;"
            else:
                style += f"exitX=1;exitY={(points[0][1]-sy)/sh};entryX=0;entryY={(points[-1][1]-ty)/th};"
            if kind == "causal":
                label += " · " + mode
        _line(root, f"e{i}", label, src, dst, style, points)


def _render(executable, source, view):
    for fmt in ("svg", "png"):
        target = source.with_suffix("."+fmt)
        done = subprocess.run([executable, "--pad=32", f"--title={view.title}",
                               f"--description={_source(view)}", source.name, target.name],
                              cwd=source.parent, capture_output=True, text=True, timeout=45)
        if done.returncode or not target.is_file() or not target.stat().st_size:
            raise ValueError(f"D2 未能生成 {target.name}：{done.stderr[-500:]}")
        if fmt == "svg":
            if not ET.parse(target).getroot().tag.endswith("svg"):
                raise ValueError(f"SVG 文件异常：{target.name}")
        else:
            from PIL import Image
            with Image.open(target, formats=["PNG"]) as img:
                img.verify()


def export(root, dest, *, render=False):
    root = root.resolve()
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"输出目录已存在，为保护手工修改请指定其他目录：{dest}")
    exe = find_d2() if render else None
    if render and not exe:
        raise ValueError("未找到 D2，请安装 D2 0.12.1 或更高版本，或去掉 --render 导出可编辑源文件")
    md, csv = root/"report/research_report.md", root/"data/citations.csv"
    if not all(p.resolve().is_relative_to(root) for p in (md, csv)):
        raise ValueError("报告或来源索引越界")
    body = split_frontmatter(md.read_text(encoding="utf-8"))[1]
    sources = {}
    for row in load_csv_dicts(csv):
        key = row.get("id")
        if not key or key in sources or not row.get("title", "").strip():
            raise ValueError(f"引用表中的编号重复、缺失或缺少标题：{key}")
        sources[key] = row
    visual_model.verify(root, body, sources)
    views = list(visual_model.relations(body, sources))
    if not views:
        raise ValueError("没有可导出的架构图、时序图、产业链图或因果图")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        folder = Path(temp)/"figures"
        folder.mkdir()
        document = ET.Element("mxfile", host="research-agent", compressed="false")
        index = []
        for view in views:
            drawio_page(document, view)
            path = folder/f"figure-{view.number:02d}.d2"
            path.write_text(d2_source(view), encoding="utf-8")
            if render:
                _render(exe, path, view)
            index.append({"number": view.number, "kind": view.kind, "title": view.title,
                          "sources": [{"id": ref, "title": sources[ref]["title"],
                                       "url": sources[ref].get("url", "")} for ref in view.refs],
                          "rows": view.rows})
        ET.ElementTree(document).write(folder/"diagrams.drawio", encoding="utf-8", xml_declaration=True)
        (folder/"index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        folder.rename(dest)
    return len(views)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("output", type=Path, help="新建的输出目录")
    parser.add_argument("--render", action="store_true", help="同时用本地 D2 生成 SVG 和 PNG")
    args = parser.parse_args()
    try:
        count = export(args.root, args.output, render=args.render)
    except (ValueError, OSError, ET.ParseError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"✗ {exc}\n")
    print(f"✓ 导出 {count} 幅关系图到 {args.output}")


if __name__ == "__main__":
    main()
