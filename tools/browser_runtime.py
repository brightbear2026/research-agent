"""One Chromium launch policy for real screenshots, diagrams, PDFs and environment checks."""
from __future__ import annotations

import re


class ChromiumLaunchError(RuntimeError):
    """Both supported Playwright Chromium modes failed before page creation."""


# The fatal line is usually buried after a long list of launch arguments.
_MACH_DENIED = re.compile(
    r"bootstrap_check_in\s+\S*MachPortRendezvousServer\S*\s+Permission denied\s*\(1100\)", re.I
)
_MISSING = re.compile(r"executable (?:doesn't exist|doesn't appear|not found)", re.I)


def _detail(log: str) -> str:
    if match := _MACH_DENIED.search(log):
        return match[0]
    lines = [line.strip() for line in log.splitlines() if line.strip()]
    for keyword in ("FATAL:", "Executable doesn't", "Permission denied", "process did exit", "[err]"):
        for line in lines:
            if keyword in line and "<launching>" not in line:
                return line[:300]
    return lines[0][:300] if lines else "无进程日志"


def launch_chromium(playwright):
    """Retain the first failure when the full browser also fails to start."""
    errors = []
    for options in ({"headless": True}, {"headless": True, "channel": "chromium"}):
        try:
            return playwright.chromium.launch(**options)
        except Exception as exc:
            errors.append(str(exc))

    if any(_MACH_DENIED.search(log) for log in errors):
        reason = ("macOS 拒绝注册 Chromium 进程通信服务（MachPortRendezvous，1100）。"
                  "请在允许启动浏览器的本机终端或 CI 中运行 uv run python -m tests browser。")
    elif all(_MISSING.search(log) for log in errors):
        reason = "缺少 Chromium 可执行文件。请运行 uv run playwright install chromium。"
    else:
        reason = "请检查下方两种启动方式的进程日志。"
    raise ChromiumLaunchError(
        f"Chromium 启动失败。{reason}\n"
        f"  Headless Shell  {_detail(errors[0])}\n"
        f"  Chromium        {_detail(errors[1])}"
    )
