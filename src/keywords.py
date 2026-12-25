from __future__ import annotations

import json
import logging
import random
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.utils import parsedate_to_datetime
from typing import Any, Callable

import requests

log = logging.getLogger("bing_rewards")

FALLBACK_ZH = [
    "人工智能发展趋势", "今日科技新闻", "冬季健康养生", "呼伦贝尔旅游", "新能源汽车",
    "世界文化遗产", "中国空间站", "摄影作品欣赏", "咖啡制作方法", "阅读的好处",
    "城市夜景拍摄", "滑雪入门技巧", "智能家居", "云计算基础", "传统节日习俗",
    "国宝大熊猫", "低碳生活方式", "天文知识科普", "古代建筑之美", "户外运动装备",
    "家常菜做法", "冬季热饮", "电影推荐", "经典音乐赏析", "自然风光",
    "数字化生活", "网络安全常识", "高效学习方法", "趣味数学", "生物多样性",
    "清洁能源", "博物馆展览", "夜间星空", "周末短途旅行", "健身基础知识",
    "园艺种植技巧", "中华美食文化", "现代文学作品", "海洋科学知识", "交通安全知识",
]
FALLBACK_EN = [
    "technology news", "weather today", "space exploration", "healthy recipes", "travel ideas",
    "science discoveries", "world history", "nature photography", "music theory", "movie reviews",
    "electric vehicles", "renewable energy", "artificial intelligence", "winter sports", "home gardening",
    "classic literature", "modern architecture", "wildlife conservation", "coffee brewing", "fitness tips",
    "astronomy basics", "cultural heritage", "digital art", "ocean life", "national parks",
    "productivity tips", "cybersecurity basics", "public speaking", "creative writing", "weekend destinations",
]
HOT_SOURCES: list[tuple[str, str, Callable[[str], list[str]]]] = []


def _json_items(text: str, path: list[str]) -> list[str]:
    try:
        value: Any = json.loads(text)
        for key in path:
            if isinstance(value, list):
                value = value[0]
            value = value.get(key, []) if isinstance(value, dict) else []
        if not isinstance(value, list):
            return []
        result = []
        for item in value:
            if isinstance(item, dict):
                for field in ("Title", "word", "title", "desc"):
                    if item.get(field):
                        result.append(str(item[field]))
                        break
        return result
    except (ValueError, TypeError, IndexError):
        return []


def parse_trends_titles(text: str) -> list[str]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    titles = []
    for element in root.iter():
        if element.tag.endswith("news_item_title") and element.text:
            titles.append(element.text.strip())
    return titles


def _clean_words(words: list[str], max_length: int = 100) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in words:
        word = re.sub(r"\s+", " ", str(raw)).strip()
        if not (2 <= len(word) <= max_length) or word.isdigit():
            continue
        key = word.casefold()
        if key not in seen:
            seen.add(key)
            result.append(word)
    return result


def _get(url: str, timeout: int = 12) -> str:
    response = requests.get(
        url,
        timeout=timeout,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/144 Safari/537.36"},
    )
    response.raise_for_status()
    return response.text


HOT_SOURCES = [
    ("今日头条", "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc", lambda text: _json_items(text, ["data"])),
    ("微博", "https://m.weibo.cn/api/container/getIndex?containerid=106003type%3D25%26t%3D3%26disable_hot%3D1%26filter_type%3Drealtimehot", lambda text: _json_items(text, ["data", "cards", "card_group"])),
    ("百度", "https://top.baidu.com/api/board?tab=realtime", lambda text: _json_items(text, ["data", "cards", "content"])),
    ("腾讯新闻", "https://r.inews.qq.com/gw/event/hot_ranking_list?page_size=50", lambda text: _json_items(text, ["idlist", "newslist"])),
]


def parse_custom_words(text: str) -> list[str]:
    return _clean_words(re.split(r"[\r\n,，;；]+", text or ""))


def _fetch_chinese() -> list[str]:
    words: list[str] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(_get, url): (name, parser) for name, url, parser in HOT_SOURCES}
        for future in as_completed(futures, timeout=18):
            name, parser = futures[future]
            try:
                words.extend(parser(future.result()))
            except Exception as exc:
                log.info("热词源 %s 获取失败：%s", name, type(exc).__name__)
    return _clean_words(words, 40)


def _fetch_english() -> list[str]:
    words: list[str] = []
    urls = ["https://trends.google.com/trending/rss?geo=US", "https://trends.google.com/trending/rss?geo=GB"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_get, url) for url in urls]
        for future in as_completed(futures, timeout=18):
            try:
                words.extend(parse_trends_titles(future.result()))
            except Exception as exc:
                log.info("英文热词获取失败：%s", type(exc).__name__)
    if len(words) < 20:
        try:
            seeds = ["news", "weather", "movies", "sports", "technology", "travel"]
            with ThreadPoolExecutor(max_workers=3) as pool:
                futures = [pool.submit(_get, f"https://api.bing.com/osjson.aspx?query={seed}&market=en-US") for seed in seeds]
                for future in as_completed(futures, timeout=15):
                    try:
                        data = json.loads(future.result())
                        if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
                            words.extend(str(item) for item in data[1])
                    except Exception:
                        pass
        except Exception:
            pass
    return _clean_words(words, 100)


def get_search_words(source: str, custom_text: str, needed: int) -> list[str]:
    custom = parse_custom_words(custom_text)
    if source == "custom" and custom:
        words = custom
    else:
        try:
            words = _fetch_english() if source == "english" else _fetch_chinese()
        except Exception as exc:
            log.info("热词抓取失败，使用本地词库：%s", type(exc).__name__)
            words = []
        fallback = FALLBACK_EN if source == "english" else FALLBACK_ZH
        words = _clean_words(custom + words + fallback)
    if not words:
        words = list(FALLBACK_ZH)
    random.shuffle(words)
    while len(words) < needed:
        words.extend(words[: max(1, needed - len(words))])
    return words[:needed]
