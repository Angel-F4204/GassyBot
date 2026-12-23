import os
import unittest
from unittest import mock

import requests

import places
import web_server


def google(data):
    return mock.Mock(status_code=200, **{"json.return_value": data})


class ApiCase(unittest.TestCase):
    """Fake Google, fake key, empty cache and counters for every test."""

    def setUp(self):
        env = mock.patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "test-key", "PLACES_DAILY_LIMIT": "30"})
        env.start()
        self.addCleanup(env.stop)
        post = mock.patch.object(places.requests, "post", return_value=google({}))
        self.post = post.start()
        self.addCleanup(post.stop)
        quiet = mock.patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)
        places.reset()
        self.client = web_server.app.test_client()


class ClearErrors(ApiCase):
    def test_google_error_is_friendly_and_retryable(self):
        self.post.return_value = google({"error": {"message": "API key not valid for project 123"}})
        rsp = self.client.get("/api/nearby?lat=40&lng=-74")
        self.assertEqual(rsp.status_code, 502)
        self.assertTrue(rsp.json["retry"])
        self.assertNotIn("project", rsp.json["error"])

    def test_network_failure_is_json_not_a_crash(self):
        self.post.side_effect = requests.ConnectionError()
        rsp = self.client.get("/api/nearby?lat=40&lng=-74")
        self.assertEqual((rsp.status_code, rsp.json["code"]), (502, "network"))

    def test_daily_limit(self):
        os.environ["PLACES_DAILY_LIMIT"] = "0"
        rsp = self.client.get("/api/nearby?lat=40&lng=-74")
        self.assertEqual((rsp.status_code, rsp.json["code"], rsp.json["retry"]), (429, "daily_limit", False))
        self.post.assert_not_called()

    def test_bad_coordinates(self):
        for query in ("", "lat=x&lng=1", "lat=nan&lng=1", "lat=200&lng=1"):
            self.assertEqual(self.client.get(f"/api/nearby?{query}").status_code, 400, query)


if __name__ == "__main__":
    unittest.main()
