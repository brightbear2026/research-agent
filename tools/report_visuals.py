"""Render cited Markdown tables as offline graphics. The table is the data source."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from html import escape
import re
from unicodedata import east_asian_width

from markdown_it import MarkdownIt
from markdown_it.rules_block.table import escapedSplit
from markdown_it.token import Token

if __package__:
    from . import relationship_visuals
else:
    import relationship_visuals

KINDS = {**relationship_visuals.KINDS, "证据矩阵": "matrix", "流向图": "flow", "瀑布图": "waterfall", "对比图": "bars", "趋势图": "trend", "决策图": "decision"}
MARK = re.compile(r"^\*\*(" + "|".join(KINDS) + r")\*\*\s*(.*)$", re.S)
CAPTION = re.compile(r"([^<>\[\]\n]+?)\s*((?:\[\d{1,4}\])+)$")
NUMBER = re.compile(r"[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
UNIT = re.compile(r".+[（(]([^()（）]{1,12})[）)]$")


def _blocks(tokens, text):
    """Use block tokens so code examples, quotes and ordinary tables are left alone."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for i, t in enumerate(tokens):
        if t.type != "paragraph_open" or t.level != 0:
            continue
        marker = MARK.fullmatch(tokens[i + 1].content)
        if not marker:
            continue
        name, caption = marker.groups()
        if i + 3 >= len(tokens) or tokens[i + 3].type != "table_open":
            # Older reports may use a bold architecture label above an image or Mermaid block.
            if name in relationship_visuals.KINDS:
                continue
            raise ValueError(f"{name} 标题下应紧接一张 Markdown 数据表")
        rows = []
        for j in range(i + 4, len(tokens)):
            token = tokens[j]
            if token.type == "tr_open":
                # MarkdownIt silently discards extra cells. Fail before plotting a shifted value.
                if rows:
                    line = lines[token.map[0]].strip()
                    cells = escapedSplit(line)
                    if cells[0] == "":
                        cells.pop(0)
                    if cells and cells[-1] == "":
                        cells.pop()
                    if len(cells) != len(rows[0]):
                        raise ValueError(f"{name} 第 {len(rows)} 行的列数与表头不符")
                rows.append([])
            elif token.type == "inline":
                if any(c.type != "text" or re.search(r"\[\d+\]", c.content) for c in token.children):
                    raise ValueError(f"{name} 单元格请用纯文本，出处放在图题末尾")
                rows[-1].append("".join(c.content for c in token.children).strip())
            elif token.type == "table_close":
                yield i, j, name, caption, rows
                break


def validate(text, citations):
    """Validate marked charts against the resolved chapter references before writing files."""
    illustrate(MarkdownIt("commonmark", {"html": True}).enable("table"), text, citations)


def signatures(text):
    """Preserve the relation between each row, unit and source when editing."""
    if not any(f"**{label}**" in text for label in KINDS):
        return []
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(text)
    return [[kind, re.findall(r"\[\d+\]", title), rows] for _, _, kind, title, rows in _blocks(tokens, text)]


def _number(raw):
    if not NUMBER.fullmatch(raw) or len(raw) > 19:
        raise ValueError(f"需要明确数值，不能把缺失、区间或混合单位画成单点：{raw[:40]}")
    return Decimal(raw.replace(",", "").replace("−", "-"))


def _fmt(value):
    label = format(value, ",f")
    return label.rstrip("0").rstrip(".") if "." in label else label


def _width(text):
    return sum(2 if east_asian_width(c) in "WFA" else 1 for c in text)


def _label(x, y, text, cls="", anchor="middle"):
    return (f'<text x="{x:.2f}" y="{y:.2f}" text-anchor="{anchor}" class="{cls}">'
            f'{escape(str(text))}</text>')


def _flow(headers, rows, values, w):
    """A bipartite flow. Both marginal totals and the bands come from the same rows."""
    if any(v <= 0 for v in values):
        raise ValueError("流量必须大于零")
    pairs = [tuple(row[:2]) for row in rows]
    if len(set(pairs)) != len(pairs):
        raise ValueError("相同流向请先按同一口径合并")
    totals = [defaultdict(Decimal), defaultdict(Decimal)]
    for pair, amount in zip(pairs, values):
        for side in (0, 1):
            totals[side][pair[side]] += amount
    counts = [len(side) for side in totals]
    if max(counts) > 5 or max(counts) < 2:
        raise ValueError("流向图每侧最多五组，至少一侧需要分流或汇合")
    mobile = w < 500
    margin = 108 if mobile else 166
    x, end = margin, w - margin
    gap = 54 if mobile else 63
    area = 164 if mobile else 210
    scale = area / float(sum(values))
    h = 64 + area + (max(counts) - 1) * gap
    tracks, blocks, labels = [], [], []
    starts = []
    for side, items in enumerate(totals):
        a = "start" if side else "end"
        tx = end + 15 if side else x - 15
        labels.append(_label(tx, 19, headers[side], "axis", a))
        y = 42 + (max(counts) - len(items)) * gap / 2
        starts.append({})
        for node, value in items.items():
            starts[side][node] = y
            size = float(value) * scale
            blocks.append(f'<rect x="{end if side else x-7}" y="{y:.3f}" width="7" height="{size:.3f}"/>')
            mid = y + size/2
            labels.extend([_label(tx, mid-4, node, "node", a), _label(tx, mid+18, _fmt(value), "number", a)])
            y += size + gap
    # Stack each node's outgoing bands in the opposite column's order.
    offsets = [{}, {}]
    for side in (0, 1):
        for i in sorted(range(len(rows)), key=lambda i: starts[1-side][pairs[i][1-side]]):
            node = pairs[i][side]
            offsets[side][i] = starts[side][node]
            starts[side][node] += float(values[i]) * scale
    centers = []
    for i, ((left, right), raw) in enumerate(zip(pairs, values)):
        y1, y2 = offsets[0][i], offsets[1][i]
        d = float(raw) * scale
        center = w/2
        mid = (y1+y2+d)/2
        centers.append(mid)
        path = (f"M{x},{y1:.3f} C{center},{y1:.3f} {center},{y2:.3f} {end},{y2:.3f} "
                f"v{d:.3f} C{center},{y2+d:.3f} {center},{y1+d:.3f} {x},{y1+d:.3f} Z")
        tracks.append(f'<path class="band band-{i%3}" d="{path}"><title>{escape(left)} → '
                      f'{escape(right)}　{_fmt(raw)}</title></path>')
    for i, cy in enumerate(centers):
        if all(i == j or abs(cy-y) > 24 for j, y in enumerate(centers)):
            labels.append(_label(w/2, cy+5, _fmt(values[i]), "weight"))
    return h, "".join(tracks + blocks + labels)


def _plot(kind, rows, values, w):
    mobile = w < 500
    if kind == "waterfall":
        if len(rows) < 3 or sum(values[:-1]) != values[-1]:
            raise ValueError("瀑布图需满足起点加上各项带符号变化等于终点")
        running = [sum(values[:i]) for i in range(1, len(rows))]
        if min(running) < 0:
            raise ValueError("瀑布图暂不支持累计值穿过零点")
        maximum = max(running)
    else:
        if min(values) < 0:
            raise ValueError("对比图和趋势图需要非负值")
        maximum = max(values)
    if maximum <= 0:
        raise ValueError("全零数据请保留原表")
    if kind == "bars":
        start = 108 if mobile else 192
        out = []
        for i, (row, amount) in enumerate(zip(rows, values)):
            y = 12 + i * 42
            length = float(amount/maximum) * (w-start-(82 if mobile else 118))
            out += [_label(start-12, y+14, row[0], "", "end"),
                    f'<rect x="{start}" y="{y}" width="{length:.2f}" height="18" class="measure-bar"/>',
                    _label(start+length+10, y+15, _fmt(amount), "value", "start")]
        return len(rows)*42+6, "".join(out)

    bottom = 198 if mobile else 234
    step = w/len(rows)
    def y(amount):
        return bottom - float(amount/maximum)*(bottom-42)

    out = [f'<path class="axis-line" d="M0 {bottom}H{w}"/>']
    if kind == "trend":
        dates = [r[0].removesuffix("年") for r in rows]
        if len(dates) < 3 or not all(re.fullmatch(r"\d{4}", d) for d in dates):
            raise ValueError("趋势图请用至少三个连续年份，其他时间粒度请用专业绘图工具")
        if any(int(b) != int(a)+1 for a,b in zip(dates, dates[1:])):
            raise ValueError("年份必须连续递增，避免跨缺口连线")
        points = " ".join(f"{step*(i+.5):.2f},{y(v):.2f}" for i,v in enumerate(values))
        out.append(f'<polyline class="series" points="{points}"/>')
    for i, (row, v) in enumerate(zip(rows, values)):
        x = step * (i+.5)
        display = _fmt(v)
        if kind == "waterfall":
            terminal = i in (0, len(rows)-1)
            a = Decimal(0) if terminal else running[i-1]
            b = a + v
            top = y(max(a, b))
            color = "total" if terminal else "rise" if v > 0 else "fall"
            width = step*.55
            out.append(f'<rect class="{color}" x="{x-width/2:.2f}" y="{top:.2f}" '
                       f'width="{width:.2f}" height="{abs(y(a)-y(b)):.2f}"/>')
            if not terminal:
                display = ("+" if v > 0 else "") + display.replace("-", "−")
            if i < len(rows)-1:
                out.append(f'<path class="bridge" d="M{x+width/2:.2f} {y(b):.2f}h{step-width:.2f}"/>')
        else:
            top = y(v)
            out.append(f'<circle cx="{x:.2f}" cy="{top:.2f}" r="5"/>')
        out.extend([_label(x, top-12, display, "value"), _label(x, bottom+26, row[0])])
    return bottom+42, "".join(out)


def _decision(rows):
    parts = ['<ol class="decision-path">']
    for i, (condition, yes, no) in enumerate(rows):
        last = i == len(rows)-1
        if (yes == "继续") == last or no == "继续":
            raise ValueError("决策图只有中间步骤满足时可填“继续”，其他分支须给出明确行动")
        parts.append(f'<li><div class="gate"><span>{i+1:02d}</span>{escape(condition)}</div>'
                     f'<div class="exit"><b>否</b>{escape(no)}</div>'
                     f'<div class="pass"><b>是</b>{escape(yes)}</div></li>')
    return "".join(parts) + "</ol>"


STATES = {
    "支持": "positive", "不符": "negative", "无法区分": "unknown", "证据不足": "unknown",
    "直接证据": "positive", "间接证据": "indirect", "来源自述": "indirect",
    "存在分歧": "negative", "不适用": "neutral", "待验证": "unknown",
}


def _matrix(headers, rows):
    """A categorical matrix. No invented score, ranking or missing-as-zero."""
    if not (3 <= len(headers) <= 6 and 2 <= len(rows) <= 12):
        raise ValueError("证据矩阵须有一个行标题、2 至 5 个对照列、2 至 12 行")
    labels = [row[0] for row in rows]
    if (len(set(labels)) != len(labels) or len(set(headers)) != len(headers)
            or any(not s or _width(s) > 44 for s in headers + labels)):
        raise ValueError("证据矩阵请提供简短且不重复的行列标题")
    out = ['<table class="evidence-map"><thead><tr>']
    out.extend(f'<th scope="col">{escape(text)}</th>' for text in headers)
    out.append("</tr></thead><tbody>")
    for label, *values in rows:
        out.append(f'<tr><th scope="row">{escape(label)}</th>')
        for value in values:
            if value not in STATES:
                raise ValueError(f"证据矩阵不能用分数或空格代替证据状态，请使用 {'、'.join(STATES)}")
            out.append(f'<td data-state="{STATES[value]}">{value}</td>')
        out.append("</tr>")
    return "".join(out) + "</tbody></table>"


def _graphic(kind, rows, headers, n, title):
    if kind == "decision":
        return _decision(rows)
    if not UNIT.fullmatch(headers[-1]):
        raise ValueError("数值列表头须注明单位，例如 工时（人时）")
    values = [_number(row[-1]) for row in rows]
    if any(_width(row[0]) > 14 for row in rows):
        raise ValueError("图中标签过长，请缩写到七个汉字以内")
    if kind == "flow" and any(_width(text) > 14 for text in headers[:2] + [row[1] for row in rows]):
        raise ValueError("流向标签请缩写到七个汉字以内")
    size = max(_width(_fmt(v)) for v in values)
    if kind == "flow":
        size = max(size, _width(_fmt(sum(values))))
    if size > 9:
        raise ValueError("数字过长，请先统一换算单位")
    result = []
    for mode, w in (("wide", 720), ("compact", 348)):
        width = w
        if kind in ("trend", "waterfall"):
            step = max(8, size+2, max(_width(r[0]) for r in rows)+1)
            width = max(width, len(rows) * step * (7 if mode == "compact" else 10))
        ident = f"plot-{n}-{mode}"
        if kind == "flow":
            height, shapes = _flow(headers, rows, values, width)
        else:
            height, shapes = _plot(kind, rows, values, width)
        result.append(f'<svg class="{mode}" viewBox="0 0 {width} {height}" role="img" '
                      f'aria-labelledby="{ident}-title {ident}-desc" style="min-width:{int(width*.86)}px">'
                      f'<title id="{ident}-title">{escape(title)}</title>'
                      f'<desc id="{ident}-desc">{escape(headers[-1])}。'
                      f'{escape("；".join(" → ".join(row) for row in rows))}</desc>{shapes}</svg>')
    return "".join(result)


def illustrate(md, text, citations):
    """Replace only marked paragraphs and their immediate tables, retaining the real table."""
    env = {}
    tokens = md.parse(text, env)
    blocks = list(_blocks(tokens, text))
    for n, (i, j, name, caption, table) in reversed(list(enumerate(blocks, 1))):
        match = CAPTION.fullmatch(caption)
        if not match or not match[1].strip():
            raise ValueError(f"{name} 需要一句图题并以真实来源编号结尾")
        title, refs = match.groups()
        if any(r not in citations for r in re.findall(r"\[(\d+)\]", refs)):
            raise ValueError(f"{name} 引用了未登记的出处 {refs}")
        headers, *rows = table
        kind = KINDS[name]
        if kind == "matrix":
            graphic = _matrix(headers, rows)
            unit = "逐项对照"
        elif kind in relationship_visuals.FIELDS:
            graphic = relationship_visuals.render(kind, headers, rows, n, title)
            unit = relationship_visuals.GUIDE[kind]
        else:
            if len(headers) != (3 if kind in ("decision", "flow") else 2):
                raise ValueError(f"{name} 列数错误")
            if not 2 <= len(rows) <= (5 if kind == "decision" else 10) or not all(v for r in table for v in r):
                raise ValueError(f"{name} 请提供完整的短表，决策图 2 至 5 行，其余 2 至 10 行")
            if kind == "decision" and headers != ["判断条件", "满足时", "不满足时"]:
                raise ValueError("决策图列顺序应为 判断条件、满足时、不满足时")
            if kind != "flow" and len(set(r[0] for r in rows)) != len(rows):
                raise ValueError(f"{name} 存在重复类别，请先核对口径")
            graphic = _graphic(kind, rows, headers, n, title)
            unit = "判断顺序" if kind == "decision" else escape(headers[-1])
        raw = md.renderer.render(tokens[i+3:j+1], md.options, env)
        heading = f'<div class="viz-label">图 {n:02d}　{name}<span>{unit}</span></div>'
        body = (f'<figure class="report-visual" data-visual="{kind}" id="visual-{n}">{heading}'
                f'<figcaption>{escape(title.strip())}{refs}</figcaption>'
                f'<div class="viz-plot" role="region" aria-label="{name}" tabindex="0">{graphic}</div>'
                f'<details><summary>查看原表</summary>{raw}</details></figure>\n')
        token = Token("html_block", "", 0)
        token.content = body
        tokens[i:j+1] = [token]
    return md.renderer.render(tokens, md.options, env)


def reasoning(body):
    """Keep the author's full sentences and citations. Only group complete, ordered sets."""
    # Paired predictions are tests of hypotheses, not evidence that those hypotheses are true.
    body = re.sub(r"<table>(?=\s*<thead>\s*<tr>\s*<th>可能的解释</th>\s*"
                  r"<th>(?:可以观察到的结果|下一轮应当观察到什么)</th>\s*</tr>)",
                  '<table class="predictions">', body)

    def line(labels):
        return rf'<p class="line reason"><strong>(?:{labels})</strong>[^<>]*(?:(?!</?p\b)<[^>]+>[^<>]*)*</p>\s*'
    stages = f'(?:{line("起始条件")})+(?:{line("过程")})+(?:{line("结果")})+'
    body = re.sub(stages, lambda m: '<div class="trace-path" role="group" aria-label="观察顺序">'
                  + m[0] + '</div>\n', body)
    branch = line("可能机制") + line("另一种解释") + line("如何验证").replace("line reason", "line test")
    options = (r'<p><strong>(?:待检验的解释 \d+|倾向的解释|其他解释)</strong>[^<]*</p>\s*')
    branch += "|" + options + options + line("如何验证").replace("line reason", "line test")
    return re.sub(branch, lambda m: '<div class="test-path" role="group" aria-label="对照两种解释">'
                  + m[0] + '</div>\n', body)
