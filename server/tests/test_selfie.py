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
