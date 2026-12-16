"""Old stream clients get a terminal authenticated retirement response without any job read."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.main import app


class RetiredStreamTests(unittest.TestCase):
    def test_jobs_never_stream_or_restore(self):
        client = TestClient(app)
        self.addCleanup(client.close)
        with patch.dict(os.environ, {"FAB_PERSONAL_KNOWLEDGE_API_TOKEN":"synthetic-test",
                                     "FAB_EMPLOYEE_LOGIN_MODE":"off"}):
            for path in ("/api/knowledge/personal/jobs/events", "/api/knowledge/jobs/expired"):
                self.assertEqual(client.get(path, headers={"Authorization":"Bearer wrong"}).status_code,401)
                response = client.get(path, headers={"Authorization":"Bearer synthetic-test"})
                self.assertEqual(response.status_code,410,response.text)
                self.assertEqual(response.json()["error_code"],"PERSONAL_KNOWLEDGE_RETIRED")
                self.assertNotIn("event-stream",response.headers["content-type"])
