import pytest

from gh_desk_widget.settings import Settings, settings_path


@pytest.fixture(autouse=True)
def appdata(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))


def test_round_trip():
    Settings(x=-900, y=40, topmost=True, hide_bots=True).save()
    assert Settings.load() == Settings(x=-900, y=40, topmost=True, hide_bots=True)


@pytest.mark.parametrize("text", ["", "not json", "[]", '{"x": "left"}'])
def test_bad_file_falls_back_to_defaults(text):
    settings_path().parent.mkdir(parents=True)
    settings_path().write_text(text)
    assert Settings.load() == Settings()
