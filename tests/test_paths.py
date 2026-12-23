from __future__ import annotations

from miner import __version__, paths


def _setup_base(monkeypatch, tmp_path):
    base = tmp_path / "config"
    base.mkdir()
    monkeypatch.setattr(paths, "_base_dir", lambda: base)
    monkeypatch.setattr(paths, "is_portable", lambda: False)
    return base


def test_app_identity_uses_t_miner() -> None:
    assert __version__ == "1.0"
    assert paths.APP_DIR_NAME == "TMiner"


def test_data_dir_uses_t_miner(monkeypatch, tmp_path) -> None:
    base = _setup_base(monkeypatch, tmp_path)
    assert paths.data_dir() == base / "TMiner"


def test_ensure_dirs_creates_data_folders(monkeypatch, tmp_path) -> None:
    base = _setup_base(monkeypatch, tmp_path)

    paths.ensure_dirs()

    target = base / "TMiner"
    assert target.is_dir()
    assert (target / "state").is_dir()
    assert (target / "logs").is_dir()
    assert not (target / "config.json").exists()
