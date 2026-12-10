"""A web request never downloads the embedding model: with an empty cache, `request_embedder` falls back to lexical."""

from pathlib import Path

from app.core.config import Settings
from app.modules.generator.plugins.embedders import LexicalEmbedder, request_embedder


def test_request_embedder_falls_back_to_lexical_without_a_cached_model(tmp_path: Path) -> None:
    settings = Settings(embedder="fastembed", embedding_cache_dir=tmp_path)
    embedder = request_embedder(settings)
    vectors = embedder.embed(["refund my order", "refund my order!"])
    assert embedder.name == LexicalEmbedder.name
    assert vectors == LexicalEmbedder().embed(["refund my order", "refund my order!"])


def test_request_embedder_uses_the_configured_embedder_when_not_fastembed() -> None:
    assert request_embedder(Settings(embedder="lexical")).name == LexicalEmbedder.name
