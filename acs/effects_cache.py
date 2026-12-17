"""Bounded LRU Effect, Thumbnail & Caption-Layout Cache Manager."""
from .resource_budget import BUDGET


class EffectsCacheManager:
    """Prevents repeated processing of unchanged effect frames, caption glyphs, and thumbnails."""

    def __init__(self, budget=BUDGET):
        self.effects_cache = budget.get_cache("effects", max_items=180, max_mb=128.0)
        self.thumb_cache = budget.get_cache("thumbs", max_items=300, max_mb=96.0)
        self.caption_cache = budget.get_cache("captions_layout", max_items=240, max_mb=32.0)

    def get_effect_frame(self, clip_id, frame_key: int, params_sig: str):
        return self.effects_cache.get((str(clip_id), int(frame_key), str(params_sig)))

    def put_effect_frame(self, clip_id, frame_key: int, params_sig: str, image):
        self.effects_cache.put((str(clip_id), int(frame_key), str(params_sig)), image)

    def invalidate_clip(self, clip_id):
        # Clear bounded items cleanly without disrupting other caches
        self.effects_cache.trim_fraction(0.25)

    def get_caption_layout(self, cap_sig: str):
        return self.caption_cache.get(str(cap_sig))

    def put_caption_layout(self, cap_sig: str, rendered_obj):
        self.caption_cache.put(str(cap_sig), rendered_obj)

    def clear_all(self):
        self.effects_cache.clear()
        self.thumb_cache.clear()
        self.caption_cache.clear()


FX_CACHE = EffectsCacheManager()
