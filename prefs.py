"""賞品の好み(config.yaml の prize_exclude / anime_game_words / cute_characters)。"""
import re, yaml
_cfg = None
def cfg():
    global _cfg
    if _cfg is None: _cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
    return _cfg

def is_cute(text):
    return any(w.lower() in text.lower() for w in cfg().get("cute_characters", []))

def excluded(text):
    """除外理由を返す(対象なら空文字)。可愛いキャラクター(ちいかわ・サンリオ等)はアニメ除外の対象外。"""
    t = text or ""
    for w in cfg().get("prize_exclude", []):
        if w in t: return f"賞品の好みで除外: {w}"
    if not is_cute(t):
        for w in cfg().get("anime_game_words", []):
            if w.lower() in t.lower(): return f"興味のないジャンルのため除外: {w}"
    return ""

def boost(text):
    return 3 if is_cute(text or "") else 0
