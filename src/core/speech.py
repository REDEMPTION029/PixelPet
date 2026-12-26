"""Time-aware dialogue lines loaded from assets/companion.json."""
import json
import random
import time
from ..platform.paths import ROOT

with (ROOT / "assets/companion.json").open(encoding="utf-8") as _f:
    CONTENT = json.load(_f)

HEAD_LINES = (
    "呜…别摸我头啦！(脸红)",
    "头发会乱的啦！",
    "呜哇！不要突然戳我！",
)

BODY_LINES = (
    "诶？你在看什么？",
    "我身上有什么奇怪的东西吗…",
    "哼！我才没有偷懒！",
    "干嘛啦！吓我一跳！",
)

TEA_LINES = (
    "谢谢你的热茶～ 暖呼呼的真舒服！",
    "刚泡好的茶香真好闻，你也喝一口吧。",
    "捧着热茶的感觉最放松了，谢谢你！",
)


def line(event: str) -> str:
    return random.choice(CONTENT[event])


def random_idle() -> str:
    hour = time.localtime().tm_hour
    pool = CONTENT["night"] if (hour >= 23 or hour < 6) else CONTENT["idle"]
    return random.choice(pool)


def random_tea() -> str:
    return random.choice(TEA_LINES)
