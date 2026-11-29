import base64

import pytest

from hera import images
from hera.images import GenerationError, generate_horde, generate_with_fallback


def test_pollinations_success_does_not_use_fallback(monkeypatch) -> None:
    monkeypatch.setattr(images, "generate", lambda prompt: b"primary")
    monkeypatch.setattr(images, "generate_horde", lambda prompt, **kwargs: b"fallback")
    assert generate_with_fallback("prompt") == b"primary"


def test_exhausted_pollinations_uses_anonymous_horde(monkeypatch) -> None:
    def fail(prompt):
        raise GenerationError("Pollinations returned HTTP 402")

    monkeypatch.setattr(images, "generate", fail)
    monkeypatch.setattr(images, "generate_horde", lambda prompt, **kwargs: b"fallback")
    assert generate_with_fallback("prompt") == b"fallback"


def test_provider_errors_do_not_echo_the_prompt(monkeypatch) -> None:
    def fail(prompt):
        raise GenerationError("Pollinations returned HTTP 402")

    def fail_horde(prompt, **kwargs):
        raise GenerationError("AI Horde timed out")

    monkeypatch.setattr(images, "generate", fail)
    monkeypatch.setattr(images, "generate_horde", fail_horde)
    with pytest.raises(GenerationError) as caught:
        generate_with_fallback("private prompt")
    assert "private prompt" not in str(caught.value)


def test_horde_fetches_returned_image_url() -> None:
    result = generate_horde(
        "prompt",
        submit=lambda prompt: "job-1",
        status=lambda job: {"done": True, "generations": [{"img": "https://example.com/image.png"}]},
        fetch=lambda url: b"image",
        sleep=lambda seconds: None,
    )
    assert result == b"image"


def test_horde_accepts_base64_image_data() -> None:
    encoded = base64.b64encode(b"image").decode()
    result = generate_horde(
        "prompt",
        submit=lambda prompt: "job-1",
        status=lambda job: {"done": True, "generations": [{"img": encoded}]},
        sleep=lambda seconds: None,
    )
    assert result == b"image"


def test_horde_img2img_passes_identity_reference() -> None:
    seen = {}

    def submit(prompt, *, source_image, denoising_strength):
        seen.update(prompt=prompt, source_image=source_image, denoising_strength=denoising_strength)
        return "job-1"

    result = generate_horde(
        "portrait",
        submit=submit,
        status=lambda job: {"done": True, "generations": [{"img": base64.b64encode(b"image").decode()}]},
        sleep=lambda seconds: None,
        source_image=b"reference",
        denoising_strength=0.55,
    )
    assert result == b"image"
    assert base64.b64decode(seen["source_image"]) == b"reference"
    assert seen["denoising_strength"] == 0.55
