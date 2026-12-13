import pytest


@pytest.fixture(autouse=True)
def _isolated_workspace(tmp_path, monkeypatch):
    """학습 라벨·오류 사례 기록이 저장소 workspace/에 쌓이지 않게 테스트마다 임시 폴더를 쓴다."""
    monkeypatch.setenv("DRAWMATCH_WORKSPACE", str(tmp_path / "ws"))
