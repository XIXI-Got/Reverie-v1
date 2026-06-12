# ============================================================
# T12: Language detection + English tokenization / matching
# ============================================================

import pytest

from utils import SimpleBM25, detect_text_language, tokenize_text
from memory_match import extract_keywords, extract_bigrams, text_matches_query
from narrative_window import narrative_window_rules, _window_select_system


class TestDetectTextLanguage:
    def test_empty_defaults_zh(self):
        assert detect_text_language("") == "zh"
        assert detect_text_language("   ") == "zh"

    def test_pure_english(self):
        assert detect_text_language("What happened with the quantum experiment?") == "en"

    def test_pure_chinese(self):
        assert detect_text_language("量子纠缠实验记录") == "zh"

    def test_mixed_mostly_english(self):
        assert detect_text_language("Use asyncio for the event loop task") == "en"

    def test_mixed_mostly_chinese(self):
        assert detect_text_language("今天讨论了Python异步编程的细节") == "zh"


class TestTokenizeText:
    def test_english_whitespace_tokens(self):
        toks = tokenize_text("The quick brown fox jumps", lang="en")
        assert "the" in toks
        assert "quick" in toks
        assert "fox" in toks

    def test_chinese_jieba_tokens(self):
        toks = tokenize_text("记忆浮现调度器", lang="zh")
        assert len(toks) >= 2

    def test_auto_detect_english(self):
        toks = tokenize_text("memory surfacing scheduler")
        assert "memory" in toks
        assert "surfacing" in toks


class TestSimpleBM25English:
    def test_english_query_ranks_matching_doc(self):
        docs = [
            ("a", "Python asyncio event loop tutorial"),
            ("b", "量子纠缠贝尔不等式实验"),
        ]
        bm = SimpleBM25(docs)
        scores = bm.get_scores("asyncio event loop")
        assert scores["a"] > scores["b"]

    def test_chinese_query_unchanged(self):
        docs = [
            ("a", "量子纠缠贝尔不等式实验验证"),
            ("b", "Python asyncio event loop"),
        ]
        bm = SimpleBM25(docs)
        scores = bm.get_scores("贝尔不等式")
        assert scores["a"] >= scores["b"]


class TestMemoryMatchEnglish:
    def test_english_keywords_no_cjk_bigrams(self):
        kws = extract_keywords("What about the database migration?", fuzzy=True)
        assert "database" in kws
        assert "migration" in kws
        assert not any("\u4e00" <= c <= "\u9fff" for kw in kws for c in kw)

    def test_chinese_fuzzy_still_uses_bigrams(self):
        kws = extract_keywords("软件工程", fuzzy=True)
        assert "软件工程" in kws or "软件" in kws
        assert extract_bigrams("软件") == ["软件"]

    def test_english_text_match(self):
        hay = "We discussed the database migration plan last week."
        assert text_matches_query(hay, "database migration", mode="fuzzy")
        assert text_matches_query(hay, "quantum", mode="fuzzy") is False


class TestNarrativeWindowTemplates:
    def test_rules_branch_by_language(self):
        assert "Memory surfacing" in narrative_window_rules("continue the story", lang="en")
        assert "记忆浮现" in narrative_window_rules("继续讲", lang="zh")

    def test_system_prompt_branch(self):
        assert "memory surfacing scheduler" in _window_select_system("en").lower()
        assert "记忆浮现调度器" in _window_select_system("zh")
