import pytest
from core.media import verify_quality
from utils.common import StudioError


@pytest.mark.parametrize("key,value", [("width", 1280), ("height", 720), ("fps", 30)])
def test_quality_mismatch(key, value):
    expected = {"width": 1920, "height": 1080, "fps": 24, "vcodec": "avc1"}
    expected[key] = value
    with pytest.raises(StudioError) as error:
        verify_quality({"selected_formats": [expected]}, {"streams": [{"codec_type": "video", "width": 1920, "height": 1080, "avg_frame_rate": "24/1"}]})
    assert error.value.code == "quality_mismatch"
