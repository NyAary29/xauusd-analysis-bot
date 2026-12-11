"""Les tests de risque sont écrits pour un compte de référence de 20 $ :
ils ne dépendent pas du capital réglé dans app/config.py."""
import pytest

from app.config import ACCOUNT


@pytest.fixture(autouse=True)
def account_20_usd(monkeypatch):
    monkeypatch.setitem(ACCOUNT, "capital", 20.0)
