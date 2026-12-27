"""离线估算需匹配固定版本的真实清单，下载量越过估算值后停止显示百分比。"""

from __future__ import annotations

from app.ai.runtime import download_state, qwen_models, tts_models


def test_the_qwen_base_estimate_matches_the_real_repo() -> None:
    """Qwen3-TTS-12Hz-0.6B-Base 的主权重、声码器和配置文件均计入快照。"""
    clone = tts_models.MODELS_BY_ID[qwen_models.CLONE_ENGINE_ID]

    assert clone.expected_bytes == qwen_models.CLONE_MODEL.total_bytes == 2_516_106_051


def test_the_f5_estimate_is_left_alone() -> None:
    """F5 只下一个 1.35 GB 的检查点 + 0.05 GB 的 vocos —— 1.5 GB 是对的,别顺手改坏。"""
    f5 = tts_models.MODELS_BY_ID["f5-tts"]

    assert 1_000_000_000 <= f5.expected_bytes <= 2_000_000_000


def test_a_disproven_estimate_stops_being_a_denominator(monkeypatch) -> None:
    """实测越过估计值 = 估计被证伪。那一刻起不再报分母,免得画出一根满的条。"""
    monkeypatch.setattr(tts_models, "_is_installed", lambda engine: False)
    engine = tts_models.MODELS_BY_ID[qwen_models.CLONE_ENGINE_ID]
    monkeypatch.setattr(tts_models, "_measure", lambda item: engine.expected_bytes + 1_000_000_000)
    tts_models._store.set(
        engine.id,
        download_state.DownloadProgress(status="downloading", downloaded=engine.expected_bytes + 1_000_000_000,
                         total=engine.expected_bytes, message="下载中"),
    )
    try:
        row = tts_models.get_status(engine.id)
        assert row["total_bytes"] == 0, f"还在拿一个已经被证伪的数当分母:{row}"
        assert row["downloaded_bytes"] > 0, "分母没了,分子还得在 —— 否则界面什么都说不出来"
    finally:
        tts_models._store.clear(engine.id)


def test_a_sane_estimate_still_draws_the_bar() -> None:
    """这道闸只挡"已经被证伪"的那一段,正常下载照常有进度条。"""
    engine = tts_models.MODELS_BY_ID[qwen_models.CLONE_ENGINE_ID]
    tts_models._store.set(
        engine.id,
        download_state.DownloadProgress(status="downloading", downloaded=engine.expected_bytes // 3,
                         total=engine.expected_bytes, message="下载中"),
    )
    try:
        row = tts_models.get_status(engine.id)
        assert row["total_bytes"] == engine.expected_bytes
    finally:
        tts_models._store.clear(engine.id)
