"""An optional, project-local dictionary of named relations shared across report views."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from markdown_it import MarkdownIt

if __package__:
    from . import relationship_visuals as rel, report_visuals as charts
else:
    import relationship_visuals as rel
    import report_visuals as charts

ID = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}")
MARKER = "**视图**"
MODEL = "data/visual_model.json"


@dataclass(frozen=True)
class View:
    kind: str
    title: str
    rows: tuple[tuple[str, ...], ...]
    number: int = 0
    refs: tuple[str, ...] = ()

    def markdown(self, refs):
        graph = rel.KINDS[self.kind]
        header = rel.FIELDS[graph]
        lines = [f"**{self.kind}** {self.title}{refs}", ""]
        for row in (header, ("---",) * len(header), *self.rows):
            lines.append("| " + " | ".join(row) + " |")
        return "\n".join(lines)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"图形模型字段或 ID 重复：{key}")
        result[key] = value
    return result


def _label(value, context):
    if (not isinstance(value, str) or not value.strip() or len(value) > 120
            or value != value.strip() or re.search(r"[\x00-\x1f|<>\[\]\\\x60*]", value)):
        raise ValueError(f"{context} 须为单行纯文本，不能含 Markdown 标记")
    return value


def _path(root):
    path = root / MODEL
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"{MODEL} 必须位于当前课题内")
    return path


def digest(root):
    path = _path(root)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def load(root: Path) -> dict[str, View]:
    path = _path(root)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(raw, dict) or set(raw) != {"nodes", "edges", "views"}:
        raise ValueError(f"{MODEL} 需要 nodes、edges、views")
    for key, obj in raw.items():
        if not isinstance(obj, dict) or not obj or not all(ID.fullmatch(k) for k in obj):
            raise ValueError(f"{key} 须为非空对象，ID 以字母开头")
    nodes, edges = raw["nodes"], raw["edges"]
    labels = {unicodedata.normalize("NFKC", _label(v, k)).casefold() for k, v in nodes.items()}
    if len(labels) != len(nodes):
        raise ValueError("同名节点应共用一个 ID，同名但不同职责请加限定语")
    for key, edge in edges.items():
        if (not isinstance(edge, list) or len(edge) != 3 or not all(isinstance(x, str) for x in edge)
                or edge[0] not in nodes or edge[1] not in nodes or edge[0] == edge[1]):
            raise ValueError(f"关系 {key} 需要两个不同的已登记节点和关系说明")
        _label(edge[2], key)

    result, titles = {}, set()
    for key, view in raw["views"].items():
        if not isinstance(view, dict) or set(view) - {"kind", "title", "steps", "requires"}:
            raise ValueError(f"视图 {key} 字段无效")
        title = _label(view.get("title"), key)
        if title in titles:
            raise ValueError(f"视图标题重复：{title}")
        titles.add(title)
        name = view.get("kind")
        steps, required = view.get("steps"), view.get("requires", [])
        if (not isinstance(name, str) or name not in rel.KINDS or not isinstance(steps, list)
                or not isinstance(required, list)
                or not all(isinstance(n, str) and n in nodes for n in required)):
            raise ValueError(f"视图 {key} 需要有效的 kind、steps 和已登记的必要节点")
        rows, seen = [], set()
        kind = rel.KINDS[name]
        for step in steps:
            if (not isinstance(step, list) or len(step) != len(rel.FIELDS[kind]) - 2
                    or not all(isinstance(s, str) for s in step) or step[0] not in edges):
                raise ValueError(f"视图 {key} 中的关系或类型无效：{step}")
            a, b, label = edges[step[0]]
            rows.append((nodes[a], nodes[b], label, *step[1:]))
            seen.update((a, b))
        if missing := set(required) - seen:
            raise ValueError(f"视图 {key} 缺少必要节点：{', '.join(sorted(missing))}")
        # Exercise the actual layout rules, including response direction and cycles.
        try:
            rel.render(kind, rel.FIELDS[kind], rows, 1, title)
        except ValueError as exc:
            raise ValueError(f"视图 {key}：{exc}") from exc
        result[key] = View(name, title, tuple(rows))
    return result


def _markers(tokens):
    for i, token in enumerate(tokens):
        if token.type == "paragraph_open" and token.level == 0:
            line = tokens[i + 1].content
            if line.startswith(MARKER):
                yield token.map, line[len(MARKER):].strip()


def expand(root, body, citations):
    """Expand resolved placeholders before the statement ledger freezes the tables."""
    views = load(root)
    if MARKER not in body and not views:
        return body
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(body)
    lines = body.splitlines(keepends=True)
    for (start, end), caption in reversed(list(_markers(tokens))):
        m = charts.CAPTION.fullmatch(caption)
        if not m or m[1].strip() not in views:
            raise ValueError(f"请核对视图 ID 和图题来源：{caption}")
        lines[start:end] = [views[m[1].strip()].markdown(m[2]) + "\n"]
    text = "".join(lines)
    verify(root, text, citations, views)
    return text


def relations(text, citations):
    """Extract the same blocks and numbering as the interactive HTML reader."""
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(text)
    if any(_markers(tokens)):
        raise ValueError("存在未组装的视图，请先运行 merge.py")
    for n, (_, _, name, caption, table) in enumerate(charts._blocks(tokens, text), 1):
        if name not in rel.KINDS:
            continue
        m = charts.CAPTION.fullmatch(caption)
        if not m or not m[1].strip():
            raise ValueError(f"图 {n} 缺少图题或出处")
        refs = tuple(re.findall(r"\[(\d+)\]", m[2]))
        if not set(refs).issubset(citations):
            raise ValueError(f"图 {n} 含未登记的出处 {refs}")
        rel.render(rel.KINDS[name], table[0], table[1:], n, m[1])
        yield View(name, m[1].strip(), tuple(map(tuple, table[1:])), n, refs)


def verify(root, text, citations, views=None):
    views = load(root) if views is None else views
    if not views and MARKER not in text:
        return 0
    actual = list(relations(text, citations))
    for key, expected in views.items():
        matches = [v for v in actual if v.title == expected.title]
        if len(matches) != 1:
            raise ValueError(f"视图 {key} 应在正文出现一次，实际 {len(matches)} 次")
        if (matches[0].kind, matches[0].rows) != (expected.kind, expected.rows):
            raise ValueError(f"视图 {key} 的类型、组件、方向、顺序或标签与 {MODEL} 不一致")
    return len(views)
