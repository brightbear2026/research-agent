"""Pack the current report and its referenced local images into a portable HTML file."""
from __future__ import annotations

import argparse
from base64 import b64encode
from html import escape
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PIL import Image

if __package__:
    from .delivery import _Document, html_errors
else:
    from delivery import _Document, html_errors


class _Assets(HTMLParser):
    """Locate actual tags, ignoring examples in scripts and comments."""

    def __init__(self, html: str, project: Path):
        super().__init__()
        self.project = project.resolve()
        self.offsets = [0]
        for line in html.split("\n"):
            self.offsets.append(self.offsets[-1] + len(line) + 1)
        self.tags = []
        self.ids = {}
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag in {"base", "iframe", "object", "embed", "video", "audio", "source"} or (
            tag == "script" and "src" in fields or tag == "link" and "href" in fields
            or "srcset" in fields
        ):
            raise ValueError(f"存在依赖资源 {tag}，请先将动态图或外部资源转为项目图片")
        if tag not in ("img", "a"):
            return
        url = (fields.get("src" if tag == "img" else "href") or "").strip()
        if tag == "a" and (not url or url.startswith(("#", "http://", "https://", "mailto:"))):
            return
        parts = urlsplit(url)
        name = unquote(parts.path)
        if parts.scheme or parts.netloc or not name.startswith("../images/"):
            raise ValueError(f"仅打包项目 images 目录内的图片：{url[:100]}")
        path = (self.project / "report" / name).resolve()
        folder = self.project / "images"
        if folder.is_symlink() or not path.is_relative_to(folder) or not path.is_file():
            raise ValueError(f"图片不存在或越界：{name}")
        if tag == "img" and "id" in fields:
            raise ValueError("请移除图片自定义 id 后再打包")
        self.ids.setdefault(path, f"original-{len(self.ids) + 1}")
        line, col = self.getpos()
        start = self.offsets[line - 1] + col
        self.tags.append((start, start + len(self.get_starttag_text()), tag, fields, path))


def _image(path: Path) -> str:
    data = path.read_bytes()
    with Image.open(BytesIO(data), formats=("PNG", "JPEG", "GIF", "WEBP")) as image:
        mime = Image.MIME[image.format]
        image.verify()
    return f"data:{mime};base64," + b64encode(data).decode("ascii")


def embed_images(html: str, project: Path) -> str:
    assets = _Assets(html, project)
    # A linked original and its inline preview share the same bytes. Long captures
    # that appear only as links use a :target fallback when scripts are disabled.
    embedded = set()
    fragments = []
    cursor = 0
    for start, end, tag, fields, path in assets.tags:
        fragments.append(html[cursor:start])
        if tag == "img":
            fields["src"] = _image(path)
            if path not in embedded:
                fields["id"] = assets.ids[path]
            embedded.add(path)
        else:
            fields["href"] = "#" + assets.ids[path]
        attr = " ".join(f'{k}="{escape(v or "")}"' for k, v in fields.items())
        fragments.append(f"<{tag} {attr}>")
        cursor = end
    fragments.append(html[cursor:])
    tail = "".join(f'<img class="linked-original" id="{key}" src="{_image(path)}" alt="{escape(path.stem)}">'
                   for path, key in assets.ids.items() if path not in embedded)
    before, end, after = "".join(fragments).rpartition("</body>")
    if not end:
        raise ValueError("报告 HTML 缺少结束标签")
    result = before + tail + end + after
    check = _Document(result)
    if (any(check.ids[k] != 1 for k in assets.ids.values())
            or any(not src.startswith("data:image/") for src in check.images)):
        raise ValueError("原图锚点冲突或图片未完整内嵌")
    return result


def export(project: Path, output: Path) -> None:
    md = project / "report/research_report.md"
    html = md.with_suffix(".html")
    if (output.suffix.lower() != ".html" or output.resolve() == html.resolve()
            or output.exists() and output.samefile(html)):
        raise ValueError("请为分发版指定另一个 .html 文件，保留原始报告")
    errors = html_errors(md, project)
    if errors:
        raise ValueError("请先修复项目报告：" + "，".join(errors))
    result = embed_images(html.read_text(encoding="utf-8"), project)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(result, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="将项目报告和引用的本地图片打包为单文件 HTML")
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        export(args.project, args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"✓ 单文件报告 {args.output}（{args.output.stat().st_size / 1024**2:.1f} MiB）")


if __name__ == "__main__":
    main()
