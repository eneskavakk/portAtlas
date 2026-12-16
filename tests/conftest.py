import pytest
from cryptography.fernet import Fernet


# Testler gerçek zamanlayıcıyı çalıştırmaz ve yerel anahtar dosyasına dokunmaz.
@pytest.fixture(autouse=True)
def isolated_scanner(monkeypatch):
    monkeypatch.setenv("PORTATLAS_SCHEDULER", "false")
    monkeypatch.setenv("PORTATLAS_SECRET_KEY", Fernet.generate_key().decode())
