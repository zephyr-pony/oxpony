"""说话人 embedding 提取：模型不在/音频太短要如实返回 None，别硬凑一个向量。"""
import pytest

from adapters import device_speaker


class _FakeStream:
    def __init__(self, ready=True):
        self.ready = ready
        self.samples = None
        self.finished = False

    def accept_waveform(self, sample_rate, samples):
        assert sample_rate == 16000
        self.samples = samples

    def input_finished(self):
        self.finished = True


class _FakeExtractor:
    dim = 3

    def __init__(self, ready=True, value=(0.1, 0.2, 0.3)):
        self.ready = ready
        self.value = list(value)
        self.streams = []

    def create_stream(self):
        stream = _FakeStream(self.ready)
        self.streams.append(stream)
        return stream

    def is_ready(self, stream):
        return stream.ready

    def compute(self, stream):
        return list(self.value)


def _embedder(monkeypatch, extractor):
    embedder = device_speaker.SpeakerEmbedder("/nowhere/speaker.onnx")
    monkeypatch.setattr(embedder, "available", lambda: True)
    monkeypatch.setattr(embedder, "_load", lambda: extractor)
    return embedder


def test_short_audio_cannot_be_embedded(monkeypatch):
    """「嗯」「停」这种太短的音频算不出稳定声纹。"""
    embedder = _embedder(monkeypatch, _FakeExtractor())
    assert embedder.embed_pcm(b"\x00\x00" * 100) is None


def test_long_enough_audio_returns_a_vector(monkeypatch):
    extractor = _FakeExtractor()
    embedder = _embedder(monkeypatch, extractor)
    vector = embedder.embed_pcm(b"\x00\x00" * 16000)

    assert vector == [0.1, 0.2, 0.3]
    assert extractor.streams[0].samples is not None
    assert extractor.streams[0].finished is True


def test_not_ready_stream_returns_none(monkeypatch):
    embedder = _embedder(monkeypatch, _FakeExtractor(ready=False))
    assert embedder.embed_pcm(b"\x00\x00" * 16000) is None


def test_missing_model_raises_instead_of_pretending():
    embedder = device_speaker.SpeakerEmbedder("/nowhere/speaker.onnx")
    assert embedder.files_present() is False
    assert embedder.available() is False
    with pytest.raises(RuntimeError):
        embedder.embed_pcm(b"\x00\x00" * 16000)


def test_wrong_sample_rate_is_rejected(monkeypatch):
    embedder = _embedder(monkeypatch, _FakeExtractor())
    with pytest.raises(ValueError):
        embedder.embed_pcm(b"\x00\x00" * 16000, sample_rate=24000)


def test_enroll_floor_does_not_follow_the_identify_floor(monkeypatch):
    """D158 放宽的是**判定**（0.5 秒），登记仍要 1 秒（2026-12-13 审查修正）。

    短样本登记进去的向量抖，会污染之后每一次判定；所以判定放行 0.5 秒、
    登记依然拒收，直到攒够 1 秒。
    """
    embedder = device_speaker.SpeakerEmbedder("/nowhere/speaker.onnx", min_seconds=0.5)
    monkeypatch.setattr(embedder, "available", lambda: True)
    monkeypatch.setattr(embedder, "_load", lambda: _FakeExtractor())

    half_second = b"\x00\x00" * 8000        # 0.5 秒
    full_second = b"\x00\x00" * 16000       # 1 秒
    # 判定：0.5 秒放行
    assert embedder.embed_pcm(half_second) == [0.1, 0.2, 0.3]
    # 登记：同样 0.5 秒拒收，1 秒才给
    assert embedder.embed_pcm(half_second, enroll=True) is None
    assert embedder.embed_pcm(full_second, enroll=True) == [0.1, 0.2, 0.3]
