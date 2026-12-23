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


def zip_result(lat=40.75, lng=-73.99, address="New York, NY 10001, USA", types=("postal_code",)):
    return {"location": {"latitude": lat, "longitude": lng}, "formattedAddress": address, "types": list(types)}


STATION = {"id": "a", "displayName": {"text": "Shell"}, "location": {"latitude": 40.75, "longitude": -73.99}}


class ZipSearch(ApiCase):
    def answers(self, *replies):
        self.post.side_effect = [google(r) for r in replies]

    def test_searches_around_the_zip_like_near_me(self):
        self.answers({"places": [zip_result()]}, {"places": [STATION]})
        rsp = self.client.get("/api/search?q=10001")
        self.assertEqual(rsp.json["origin"], {"lat": 40.75, "lng": -73.99})
        where, stations = self.post.call_args_list
        self.assertNotIn("fuelOptions", where.kwargs["headers"]["X-Goog-FieldMask"])
        self.assertEqual(stations.args[0], places.NEARBY_URL)
        circle = stations.kwargs["json"]["locationRestriction"]["circle"]
        self.assertEqual((circle["center"]["latitude"], circle["radius"]), (40.75, 5000.0))

    def test_a_house_number_is_not_mistaken_for_the_zip(self):
        street = zip_result(31, -97, "10001 Main St, Austin, TX 78701, USA", ("street_address",))
        right = zip_result(40.75, -73.99, "Some Place, New York, NY 10001, USA", ("premise",))
        self.assertIs(places._pick_place([street, right], "10001"), right)
        self.assertIsNone(places._pick_place([street], "10001"))

    def test_unknown_zip(self):
        self.answers({})
        rsp = self.client.get("/api/search?q=99999")
        self.assertEqual((rsp.status_code, rsp.json["code"]), (404, "not_found"))
        self.assertEqual(self.post.call_count, 1)

    def test_widens_once_when_nothing_is_close(self):
        self.answers({"places": [zip_result()]}, {}, {"places": [STATION]})
        self.assertEqual(len(self.client.get("/api/search?q=10001").json["stations"]), 1)
        self.assertEqual(self.post.call_args.kwargs["json"]["locationRestriction"]["circle"]["radius"], 16000.0)

    def test_repeat_search_is_free(self):
        self.answers({"places": [zip_result()]}, {"places": [STATION]})
        self.client.get("/api/search?q=10001")
        self.client.get("/api/search?q=10001")
        self.assertEqual(self.post.call_count, 2)


if __name__ == "__main__":
    unittest.main()
