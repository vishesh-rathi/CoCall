from cocall.config import Settings


def test_settings_default_to_tokyo_region() -> None:
    assert Settings().recall_region_base_url.startswith("https://ap-northeast-1.recall.ai")
