from app import settings


def test_file_load_and_process_precedence(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("INTENTLOCK_TEST_VALUE=file\nINTENTLOCK_FILE_ONLY=loaded\n", encoding="utf-8")
    monkeypatch.setenv("INTENTLOCK_TEST_VALUE", "process")
    monkeypatch.delenv("INTENTLOCK_FILE_ONLY", raising=False)
    monkeypatch.setattr(settings, "ENV_FILE", env_file)
    settings.load_settings()
    import os
    assert os.environ["INTENTLOCK_TEST_VALUE"] == "process"
    assert os.environ["INTENTLOCK_FILE_ONLY"] == "loaded"
