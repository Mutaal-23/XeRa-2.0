from hera import selfie
from hera.images import GenerationError
from hera.selfie import build_prompt


def test_selfie_prompt_has_stable_identity_and_requested_outfit() -> None:
    prompt = build_prompt("green dress", pose="gentle wave", scene="sunlit garden")
    assert "Hera" in prompt
    assert "green dress" in prompt
    assert "gentle wave" in prompt
    assert "sunlit garden" in prompt
    assert "Fully clothed" in prompt
    assert "no watermark" in prompt


def test_selfie_prompt_truncates_untrusted_fields() -> None:
    prompt = build_prompt("x" * 500, pose="y" * 500, scene="z" * 500)
    assert len(prompt) < 900
    assert "x" * 201 not in prompt


def test_portrait_uses_reference_conditioned_generation(monkeypatch, tmp_path) -> None:
    reference = tmp_path / "hera.png"
    reference.write_bytes(b"face")
    seen = {}

    def generate(prompt, **kwargs):
        seen.update(prompt=prompt, **kwargs)
        return b"portrait"

    monkeypatch.setattr(selfie, "reference_image", lambda: reference)
    monkeypatch.setattr(selfie, "generate_horde", generate)
    monkeypatch.setattr(selfie, "generate_with_fallback", lambda prompt: b"wrong-face")

    assert selfie.generate_portrait("Hera in black") == b"portrait"
    assert seen["source_image"] == b"face"
    assert seen["denoising_strength"] == 0.55
    assert "exact identity reference" in seen["prompt"]


def test_portrait_falls_back_to_detailed_text_generation_when_queue_fails(monkeypatch, tmp_path) -> None:
    reference = tmp_path / "hera.png"
    reference.write_bytes(b"face")
    monkeypatch.setattr(selfie, "reference_image", lambda: reference)

    def fail(*args, **kwargs):
        raise GenerationError("queue busy")

    monkeypatch.setattr(selfie, "generate_horde", fail)
    monkeypatch.setattr(selfie, "generate", lambda prompt: b"fallback")
    assert selfie.generate_portrait("Hera") == b"fallback"


def test_portrait_uses_provider_fallback_without_reference(monkeypatch) -> None:
    monkeypatch.setattr(selfie, "reference_image", lambda: None)
    monkeypatch.setattr(selfie, "generate_with_fallback", lambda prompt: b"fallback")
    assert selfie.generate_portrait("Hera") == b"fallback"
