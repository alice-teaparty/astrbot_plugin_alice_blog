"""Rank only relevant images. Never use Magpie's temporary result positions as IDs."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from functools import cached_property
from typing import Any
from urllib.parse import urlsplit

# Aliases also provide a bounded fallback query for older Magpie indexes.
MOODS = {
    "happy": "开心 快乐 高兴 好耶 欢呼 得意 笑 笑嘻嘻 微笑 欢乐 大笑 笑死 哈哈 满足 开心果 嬉笑 欢快 灿烂 笑容 笑眯眯",
    "excitement": "欢快地跳 手舞足蹈 跳起 雀跃 欢快地挥 眼睛放光 两眼放光 双眼放光 眼前一亮 眼睛发亮 闪闪发光 兴奋 激动 元气 庆祝 欢呼 期待 安利 狂喜 星星眼 激动不已 亢奋 鼓劲",
    "sad": "难过 伤心 失落 低落 伤感 心碎 沮丧 委屈 难受 悲伤 emo 不开心",
    "cry": "哭 泪珠 泪花 泪眼 抽泣 哭泣 流泪 泪目 大哭 呜呜 含泪 委屈 破防 崩溃 爆哭 泪汪汪 哭了 想哭 哭哭 眼泪 泪水",
    "angry": "生气 愤怒 怒 火大 恼火 抗议 拍桌 气鼓鼓 气愤 暴怒 不满 抓狂",
    "troll": "围观 看热闹 偷看 探头 旁观 嘲笑 窃笑 戏谑 吐槽 调侃 看戏 吃瓜 捉弄 恶作剧 调皮 嘲讽 偷笑 坏笑 滑稽 搞怪 乐子",
    "sigh": "无奈 叹气 叹息 无语 吐槽 汗颜 心累 扶额 无力回天",
    "dumb": "无语 发呆 呆滞 呆住 傻眼 发愣 愣住 呆萌 面无表情 沉默 目瞪口呆",
    "confused": "困惑 疑问 问号 不解 迷惑 疑惑 茫然 好奇 什么情况 一脸懵 懵圈",
    "think": "思考 分析 沉思 琢磨 推理 托腮 思索 认真 想想",
    "shy": "绯红 通红 脸颊微红 羞红 害羞 脸红 羞涩 腼腆 羞耻 不好意思",
    "embarrassed": "尴尬 汗颜 窘迫 尴笑 社死 不好意思",
    "surprised": "惊讶 惊呆 震惊 吃惊 震撼 惊喜 离谱 惊愕 大吃一惊 惊呼 目瞪口呆",
    "love": "喜爱 喜欢 爱心 心动 可爱 爱慕 温柔 比心 拥抱 贴贴 赞美",
    "fear": "害怕 恐惧 惊恐 紧张 瑟瑟发抖 惊慌 害怕极了",
    "disgust": "嫌弃 厌恶 讨厌 鄙视 鄙夷 不屑 反感 白眼",
    "refusal": "拒绝 拒收 不行 不同意 婉拒 打咩 举x牌",
    "relaxed": "优雅 悠闲 惬意 闲适 从容 放松 淡定 平静 悠然 慢悠悠",
    "tired": "睡帽 被窝 睡意 哈欠 打盹 睡梦 犯懒 困 好困 犯困 困了 困死 想睡 累 疲惫 疲倦 困倦 瞌睡 睡觉 睡着 晚安 慵懒 打哈欠 摆烂 躺平 累了 心累 sleep",
    "thank": "鞠躬 行礼 感谢 谢谢 感激 致谢 道谢 多谢 辛苦了",
}
# A visible action or prop carries more information than a general mood.
MOTIFS = (
    "喝茶 品茶 泡茶 下午茶 奶茶 茶杯 红茶 热茶 茶壶 端茶 捧茶 饮茶 喝着茶 喝口茶 喝杯茶 端着茶杯 端起茶杯 捧着茶杯",
    "举杯 干杯 碰杯 举起杯 举着杯 举起茶杯",
    "挥手 招手 打招呼 问好 早安 欢迎 你好",
    "托腮 托着下巴 撑着下巴",
    "歪头 歪着头 侧着头",
    "拍桌 拍案 捶桌",
    "翻白眼 白眼",
    "捂脸 掩面 遮脸 捂住脸 捂着脸 蒙住脸",
    "后仰 战术后仰 身体后倾 向后仰",
    "趴桌 趴在桌上 趴在桌子上 趴在桌面 趴在桌边 趴在书桌 趴在课桌 趴在桌前 趴在桌 趴在办公桌 趴在桌面上",
    "端杯 捧杯 端起杯 端着杯 捧着杯 举着杯子 拿着杯 手持杯",
    "比心 手指爱心",
    "拥抱 抱抱 贴贴",
    "吃饭 干饭 美食 好吃 吃东西 进食 大快朵颐",
    "甜点 甜品 蛋糕 点心",
    "流泪 哭泣 大哭 涕泪 眼泪 泪水 含泪 泪汪汪",
    "睡觉 睡着 睡眠 呼呼大睡",
    "点头 颔首",
    "鼓掌 拍手",
    "问号 满头问号",
    "闭眼 闭上眼 闭着眼 闭双眼",
    "打哈欠 哈欠",
    "扶额 捂额",
    "星星眼 眼冒星星 眼里有星星 星形眼 瞳孔变成星 眼睛变成星",
    "点赞 竖起大拇指 竖拇指",
    "捂嘴 捂住嘴 捂着嘴 掩嘴",
    "摇头 晃头 摇着头",
    "举手 举起双手 高举双手",
    "握拳 握紧拳头 攥拳",
    "看手机 玩手机 盯着手机",
    "眨眼 眨着眼 wink",
    "咬牙 咬紧牙关",
    "戴眼镜 扶眼镜 推眼镜",
    "流汗 冷汗 汗珠 冒汗",
    "流口水 口水 垂涎",
    "打游戏 手柄 玩游戏",
    "猫猫 猫咪 小猫",
    "脸红 红着脸 红了脸 双颊泛红 通红 绯红 脸颊微红 脸颊红 红晕 面红耳赤 红扑扑",
    "鞠躬 行礼 弯腰道谢",
    "睡帽 枕头 被窝 被子 睡衣",
    "微笑 浅笑 笑眯眯 嘻嘻 笑嘻嘻 笑容 轻笑 含笑 露齿笑 大笑 开心地笑 满面笑容 嘴角上扬 咧嘴笑 笑着 笑脸 狂笑 笑意",
)
NEIGHBORS = (
    {"happy", "excitement"},
    {"sad", "cry"},
    {"shy", "embarrassed"},
    {"dumb", "sigh"},
    {"think", "confused"},
    {"sigh", "tired"},
    {"disgust", "refusal"},
)
_FIELDS = ("name", "action", "desc", "scene", "scenes", "tags", "overlay_text")
_SPLIT = re.compile(r"[^\w\u3400-\u9fff]+")
_ALIASES = {k: (k, *words.split()) for k, words in MOODS.items()}
_MOTIFS = tuple(group.split() for group in MOTIFS)
_BY_NAME = {group[0]: i for i, group in enumerate(_MOTIFS)}
_TEA, _CUP, _SMILE = (_BY_NAME[k] for k in ("喝茶", "端杯", "微笑"))
_PROPS = ("奶茶", "红茶", "茶壶", "下午茶")
_GESTURES = {_BY_NAME[k] for k in ("捂脸", "后仰", "趴桌")}
_REACTIONS = {"surprised", "disgust", "refusal", "sigh", "dumb"}
_TERMS = {word for group in [*_ALIASES.values(), *_MOTIFS] for word in group}
_NEGATED = re.compile(
    r"(?:不要|没有|别再|别|不想|并非|不是|不能|避免|拒绝|不再|不许|不|没)(?:在|再|要|想)?("
    + "|".join(sorted(_TERMS, key=len, reverse=True))
    + r")"
)
# Remove known cues and generic wording to find extra details in short prompts.
# A category match on its own cannot establish the subject of the drawing.
_FILLER = {
    "一张",
    "一个",
    "带着",
    "配图",
    "适合",
    "配合",
    "想要",
    "小小",
    "有些",
    "显得",
    "稍微",
    "有点",
    "稍显",
    "非常",
    "十分",
    "特别",
    "真的",
    "正在",
    "露出",
    "一脸",
    "少女",
    "女孩",
    "人物",
    "角色",
    "少年",
    "男孩",
    "动漫",
    "表情包",
    "表情",
    "画面",
    "里有",
    "样子",
    "看着",
    "感觉",
    "语气",
    "场景",
    "心情",
    "情绪",
    "可爱风",
    "可爱的",
    "本次",
    "轻轻",
    "充满",
    "那种",
    "风格",
    "用来",
    "用于",
    "面带",
    "看起来",
    "开心地",
    "有一点",
    "忍不住",
    "发自内心",
    "封面",
    "正文",
    "贴纸",
    "收尾",
    "开场",
    "突然",
    "反应",
    "日常",
    "眼神",
    "满脸",
    "端着",
    "捧着",
}
_CUES = re.compile(
    "|".join(sorted({w for w in _TERMS | _FILLER if len(w) > 1}, key=len, reverse=True))
)


def compact(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return " ".join(compact(v) for v in value[:24])
    if not isinstance(value, str):
        return ""
    return " ".join(unicodedata.normalize("NFKC", value[:512]).casefold().split())


def clean_text(value: Any, limit: int = 86) -> str:
    if isinstance(value, (list, tuple)):
        value = "、".join(v for v in value[:5] if isinstance(v, str))
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split()).translate(str.maketrans("[]<>\\", "【】＜＞／"))
    return text[:limit].strip()


def usable_url(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    url = raw.strip().split("#", 1)[0]
    if not url or re.search(r"[\s<>\\\x00-\x1f]", url):
        return ""
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            return ""
        _ = parsed.port
    except ValueError:
        return ""
    return url


def url_key(url: str) -> str:
    return "url:" + hashlib.sha256(url.encode()).hexdigest()


def content_key(value: Any) -> str:
    digest = compact(value)
    return "sha256:" + digest if re.fullmatch(r"[a-f0-9]{64}", digest) else ""


def _contains(text: str, word: str) -> bool:
    if len(word) == 1 or word.isascii():
        return word in _SPLIT.split(text)
    return word in text


def _positive(text: str) -> str:
    text = (
        text.replace("不开心", "难过")
        .replace("不高兴", "难过")
        .replace("不喜欢", "讨厌")
    )
    return _NEGATED.sub(" ", text)


def moods(text: str) -> set[str]:
    # Match single characters separately so 困惑 never turns into sleepiness.
    text = _positive(text)
    return {
        key for key, words in _ALIASES.items() if any(_contains(text, w) for w in words)
    }


def motifs(text: str) -> set[int]:
    text = _positive(text)
    return {i for i, group in enumerate(_MOTIFS) if any(w in text for w in group)}


def related(left: set[str], right: set[str]) -> bool:
    return bool(left & right) or any(
        left & group and right & group for group in NEIGHBORS
    )


def description(item: dict) -> str:
    return next(
        (
            clean_text(item.get(k))
            for k in ("desc", "action", "name", "scenes", "scene", "tags")
            if clean_text(item.get(k))
        ),
        "",
    )


def _details(text: str) -> tuple[str, ...]:
    return tuple(word for word in _SPLIT.split(_CUES.sub(" ", text)) if len(word) > 1)


def _supports(term: str, evidence: str) -> bool:
    if term in evidence:
        return True
    if term.isascii() or len(term) < 3:
        return False
    # Allow missing particles, but do not treat a single common pair as proof
    # of a longer, unrelated phrase.
    hits = sum(term[i : i + 2] in evidence for i in range(len(term) - 1))
    return 2 * hits >= len(term) - 1


def visual(item: dict) -> str:
    return " ".join(compact(item.get(k)) for k in _FIELDS)


@dataclass(frozen=True)
class Intent:
    query: str
    emotion: str = ""
    character: str = ""
    caption: str = ""

    def __post_init__(self):
        for k, n in [
            ("query", 160),
            ("emotion", 48),
            ("character", 64),
            ("caption", 100),
        ]:
            value = getattr(self, k)
            object.__setattr__(
                self, k, " ".join(value.split())[:n] if isinstance(value, str) else ""
            )

    def searches(self) -> list[str]:
        base = " ".join(dict.fromkeys(x for x in (self.query, self.emotion) if x))
        if not base:
            return []
        text = compact(base)
        options = [f"{self.character} {base}".strip(), base]
        # A short, visually grounded second search helps local indexes whose
        # descriptions lack the idiom in the original prompt.
        if _TEA in self.required and self.tea_scene:
            options.append("捧杯 端起杯子 喝水 吸饮料 惬意")
        elif self.required & _GESTURES and "surprised" in self.requested:
            options.append("震惊 惊讶 目瞪口呆 捂脸")
        elif self.required & _GESTURES and "sigh" in self.requested:
            options.append("叹气 无奈 扶额 心累")
        if self.emotion and self.query:
            options.append(self.query)
        # Search at most three times. A new search invalidates the previous slots.
        for i in sorted(motifs(text)):
            options.append(MOTIFS[i].split()[0])
        wanted = moods(compact(self.emotion)) or moods(text)
        options.extend(k for k in MOODS if k in wanted)
        if self.emotion:
            options.append(self.emotion)
        return list(dict.fromkeys(q for q in options if q))[:3]

    @cached_property
    def details(self) -> tuple[str, ...]:
        return _details(_positive(compact(self.query)))

    @cached_property
    def requested(self) -> set[str]:
        return moods(compact(self.query))

    @cached_property
    def explicit(self) -> set[str]:
        return moods(compact(self.emotion))

    @cached_property
    def required(self) -> set[int]:
        return motifs(compact(self.query) + " " + compact(self.emotion))

    @cached_property
    def tea_scene(self) -> bool:
        return bool(re.search(r"看戏|看热闹|吃瓜|围观|旁观", _positive(self.query)))

    def _near_action(self, missing: set[int], found: set[int], image: str) -> bool:
        # Only conventional reaction poses may fall back to the visible
        # reaction itself. Never infer an arbitrary missing object from a tag.
        if missing <= _GESTURES:
            if "surprised" in self.requested:
                return bool(
                    moods(image) & {"surprised"}
                    or (_BY_NAME["捂脸"] in found and "惊恐" in image)
                )
            if "sigh" in self.requested:
                return any(w in image for w in ("叹气", "叹息", "扶额", "无奈"))
        if self.tea_scene and _TEA in self.required and missing <= {_TEA, _SMILE}:
            return _TEA in found or (
                _CUP in found
                and any(w in image for w in ("喝水", "饮料", "啜饮", "品尝"))
            )
        return False

    def score(self, item: dict, *, near: bool = False) -> int:
        if self.character and compact(self.character) not in compact(
            item.get("character")
        ):
            return 0
        raw = compact(self.query)
        q = _positive(raw).strip()
        em = compact(self.emotion)
        labels = compact(
            [item.get("category"), item.get("emotion"), item.get("emotions")]
        )
        # Scenes describe possible uses. A reaction tagged “喝茶” need not show
        # any tea. Require visible details in the name, action or description.
        image = compact([item.get(k) for k in ("name", "action", "desc")])
        evidence = " ".join(
            [visual(item), compact(item.get("character")), compact(item.get("work"))]
        )
        known = labels + " " + evidence
        explicit = self.explicit
        wanted = explicit or self.requested
        primary = moods(compact(item.get("category") or item.get("emotion")))
        depicted = moods(image)
        need = self.required
        found = motifs(image)
        subjects = " ".join(
            [image, compact(item.get("character")), compact(item.get("work"))]
        )
        if any(prop in q and prop not in image for prop in _PROPS):
            return 0
        if any(not _supports(term, subjects) for term in self.details):
            return 0
        if not q and not em:
            return 0
        if q == "笑" and "笑" not in image:
            return 0
        if q == "哭" and not any(c in image for c in ("哭", "泪", "抽泣")):
            return 0
        if (q or em) in (
            "困",
            "好困",
            "犯困",
            "晚安",
            "想睡",
            "困了",
            "困倦",
        ) and "tired" not in depicted:
            return 0
        for negated in _NEGATED.findall(raw + " " + em):
            if motifs(negated) & found or moods(negated) & (primary | depicted):
                return 0
        missing = need - found
        if missing and not (near and self._near_action(missing, found, image)):
            return 0
        # A broad reaction such as 无语 does not erase a more specific
        # expression such as 嫌弃. Require the latter in the actual drawing.
        specific = self.requested & {"surprised", "disgust", "refusal"}
        if specific and (not explicit or explicit <= _REACTIONS):
            # A startled smile is a poor answer to a negative reaction, even
            # when the same prompt mentions surprise as well as rejection.
            wanted = specific & {"disgust", "refusal"} or specific
            if not related(wanted, depicted | primary):
                if not (near and missing and "surprised" in wanted and "惊恐" in image):
                    return 0
                wanted = {"fear"}
        elif "excitement" in self.requested and "happy" in explicit:
            wanted = {"excitement"}
            if "excitement" not in depicted | primary:
                return 0
        if self.tea_scene and _TEA in need and wanted <= {"troll", "relaxed", "happy"}:
            if primary & {"sad", "angry", "cry", "fear", "disgust"}:
                return 0
            wanted = set()
        if wanted and not related(wanted, primary | depicted | moods(known)):
            return 0
        if (
            wanted
            and primary
            and not related(wanted, primary)
            and not (wanted & depicted)
        ):
            return 0
        score = 12 * len(need & found) + min(6, 3 * len(self.details))
        if near and missing:
            score += 5
            if _TEA in missing and _CUP in found:
                # Both the cup and the drinking action have been confirmed.
                # Let a quieter onlooker rotate with a smiling one.
                score += 7 + 2 * int("吃瓜" in evidence or "围观" in evidence)
        if need or self.requested:
            score += 3 * len(self.requested & depicted)
            score += 2 * len(explicit & (depicted | moods(labels)))
        if len(specific) > 1 and "disgust" in specific and "disgust" in depicted:
            score += 6
        if wanted:
            score += 8 if wanted & primary else 4
            # Reward evidence in the drawing above loose genre/scene labels.
            score += 9 if wanted & depicted else 3 if related(wanted, depicted) else 0
        if em and not explicit and em not in known:
            return 0
        if em and em in known:
            score += 3
        if q and q in image:
            score += 5
        elif q and q in evidence:
            score += 2
        if not score:
            return 0
        if self.caption and moods(compact(self.caption)) & primary:
            score += 1
        return score

    def label(self, item: dict) -> str:
        # Proposed captions are hints. Copy only when supported by the chosen image.
        hint = compact(self.caption)
        seen = compact(
            [item.get(k) for k in ("name", "desc", "action", "overlay_text")]
        )
        bare = hint.strip("！!？?。~～… ")
        # A shared mood alone cannot verify additional people, actions or props.
        simple = any(bare in aliases for aliases in _ALIASES.values())
        if bare and (
            bare in seen
            or (
                simple
                and not motifs(bare)
                and moods(bare)
                & moods(compact(item.get("emotion") or item.get("category")))
            )
        ):
            return clean_text(self.caption, 72)
        return (
            clean_text(item.get("caption"), 72)
            or description(item)[:72]
            or clean_text(item.get("emotion"), 32)
            or "表情"
        )
