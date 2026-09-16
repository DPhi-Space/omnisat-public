import importlib.util
import sys
import types
from pathlib import Path

_EXAMPLE = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "examples"
    / "conops-imaging"
    / "conops_imaging.py"
)


def _load_example_module():
    spec = importlib.util.spec_from_file_location("conops_imaging", _EXAMPLE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_watch_slew_preserves_a_capture_received_before_the_window():
    example = _load_example_module()
    capture = {"image_name": "early-capture"}
    delivered = iter((capture,))

    result = example.watch_slew(
        http=None,
        camera_api="unused",
        delivered=lambda: next(delivered, None),
        opens_in_s=60,
        monotonic=lambda: 0,
    )

    assert result is capture


def test_segment_rejects_an_image_with_no_masks(monkeypatch, tmp_path):
    example = _load_example_module()
    calls = []

    class FakeResults:
        masks = None

        def save(self, *, filename: str, boxes: bool) -> None:
            assert boxes is True
            Path(filename).write_bytes(b"segmented")

    class FakeSam:
        def __init__(self, weights: str) -> None:
            calls.append(("init", weights))

        def predict(self, image: str, **_: object) -> list[FakeResults]:
            calls.append(("predict", image))
            return [FakeResults()]

    torch = types.ModuleType("torch")
    torch.cuda = types.SimpleNamespace(is_available=lambda: False)
    ultralytics = types.ModuleType("ultralytics")

    def get_attribute(name: str) -> object:
        if name == "SAM":
            return FakeSam
        raise AttributeError(name)

    ultralytics.__getattr__ = get_attribute
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "ultralytics", ultralytics)

    image = tmp_path / "capture.jpg"
    image.write_bytes(b"capture")
    weights = tmp_path / "mobile_sam.pt"
    weights.write_bytes(b"weights")
    output = tmp_path / "segmented.jpg"
    example.SAM_WEIGHTS = weights

    try:
        example.segment(image, output)
    except example.ConopsAborted as exc:
        message = str(exc)
    else:
        raise AssertionError("an unsegmented image continued through the pipeline")

    assert calls == [("init", str(weights)), ("predict", str(image))]
    assert "no masks" in message
    assert not output.exists()
