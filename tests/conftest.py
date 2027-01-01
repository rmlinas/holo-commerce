from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import Config
from app.main import create_app


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        env="test",
        data_dir=tmp_path,
        demo_mode=True,
        secret_key="test-secret-key-with-at-least-32-characters",
        telegram_bot_token="123456:synthetic-telegram-token",
        telegram_webhook_secret="synthetic-webhook-secret-with-32-characters",
        payment_test_secret="synthetic-payment-secret-with-32-characters",
        reservation_minutes=7,
    )


@pytest.fixture
def app(config: Config):
    return create_app(config)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
