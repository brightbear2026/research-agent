"""Conservative checks for changed Chinese propositions during editing."""
from collections import defaultdict
import re

# Match predicates inside an otherwise identical sentence. Compare short
# recommendations separately since they often omit the subject.
UP = ("上升", "增加", "增多", "提高", "增长", "上涨", "提升")
DOWN = ("下降", "减少", "降低", "缩减", "节省", "下跌", "下滑")
DIRECTION = re.compile("(并未|并不|尚未|没有|未|不)?(" + "|".join(UP + DOWN) + ")了?")
REGION = re.compile("全国|部分地区|部分城市|本市|该市|单个城市|一个城市")
PREDICATE = re.compile(r"(并未|并不|尚未|无法|不能|没有|不|未|无|已经|已)?"
                       r"(一致|支持|相同|相符|成立|允许|满足|适用|通过|符合|可比|有效|披露|纳入|开放|批准|发布|采用|授权|具备|包含|覆盖|实现|提供|证实|验证|启用|上线|投产|达到|完成|部署|可用)")
LIMIT = re.compile(r"[，,](?:但|不过)?(?:该|此|这一|上述|本)?(?:数字|结果|数据|数值|统计|样本|估计|结论)?"
                   r"(?:仅|只)(?:代表|包括|适用|涉及|覆盖|统计|限于|反映|针对|来自|包含|涵盖).+$")
SCOPE = re.compile(r"仅适用于试点|只适用于试点|适用于全部|适用于所有")
ACTIONS = {
    "投资建议": (
        re.compile(r"保持观察|继续观察|暂缓投入|暂不扩投|维持现状|暂缓投资|暂不扩大投入"),
        re.compile(r"扩大投入|增加投入|追加投入|加大投入|扩大投资|追加投资"),
    ),
    "排班建议": (
        re.compile(r"(?:维持|保留|保持)(?:高峰|原有)?(?:班次|排班)"),
        re.compile(r"(?:削减|减少|取消|缩减)(?:高峰|原有)?(?:班次|排班)"),
    ),
}
PREFIX = re.compile(r"^(?:【[^】]+】)?(?:建议|应当|应|可|先|立即|尽快|优先|暂时)*")
HOURS = re.compile("人工时间|工时|人时|处理时间|人工耗时")
STAFF = re.compile("坐席|座席|员工人数|当班人数|排班人数")
PERCENT = re.compile(r"\d+(?:\.\d+)?%")
CITE = re.compile(r"\[\d+\]")


def _signals(text):
    for m in PREDICATE.finditer(text):
        head = text[:m.start()].removesuffix("并")
        yield ("否定", head, m[2], text[m.end():]), m[1] not in (None, "已", "已经")
    for m in DIRECTION.finditer(text):
        head = text[:m.start()].removesuffix("并")
        yield ("增减方向", head, text[m.end():]), (m[2] in UP, bool(m[1]))
    for m in SCOPE.finditer(text):
        yield ("适用范围", text[:m.start()], text[m.end():]), m[0].startswith(("仅", "只"))
    for label, pair in ACTIONS.items():
        for side, pattern in enumerate(pair):
            if pattern.fullmatch(PREFIX.sub("", text)):
                yield (label,), side
    if re.search(r"\d", text):
        for m in REGION.finditer(text):
            yield ("地域范围", text[:m.start()], text[m.end():]), m[0] == "全国"
        yield ("统计范围", LIMIT.sub("", text)), bool(LIMIT.search(text))
        values = PERCENT.findall(text)
        hours, staff = bool(HOURS.search(text)), bool(STAFF.search(text))
        if len(values) == 1 and hours != staff:
            yield ("工时与人数", values[0]), hours


def rows(text):
    """Preserve physical locations while ignoring non-prose and references."""
    def mask(m):
        return "\n" * m[0].count("\n")

    text = re.sub(r"\A---[ \t]*\n.*?\n---[ \t]*(?:\n|$)", mask, text, flags=re.S)
    text = re.sub(r"(?ms)^ {0,3}(\x60{3,}|~{3,}).*?^ {0,3}\1[ \t]*$", mask, text)
    text = re.sub(r"!\[[^\]]*\]\([^)]+\)|\x60[^\x60\n]+\x60|</?[A-Za-z/?!][^>\n]*>", " ", text)
    result = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if re.fullmatch(r"#{1,3}\s*(参考文献|参考资料)\s*", line):
            break
        if line.lstrip().startswith(("#", ">")) or line.startswith("    "):
            continue
        line = re.sub(r"。(\s*(?:\[\d+\]\s*)+)", r"\1。", line)
        for part in re.split(r"[。！？；]", line):
            part = re.sub(r"^\s*[-*+]\s+", "", part)
            compact = re.sub(r"\s+|\*\*", "", part).replace("％", "%")
            if any(_signals(CITE.sub("", compact))):
                result.append([line_no, compact])
    return result


def compare(before, after):
    """Require a unique pairing. A shared percentage alone is insufficient."""
    def index(items):
        out = defaultdict(list)
        for n, sentence in items:
            refs = tuple(sorted(CITE.findall(sentence)))
            for key, side in _signals(CITE.sub("", sentence)):
                out[key, refs].append((side, n, sentence))
        return out

    base, final = index(before), index(after)
    seen = set()
    for (key, refs), targets in final.items():
        sources = base.get((key, refs), [])
        if len(sources) != 1 or len(targets) != 1:
            continue
        old, a, left = sources[0]
        new, b, right = targets[0]
        # Losing one direction does not imply its opposite ("did not increase").
        if key[0] == "增减方向" and old[0] != new[0] and (old[1] or new[1]):
            continue
        if old == new or (a, b, left, right) in seen:
            continue
        seen.add((a, b, left, right))
        yield (f"语义核对（{key[0]}）组装稿第 {a} 行「{left[:100]}」"
               f"→ 终稿第 {b} 行「{right[:100]}」。请还原原意或更新证据后重新组装")
