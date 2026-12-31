#!/usr/bin/env python3
"""检查 Python、Playwright 包与浏览器二进制是否相互匹配，并实跑一遍最小交付链。"""
from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__:
    from .browser_runtime import ChromiumLaunchError, launch_chromium
else:
    from browser_runtime import ChromiumLaunchError, launch_chromium


def load_chromium_spec(manifest: Path) -> tuple[str, str]:
    data = json.loads(manifest.read_text(encoding="utf-8"))
    for item in data.get("browsers", []):
        if item.get("name") == "chromium":
            return str(item["revision"]), str(item.get("browserVersion") or "")
    raise ValueError("Playwright browsers.json 未定义 chromium")


def playwright_manifest() -> Path:
    spec = importlib.util.find_spec("playwright")
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError("未安装 playwright Python 包")
    package = Path(next(iter(spec.submodule_search_locations)))
    return package / "driver" / "package" / "browsers.json"


def chromium_install_location(output: str, revision: str) -> Path:
    pattern = re.compile(
        rf"^.*\(playwright chromium v{re.escape(revision)}\)\s*$"
        rf".*?^\s*Install location:\s*(.+?)\s*$",
        flags=re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(output)
    if not match:
        raise ValueError(f"无法从 Playwright dry-run 输出解析 Chromium build {revision} 的安装位置")
    return Path(match.group(1).strip())


def check_environment(*, skip_browser: bool = False) -> list[str]:
    errors: list[str] = []
    if sys.version_info < (3, 13):
        errors.append(f"Python 版本过低：{sys.version.split()[0]}，要求 >=3.13")
    try:
        package_version = importlib.metadata.version("playwright")
        manifest = playwright_manifest()
        revision, browser_version = load_chromium_spec(manifest)
        print(f"✓ Playwright Python {package_version}; Chromium {browser_version} (build {revision})")
    except (OSError, KeyError, ValueError, RuntimeError, importlib.metadata.PackageNotFoundError) as exc:
        errors.append(str(exc))
        return errors

    if not skip_browser:
        try:
            from playwright._impl._driver import compute_driver_executable

            node, cli = compute_driver_executable()
            result = subprocess.run(
                [node, cli, "install", "--dry-run"],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            location = chromium_install_location(result.stdout, revision)
            complete = location / "INSTALLATION_COMPLETE"
            if not location.is_dir() or not complete.exists():
                errors.append(
                    f"Chromium build {revision} 未完整安装：{location}；"
                    "运行 `uv run playwright install chromium`"
                )
            else:
                print(f"✓ Chromium build 已完整安装：{location}")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            errors.append(f"无法检查 Chromium：{type(exc).__name__}: {exc}")
    return errors


def smoke_check(timeout: int = 120, *, browser: bool = True) -> list[str]:
    """实际跑一遍最小交付：脚手架 → 渲染 HTML → Chromium 导出 PNG → matplotlib 出图。

    版本号和安装目录都对，不代表这些环节在当前环境能跑；这里用真实执行兜底。
    """
    errors: list[str] = []
    repo = Path(__file__).resolve().parent.parent
    parent = repo / "projects"
    parent.mkdir(exist_ok=True)
    project = Path(tempfile.mkdtemp(prefix="_env_smoke_", dir=parent))

    def run(*cmd: str) -> None:
        subprocess.run(
            [sys.executable, "-m", *cmd], cwd=repo, check=True,
            capture_output=True, text=True, timeout=timeout,
        )

    try:
        try:
            run("tools.scaffold", str(project))
            run("tools.render_html", str(project / "report" / "research_report.md"), "--root", str(project))
            html = project / "report" / "research_report.html"
            if not html.is_file() or "<html" not in html.read_text(encoding="utf-8").lower():
                errors.append(f"HTML 渲染结果为空或缺 <html>：{html}")
            else:
                print("✓ 最小课题：脚手架与 HTML 渲染成功")
        except subprocess.CalledProcessError as exc:
            errors.append(f"脚手架或渲染失败：{(exc.stderr or exc.stdout).strip()[-300:]}")
        except subprocess.TimeoutExpired:
            errors.append(f"脚手架或渲染超时（{timeout}s）")

        (project / "images").mkdir(parents=True, exist_ok=True)
        if browser:
            png = project / "images" / "env-smoke.png"
            try:
                from playwright.sync_api import sync_playwright

                with sync_playwright() as p:
                    browser = launch_chromium(p)
                    page = browser.new_page()
                    page.set_content(
                        "<html><body style='font-family:sans-serif;font-size:24px'>"
                        "环境冒烟：中文渲染 OK</body></html>"
                    )
                    page.screenshot(path=str(png))
                    browser.close()
                if not png.is_file() or png.stat().st_size < 1000:
                    errors.append(f"Chromium 导出的 PNG 异常：{png}")
                else:
                    print(f"✓ Chromium 实际导出 PNG：{png.stat().st_size // 1024} KB")
            except ChromiumLaunchError as exc:
                errors.append(str(exc))
            except Exception as exc:
                errors.append(f"Chromium 实际导出失败：{type(exc).__name__}: {str(exc)[:300]}")

        else:
            try:
                if __package__:
                    from .export_diagrams import find_d2
                else:
                    from export_diagrams import find_d2
                render = ["--render"] if find_d2() else []
                run("tools.export_diagrams", "--root", str(repo / "examples/service-delivery"),
                    str(project / "editable"), *render)
                print("✓ 四类关系图导出成功，含 draw.io 和 D2 源文件" +
                      ("、SVG 和 PNG" if render else "（本机未安装可选的 D2 渲染器）"))
            except subprocess.CalledProcessError as exc:
                errors.append(f"关系图导出失败：{(exc.stderr or exc.stdout).strip()[-300:]}")
            except subprocess.TimeoutExpired:
                errors.append(f"关系图导出超时（{timeout}s）")

        try:
            import matplotlib

            matplotlib.use("Agg")
            import matplotlib.pyplot as plt

            fig, ax = plt.subplots(figsize=(3, 2))
            ax.bar(["A", "B"], [1, 2])
            fig.savefig(project / "images" / "env-smoke-chart.png", dpi=80)
            plt.close(fig)
            print("✓ matplotlib 出图成功")
        except Exception as exc:
            errors.append(f"matplotlib 出图失败：{type(exc).__name__}: {exc}")
    finally:
        shutil.rmtree(project, ignore_errors=True)
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="检查研究代理运行环境")
    parser.add_argument("--skip-browser", action="store_true", help="仅检查包内版本映射，不要求已下载浏览器")
    parser.add_argument("--skip-smoke", action="store_true", help="跳过最小交付冒烟，只做静态检查")
    parser.add_argument("--offline", action="store_true", help="实测本地 HTML 和图形导出，无需启动浏览器")
    args = parser.parse_args()
    if args.offline and (args.skip_browser or args.skip_smoke):
        parser.error("--offline 需要独立运行，不能与静态检查参数合用")
    errors = check_environment(skip_browser=args.skip_browser or args.offline)
    if errors:
        for error in errors:
            print(f"✗ {error}", file=sys.stderr)
        return 1
    if not args.skip_browser and not args.skip_smoke:
        errors = smoke_check(browser=not args.offline)
    if errors:
        for error in errors:
            print(f"✗ {error}", file=sys.stderr)
        return 1
    print("✓ 本地交付检查通过（未测试浏览器）" if args.offline else "✓ 环境检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
