"""No small model writes or signs off a verdict (owner: the AI must make proper decisions)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobs"))
import models, review


def test_small_models_are_not_capable():
    assert not models.capable("liquid/lfm-3-1.7b:free")
    assert not models.capable("meta-llama/llama-3.2-3b-instruct:free")
    assert not models.capable("someone/unknown-model:free")
    assert models.capable("nvidia/nemotron-3-ultra-550b-a55b:free")
    assert models.capable("z-ai/glm-5.3:free")
    assert not models.capable("nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free")   # 3B active per word (owner, 19 Dec)
    assert not models.capable("google/gemma-4-26b-a4b-it:free")
    assert models.capable("google/gemma-4-31b-it:free")


def test_reviewer_never_a_small_model():
    chain = ["gemini:gemini-x", "openrouter:big/model-70b:free", "openrouter:liquid/lfm-3-1.7b:free", "openrouter:openrouter/free"]
    assert review.pick_reviewer(chain, ["gemini:gemini-x"]) == ["openrouter:big/model-70b:free"]
