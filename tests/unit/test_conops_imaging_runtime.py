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

    image = tmp_path / "capture.png"
    image.write_bytes(b"capture")
    weights = tmp_path / "mobile_sam.pt"
    weights.write_bytes(b"weights")
    output = tmp_path / "segmented.png"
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


def test_driver_saves_four_results_without_callback(monkeypatch, tmp_path, capsys):
    example = _load_example_module()
    monkeypatch.delenv('DOWNLINK_CALLBACK_URL', raising=False)
    monkeypatch.setattr(example, 'RUN_DIRECTORY', tmp_path)
    monkeypatch.setattr(example, 'requested_catalog', lambda: [])
    monkeypatch.setattr(example, 'plan_capture', lambda *a, **k: {'name': 'Rome', 'lat': 1, 'lon': 2, 'capture_id': 'c'})
    monkeypatch.setattr(example, 'follow_capture', lambda *a: {'assets': ['p']})
    def save(name):
        path = tmp_path / name
        path.write_text('result')
        return path
    monkeypatch.setattr(example, 'fetch_product', lambda *a: (save('capture.png'), {'byte_size': 6}))
    monkeypatch.setattr(example, 'segment', lambda *a: (save('segmented.png'), {}))
    monkeypatch.setattr(example, 'characterise', lambda *a: save('pass.json'))
    monkeypatch.setattr(example, 'analyse', lambda *a: 'description')
    def unexpected_request(*a, **k):
        raise AssertionError('Unexpected network request')
    monkeypatch.setattr(example, 'http_json', unexpected_request)
    example.run_driver()
    assert len(list(tmp_path.iterdir())) == 4
    assert 'phase=done' in capsys.readouterr().out


def test_vision_input_downscales_the_live_capture_shape(monkeypatch, tmp_path):
    example = _load_example_module()
    image = tmp_path / "capture.png"
    image.write_bytes(b"full-resolution")
    frame = types.SimpleNamespace(shape=(4717, 1024, 3))
    resized = object()

    def resize(value, dimensions, *, interpolation):
        assert value is frame
        assert dimensions == (222, 1024)
        assert interpolation == 3
        return resized

    def encode(extension, value):
        assert extension == ".png"
        assert value is resized
        return True, types.SimpleNamespace(tobytes=lambda: b"bounded")

    cv2 = types.SimpleNamespace(
        imread=lambda path: frame, resize=resize, imencode=encode, INTER_AREA=3
    )
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    assert example.vision_image_payload(image) == ("image/png", b"bounded")
    assert image.read_bytes() == b"full-resolution"
