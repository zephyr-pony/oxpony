"""出站审计（D160 的另一半）：LLM 之外的每一次主动出网也记一行。

`agent/usage.py` 只记大模型调用——那是出站的大头，但不是全部：语音合成、天气、
搜索、抓网页、高德、生活数据、推送、智能家居也都出网。`docs/egress.md` 让用户
「看数据账本核对出站次数」，账本里却没有这些的数——自证的话对不上（2026-12-13
整体审查发现）。这里补齐：每个出站点一行 `record(kind, host)`，账本的
「其它出站」按「类型 + 域名」聚合计数。

和思考/用量日志同一待遇：观测数据，不是用户资产；写失败静默丢（审计是旁路，
不能影响任何功能）；`USAGE_LOG_ENABLED=0` 时一起关。host 只留域名——路径和
query 里可能带 key，不进日志。新增出站点（新工具 / 新适配器）要打点，否则账本
又自证不了。
"""
import json
import os
import threading
import time
from datetime import date, timedelta

from agent.usage import host_of
from config import DATA_DIR, USAGE_LOG_ENABLED

ENABLED = bool(USAGE_LOG_ENABLED)
MAX_BYTES = 2 * 1024 * 1024
LOG_PATH = os.path.join(DATA_DIR, "egress.jsonl")
_lock = threading.Lock()

# 账本上给人看的名字；新增 kind 时同步加这里。
KIND_LABELS = {
    "tts": "语音合成（edge）",
    "weather": "天气",
    "search": "上网搜索",
    "fetch": "抓网页",
    "amap": "高德",
    "life": "生活数据",
    "bus": "实时公交",
    "push": "Web 推送",
    "home": "智能家居",
}


def record(kind, host):
    """记一次出站。host 收成域名（不带路径和参数）；写失败不影响功能。"""
    if not ENABLED:
        return
    host = host_of(host)
    if not host:
        return
    entry = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "kind": str(kind or "other")[:16],
        "host": host,
    }
    line = json.dumps(entry, ensure_ascii=False)
    try:
        with _lock:
            folder = os.path.dirname(LOG_PATH)
            if folder:
                os.makedirs(folder, exist_ok=True)
            if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > MAX_BYTES:
                os.replace(LOG_PATH, LOG_PATH + ".1")
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except OSError:
        pass


def summary(days=30):
    """最近 N 天按「类型 + 域名」聚合计数，次数多的在前。"""
    try:
        days = max(1, min(int(days or 30), 90))
    except (TypeError, ValueError):
        days = 30
    oldest = (date.today() - timedelta(days=days - 1)).isoformat()
    by_key = {}
    total = 0
    try:
        with _lock:
            with open(LOG_PATH, "r", encoding="utf-8") as fh:
                lines = fh.readlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        host = str(item.get("host") or "")
        if not host:
            continue          # record() 不会写空 host；手工编辑的坏行不计数
        day = str(item.get("at") or "")[:10]
        if not day or day < oldest:
            continue
        key = (str(item.get("kind") or "other"), host)
        by_key[key] = by_key.get(key, 0) + 1
        total += 1
    rows = [
        {
            "kind": kind,
            "label": KIND_LABELS.get(kind, kind),
            "host": host,
            "calls": calls,
        }
        for (kind, host), calls in by_key.items()
    ]
    rows.sort(key=lambda row: -row["calls"])
    return {"days_window": days, "total": total, "rows": rows}
