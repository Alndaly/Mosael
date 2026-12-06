"""删掉的能力档案,用户存下的 `profile:<id>` 指针要改指接替它的那份。

2026-12 方舟 Seedream 3.0 / 4.x、Seedance 1.x 关停,对应的四份档案随之删除。档案 id 是用户在自己那行
模型上存下的指针;只删档案不改指针，那行模型就变回「还没认出来」,生成参数整块消失。
"""
from __future__ import annotations

from app.core.db import SessionLocal
from app.db.migrations import (
    _RETIRED_CAPABILITY_PROFILES,
    _migrate_retired_capability_profiles_point_at_their_successor,
)
from app.domain.generation_catalog import CAPABILITY_PROFILES
from tests.util import fresh_client


def test_every_successor_is_a_live_profile_and_every_retired_one_is_gone() -> None:
    for retired, successor in _RETIRED_CAPABILITY_PROFILES.items():
        assert retired not in CAPABILITY_PROFILES, f"{retired} 还在目录里，就不该迁走"
        assert successor in CAPABILITY_PROFILES, f"{retired} 指向的 {successor} 不存在"


def test_both_stored_refs_move_to_the_successor() -> None:
    from app.db.models import GenerationCapabilityDeclaration, ProviderModel, ProviderProfile

    fresh_client()
    with SessionLocal() as db:
        profile = ProviderProfile(owner_user_id="u1", vendor="bytedance", name="火山", enabled=True)
        db.add(profile)
        db.flush()
        legacy = ProviderModel(provider_profile_id=profile.id, model_id="my-seedream", enabled=True,
                               capability_ids=["image"], generation_capability_ref="profile:seedream-4-image")
        declared = ProviderModel(provider_profile_id=profile.id, model_id="my-seedance", enabled=True,
                                 capability_ids=["video"])
        db.add_all([legacy, declared])
        db.flush()
        declaration = GenerationCapabilityDeclaration(provider_model_id=declared.id, kind="video",
                                                      catalog_ref="profile:seedance-1-video")
        db.add(declaration)
        db.commit()
        legacy_id, declaration_id = legacy.id, declaration.id

    _migrate_retired_capability_profiles_point_at_their_successor()
    _migrate_retired_capability_profiles_point_at_their_successor()  # 幂等

    with SessionLocal() as db:
        assert db.get(ProviderModel, legacy_id).generation_capability_ref == "profile:seedream-5-image"
        assert db.get(GenerationCapabilityDeclaration, declaration_id).catalog_ref == "profile:seedance-25-video"
