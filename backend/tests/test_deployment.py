import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.main import app


class DeploymentTest(unittest.TestCase):
    def test_managed_postgres_url_uses_psycopg(self):
        for prefix in ("postgres://", "postgresql://", "postgresql+psycopg://"):
            config = Settings(_env_file=None, database_url=prefix + "localhost/example")
            self.assertEqual(config.database_url, "postgresql+psycopg://localhost/example")

    def test_readiness_reports_database_failure(self):
        client = TestClient(app)
        with patch("app.main.database_ready", return_value=None):
            self.assertEqual(client.get("/ready").json(), {"status": "ready"})
        with patch("app.main.database_ready", side_effect=SQLAlchemyError()):
            self.assertEqual(client.get("/ready").status_code, 503)
