"""出站审计（agent/egress.py）：记录、汇总、开关、坏行跳过。

账本靠它回答「LLM 之外还向外发了什么」；docs/egress.md 的自验也指到这里。
"""
import json

from agent import egress


def test_record_and_summary_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setattr(egress, "LOG_PATH", str(tmp_path / "egress.jsonl"))
    monkeypatch.setattr(egress, "ENABLED", True)
    egress.record("tts", "https://speech.platform.bing.com/conn?k=secret")
    egress.record("tts", "speech.platform.bing.com")
    egress.record("amap", "https://restapi.amap.com/v3/geocode/geo")

    data = egress.summary(30)
    assert data["days_window"] == 30
    assert data["total"] == 3
    rows = {(r["kind"], r["host"]): r["calls"] for r in data["rows"]}
    assert rows[("tts", "speech.platform.bing.com")] == 2
    assert rows[("amap", "restapi.amap.com")] == 1
    # query 里可能带 key：只留域名，参数不进日志
    assert all("secret" not in json.dumps(r) for r in data["rows"])
    # 给人看的名字跟上了
    labels = {r["kind"]: r["label"] for r in data["rows"]}
    assert labels["tts"] == "语音合成（edge）"
    assert labels["amap"] == "高德"


def test_disabled_switch_writes_nothing(monkeypatch, tmp_path):
    """USAGE_LOG_ENABLED=0 时整体关闭：一个字节都不落盘。"""
    path = tmp_path / "egress.jsonl"
    monkeypatch.setattr(egress, "LOG_PATH", str(path))
    monkeypatch.setattr(egress, "ENABLED", False)
    egress.record("tts", "speech.platform.bing.com")
    assert not path.exists()
    assert egress.summary(30)["total"] == 0


def test_summary_skips_broken_lines_and_old_entries(monkeypatch, tmp_path):
    """坏行不炸汇总；窗口外的旧记录不计入。"""
    path = tmp_path / "egress.jsonl"
    path.write_text(
        '{"at":"2099-01-01T00:00:00","kind":"tts","host":"a.com"}\n'
        "不是JSON\n"
        '{"at":"2099-01-01T00:00:00"}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(egress, "LOG_PATH", str(path))
    monkeypatch.setattr(egress, "ENABLED", True)
    data = egress.summary(30)
    assert data["total"] == 1
    assert data["rows"][0]["host"] == "a.com"


def test_empty_host_is_not_recorded(monkeypatch, tmp_path):
    """没有域名的出站（不该有）不记空行。"""
    monkeypatch.setattr(egress, "LOG_PATH", str(tmp_path / "egress.jsonl"))
    monkeypatch.setattr(egress, "ENABLED", True)
    egress.record("tts", "")
    egress.record("tts", None)
    assert not (tmp_path / "egress.jsonl").exists()
