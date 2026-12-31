"""Cited relationships. One source row is one visible, individually readable edge."""
from __future__ import annotations

from collections import defaultdict
from graphlib import CycleError, TopologicalSorter
from html import escape
from unicodedata import east_asian_width

# Label, schema, legend. Fixed vocabularies prevent swapped fields or ambiguous line styles.
KINDS = {"架构图": "architecture", "产业链图": "supply", "因果图": "causal", "时序图": "sequence"}
FIELDS = {
    "architecture": ("发起方", "接收方", "交互", "平面"),
    "supply": ("上游", "下游", "交付物"),
    "causal": ("因素", "结果", "关系", "证据"),
    "sequence": ("发送方", "接收方", "消息", "类型"),
}
STYLES = {
    "architecture": {"控制面": "control", "数据面": "direct"},
    "supply": {"交付": "direct"},
    "causal": {"对照支持": "direct", "观察相关": "association", "待验证": "hypothesis"},
    "sequence": {"请求": "direct", "返回": "reply", "通知": "notice"},
}
GUIDE = {"architecture": "配置与执行", "supply": "交付方向", "causal": "证据与假设", "sequence": "从上往下读"}


def _units(text):
    # Reserve extra space for wide Latin capitals and full-width punctuation.
    return sum(2 if east_asian_width(c) in "WFA" or c in "MW@" else 1 for c in text)


def _validate(kind, headers, rows):
    if tuple(headers) != FIELDS[kind]:
        raise ValueError("图表列名和顺序应为 " + "、".join(FIELDS[kind]))
    if not 2 <= len(rows) <= 12 or any(len(row) != len(headers) or not all(row) for row in rows):
        raise ValueError("关系图请提供 2 至 12 条完整记录，过长时按问题拆图")
    edges = [tuple(row) if len(row) == 4 else (*row, "交付") for row in rows]
    adjacent = defaultdict(set)
    seen = set()
    pending = defaultdict(int)
    for i, (left, right, label, mode) in enumerate(edges, 1):
        if mode not in STYLES[kind]:
            raise ValueError(f"第 {i} 行的{headers[-1]}须为 " + "、".join(STYLES[kind]))
        if left == right:
            raise ValueError(f"第 {i} 行的两个端点相同，请拆分内部步骤")
        if max(_units(left), _units(right)) > 14 or _units(label) > (24 if kind == "sequence" else 12):
            raise ValueError(f"第 {i} 行标签过长，节点最多七个汉字，关系六个，时序消息十二个")
        adjacent[left].add(right)
        adjacent[right].add(left)
        if kind == "sequence":
            if mode == "请求":
                pending[left, right] += 1
            elif mode == "返回":
                if pending[right, left] == 0:
                    raise ValueError(f"第 {i} 行的返回找不到此前反向的请求")
                pending[right, left] -= 1
        elif (left, right) in seen:
            raise ValueError(f"第 {i} 行重复连接同一对节点，请合并或拆图")
        seen.add((left, right))
    if kind == "sequence" and len(adjacent) > 5:
        raise ValueError("时序图最多五个角色，请按场景拆分")
    # Typos in a component name often produce two independent diagrams.
    reachable = set()
    pending_nodes = [edges[0][0]]
    while pending_nodes:
        node = pending_nodes.pop()
        if node not in reachable:
            reachable.add(node)
            pending_nodes.extend(adjacent[node] - reachable)
    if missing := adjacent.keys() - reachable:
        raise ValueError("存在互不相连的关系，请核对名称或分图：" + "、".join(sorted(missing)))
    return edges


def _text(x, y, label, cls, anchor="middle"):
    return (f'<text class="{cls}" x="{x}" y="{y}" text-anchor="{anchor}" '
            f'dominant-baseline="central">{escape(label)}</text>')


def _node(name, x, y, width, *, shared=False):
    style = "rel-node shared" if shared else "rel-node"
    return (f'<g class="{style}" data-node="{escape(name)}">'
            f'<rect x="{x-width//2}" y="{y-22}" width="{width}" height="44"/>'
            f'{_text(x, y, name, "rel-name")}</g>')


def _tip(x, y, dx=1, dy=0):
    # Inline heads survive cloning in the zoom dialog without SVG marker ID collisions.
    return (f'<path class="rel-tip" d="M{x},{y} l{-10*dx+5*dy},{-10*dy-5*dx}'
            f' l{-10*dy},{10*dx} Z"/>')


def _edge(index, a, b, style, body):
    return (f'<g data-edge="{index}" data-from="{escape(a)}" data-to="{escape(b)}" '
            f'class="rel-edge {style}">{body}</g>')


def _sequence(edges):
    actors = list(dict.fromkeys(name for a, b, *_ in edges for name in (a, b)))
    step = max(152, 610 // (len(actors)-1))
    pos = {name: 76 + i * step for i, name in enumerate(actors)}
    w = pos[actors[-1]] + 76
    h = 76 + 66 * len(edges)
    shapes = []
    for name, x in pos.items():
        shapes.append(f'<path class="rel-life" d="M{x},54 V{h-10}"/>')
        shapes.append(_node(name, x, 30, 136))
    for i, (a, b, message, mode) in enumerate(edges):
        x1, x2 = pos[a], pos[b]
        direction = 1 if x1 < x2 else -1
        y = 112 + i * 66
        style = STYLES["sequence"][mode]
        # Adjacent actors need two lines for longer messages. Split only at a character boundary.
        lines = [message]
        if _units(message) > 16 and abs(x2-x1) < 224:
            mid = min(range(1, len(message)), key=lambda n: abs(_units(message[:n]) - _units(message[n:])))
            lines = [message[:mid], message[mid:]]
        parts = [f'<path class="rel-line" d="M{x1},{y} H{x2-direction*7}"/>', _tip(x2, y, direction),
                 _text(14, y-6, f"{i+1:02d}", "rel-num")]
        for line, part in enumerate(lines):
            parts.append(_text((x1+x2)//2, y-15-18*(len(lines)-line-1), part, "rel-action"))
        shapes.append(_edge(i, a, b, style, "".join(parts)))
    return w, h, "".join(shapes)


def _layers(edges):
    """Rank from sinks, keeping suppliers that feed the same buyer together."""
    outgoing = defaultdict(list)
    for a, b, *_ in edges:
        outgoing[a].append(b)
        outgoing[b]
    try:
        order = list(TopologicalSorter(outgoing).static_order())
    except CycleError as exc:
        raise ValueError("关系中存在回路，请用时序图交代先后或把反馈过程单独作图") from exc
    depth = {}
    for node in order:
        depth[node] = max((depth[v]+1 for v in outgoing[node]), default=0)
    width = max(depth.values()) + 1
    if width > 5:
        raise ValueError("关系超过五层，请先画总览，再按环节拆图")
    return {name: width - 1 - depth[name] for name in outgoing}


def _ports(edges, xy, side):
    """Give each incoming or outgoing edge a separate attachment on the node."""
    ports = defaultdict(list)
    for i, edge in edges.items():
        other = edge[1-side]
        ports[edge[side]].append((xy[other][1], i))
    offsets = {}
    for items in ports.values():
        if len(items) > 4:
            raise ValueError("同一节点单侧最多连接四条路径，请按问题拆分")
        for j, (_, i) in enumerate(sorted(items)):
            offsets[i] = round((j - (len(items)-1)/2)*10)
    return offsets


def _network(kind, edges, *, routes_out=None):
    """Lay out once, optionally retaining the ports and straight spans for editable diagrams."""
    main = {i: e for i, e in enumerate(edges) if e[3] != "控制面"}
    controls = {i: e for i, e in enumerate(edges) if e[3] == "控制面"}
    if not main:
        raise ValueError("架构图需要数据面交互")
    rank = _layers(main.values())
    cols = max(rank.values()) + 1
    groups = [[] for _ in range(cols)]
    for name, col in rank.items():
        groups[col].append(name)
    targets = {}
    for a, b, *_ in controls.values():
        if a in rank or b not in rank:
            raise ValueError("控制面应从独立配置组件指向数据面中已有的执行组件")
        if rank[b] in targets and targets[rank[b]] != b:
            raise ValueError("同一列有多个受控组件，请按执行对象拆图")
        targets[rank[b]] = b
    for col, node in targets.items():
        groups[col].remove(node)
        groups[col].insert(0, node)
    # Reserve a free path through each intermediate column for a long connection.
    routes = {}
    for i, (a, b, *_) in main.items():
        hops = [(i, c) for c in range(rank[a]+1, rank[b])]
        for hop in hops:
            groups[hop[1]].append(hop)
        routes[i] = [a, *hops, b]
    count = max(map(len, groups))
    if count > 4:
        raise ValueError("同一层超过四条并行路径，请按问题拆分")
    names = list(dict.fromkeys(e[0] for e in controls.values()))
    if len(names) > 5 or len(controls) > 5:
        raise ValueError("控制面最多五条配置关系，请拆图")
    box = max(104, 24 + 9*max(_units(name) for name in [*rank, *names]))
    gap = max(102, max(_units(e[2]) for e in edges)*8+22)
    w = max(760, cols*box+(cols-1)*gap+16, len(controls)*(box+24))
    pitch = (w-box-16)/(cols-1)
    top = 216 if controls else 0
    h = top + max(144, count*102)
    xy = {}
    for c, group in enumerate(groups):
        for r, node in enumerate(group):
            xy[node] = (round(8+box/2+c*pitch), round(top+(r+.5)*(h-top)/len(group)))
    shapes = []
    # Several hypotheses converging on an outcome do not establish that outcome.
    shared = {name for name in rank if kind != "causal" and sum(name == e[1] for e in main.values()) > 1}
    if controls:
        shapes.extend([f'<rect class="rel-zone" width="{w}" height="166"/>',
                       _text(12, 19, "控制面", "rel-zone-name", "start"),
                       _text(12, 185, "数据面", "rel-zone-name", "start")])
        names.sort(key=lambda a: min(rank[b] for x, b, *_ in controls.values() if a == x))
        for k, name in enumerate(names):
            xy[name] = (round((k+.5)*w/len(names)), 64)
        ordered = sorted(controls, key=lambda i: (xy[controls[i][0]][0], xy[controls[i][1]][0]))
        for k, i in enumerate(ordered):
            a, b, label, _ = controls[i]
            x, y = xy[a]
            end, bottom = xy[b]
            incoming = [j for j in ordered if controls[j][1] == b]
            end += round((incoming.index(i) - (len(incoming)-1)/2)*16)
            mid = round((k+.5)*w/len(ordered))
            if routes_out is not None:
                routes_out[i] = [(x, y+22), (mid, 119), (end, bottom-22)]
            d = (f"M{x},{y+22} C{x},106 {mid},98 {mid},116 "
                 f"C{mid},178 {end},164 {end},{bottom-30}")
            shapes.append(_edge(i, a, b, "control", f'<path class="rel-line" d="{d}"/>' +
                                _tip(end, bottom-22, 0, 1) +
                                _text(mid, 119, label, "rel-action")))
    # Center labels between columns. Evenly split coincident channels before drawing.
    exits, entries = _ports(main, xy, 0), _ports(main, xy, 1)
    channels = defaultdict(list)
    for i, route in routes.items():
        a, b = route[:2]
        channels[rank[a]].append(((xy[a][1]+xy[b][1])//2, i))
    centers = {}
    for group in channels.values():
        if len(group) > 5:
            raise ValueError("同一层关系过密，请分图")
        prev = top
        for j, (mid, i) in enumerate(sorted(group)):
            centers[i] = min(h-24-36*(len(group)-1-j), max(prev+36, mid))
            prev = centers[i]
    for i, route in routes.items():
        a, b, label, mode = main[i]
        style = STYLES[kind][mode]
        x, y = xy[a]
        y += exits[i]
        start = x+box//2
        points = [(start, y)]
        d = f"M{start},{y}"
        for j, node in enumerate(route[1:]):
            end, ey = xy[node]
            if node == b:
                ey += entries[i]
            stop = end-box//2
            if not j:
                mid = (start+stop)//2
                cy = centers[i]
                # A horizontal span under the label leaves both curves clear of the text.
                span = min((stop-start)//2-14, _units(label)*4)
                points.extend([(mid-span, cy), (mid+span, cy)])
                d += f" C{start+12},{y} {mid-span-8},{cy} {mid-span},{cy} H{mid+span}"
                d += f" C{mid+span+8},{cy} {stop-14},{ey} {stop},{ey}"
            else:
                d += f" C{start+42},{y} {stop-42},{ey} {stop},{ey}"
            points.append((stop, ey))
            if node != b:
                start, y = end+box//2, ey
                points.append((start, y))
                d += f" H{start}"
        if routes_out is not None:
            routes_out[i] = points
        tip = "" if style == "association" else _tip(stop, ey)
        shapes.append(_edge(i, a, b, style, f'<path class="rel-line" d="{d}"/>' + tip +
                            _text(mid, cy-14, label, "rel-action")))
    shapes.extend(_node(name, *xy[name], box, shared=name in shared) for name in [*rank, *names])
    return w, h, "".join(shapes)


def render(kind, headers, rows, number, title):
    edges = _validate(kind, headers, rows)
    w, h, shapes = _sequence(edges) if kind == "sequence" else _network(kind, edges)
    ident = f"map-{number}"
    descriptions = []
    for left, right, label, mode in edges:
        direction = " 与 " if mode == "观察相关" else " → "
        descriptions.append(escape(f"{left}{direction}{right}　{mode} · {label}"))
    legend = "".join(f'<span class="{style}">{mode}</span>' for mode, style in STYLES[kind].items()
                     if any(edge[3] == mode for edge in edges))
    items = "".join(f"<li>{desc}</li>" for desc in descriptions)
    return (f'<div class="relation-map"><div class="rel-legend">{legend}</div>'
            f'<div class="rel-scroll" tabindex="0" role="region" aria-label="关系全图">'
            f'<svg viewBox="0 0 {w} {h}" role="img" aria-labelledby="{ident}-title {ident}-desc" '
            f'style="min-width:{round(w*.85)}px">'
            f'<title id="{ident}-title">{escape(title)}</title>'
            f'<desc id="{ident}-desc">{"。".join(descriptions)}</desc>{shapes}</svg></div>'
            f'<ol class="rel-steps">{items}</ol></div>')
