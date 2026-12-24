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
        self.assertEqual((circle["center"]["latitude"], circle["radius"]), (40.75, 16000.0))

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

    def test_no_stations_means_no_second_price_lookup(self):
        self.answers({"places": [zip_result()]}, {})
        self.assertEqual(self.client.get("/api/search?q=10001").json["stations"], [])
        self.assertEqual(self.post.call_count, 2)

    def test_near_me_looks_10_miles_out_in_one_call_nearest_first(self):
        self.answers({"places": [STATION]})
        self.client.get("/api/nearby?lat=40.75&lng=-73.99")
        body = self.post.call_args.kwargs["json"]
        self.assertEqual(self.post.call_count, 1)
        self.assertEqual((body["locationRestriction"]["circle"]["radius"], body["rankPreference"], body["maxResultCount"]),
                         (16000.0, "DISTANCE", 20))

    def test_stations_without_prices_or_location_are_kept(self):
        self.answers({"places": [STATION, {"id": "b"}]})
        stations = self.client.get("/api/nearby?lat=40.75&lng=-73.99").json["stations"]
        self.assertEqual([s["id"] for s in stations], ["a", "b"])

    def test_repeat_search_is_free(self):
        self.answers({"places": [zip_result()]}, {"places": [STATION]})
        self.client.get("/api/search?q=10001")
        self.client.get("/api/search?q=10001")
        self.assertEqual(self.post.call_count, 2)


class PerPersonLimit(ApiCase):
    def setUp(self):
        super().setUp()
        self.post.return_value = google({"places": [STATION]})

    def near(self, n, ip="203.0.113.1", **headers):
        #every lat is a new spot, so it can't come from the cache
        return self.client.get(f"/api/nearby?lat={40 + n / 10}&lng=-74",
                               environ_base={"REMOTE_ADDR": ip}, headers=headers)

    def test_ten_a_day_then_stop(self):
        self.assertEqual({self.near(n).status_code for n in range(10)}, {200})
        rsp = self.near(10)
        self.assertEqual((rsp.status_code, rsp.json["code"], rsp.json["retry"]), (429, "person_limit", False))
        self.assertEqual(self.post.call_count, 10)
        #someone else still can, and so can saved results
        self.assertEqual(self.near(10, ip="203.0.113.2").status_code, 200)
        self.assertEqual(self.near(0).status_code, 200)

    def test_setting(self):
        with mock.patch.dict(os.environ, {"PLACES_PER_PERSON_LIMIT": "1"}):
            self.assertEqual(self.near(0).status_code, 200)
            self.assertEqual(self.near(1).status_code, 429)

    def test_new_day_resets(self):
        with mock.patch.dict(os.environ, {"PLACES_PER_PERSON_LIMIT": "1"}):
            self.near(0)
            places._usage["day"] = None
            self.assertEqual(self.near(1).status_code, 200)

    def test_zip_search_counts_once(self):
        self.post.side_effect = [google({"places": [zip_result()]}), google({"places": [STATION]})]
        with mock.patch.dict(os.environ, {"PLACES_PER_PERSON_LIMIT": "1"}):
            self.assertEqual(self.client.get("/api/search?q=10001").status_code, 200)
        self.assertEqual(list(places._people.values()), [1])
        self.assertEqual((places._usage["points"], places._usage["prices"]), (1, 1))

    def test_faked_forwarded_header_does_not_reset_the_limit(self):
        with mock.patch.dict(os.environ, {"PLACES_PER_PERSON_LIMIT": "1", "RENDER": "true"}):
            real = {"CF-Connecting-IP": "198.51.100.7"}
            self.near(0, **real, **{"X-Forwarded-For": "1.1.1.1"})
            self.assertEqual(self.near(1, **real, **{"X-Forwarded-For": "2.2.2.2"}).status_code, 429)

    def test_ipv6_addresses_in_one_block_are_one_person(self):
        with mock.patch.dict(os.environ, {"PLACES_PER_PERSON_LIMIT": "1"}):
            self.near(0, ip="2001:db8::1")
            self.assertEqual(self.near(1, ip="2001:db8::2").status_code, 429)


class FailedLookups(ApiCase):
    def near(self, n=0, ip="203.0.113.1"):
        return self.client.get(f"/api/nearby?lat={40 + n / 10}&lng=-74", environ_base={"REMOTE_ADDR": ip})

    def broken(self):
        self.post.side_effect = requests.ConnectionError()

    def working(self):
        self.post.side_effect = None
        self.post.return_value = google({"places": [STATION]})

    def later(self, seconds):
        return mock.patch.object(places.time, "time", return_value=places.time.time() + seconds)

    def test_failures_do_not_use_up_searches(self):
        self.broken()
        self.near()
        self.near()
        self.assertEqual((places._people["203.0.113.1"], places._usage["prices"]), (0, 0))
        self.working()
        with mock.patch.dict(os.environ, {"PLACES_PER_PERSON_LIMIT": "1", "PLACES_DAILY_LIMIT": "3"}):
            self.assertEqual(self.near().status_code, 200)

    def test_hammering_retry_pauses_that_person_for_a_while_only(self):
        self.broken()
        codes = [self.near().json["code"] for _ in range(10)]
        self.assertEqual(self.post.call_count, places.FAILURES_PER_PERSON)
        self.assertEqual(codes[-1], "lookups_paused")
        self.working()
        self.assertEqual(self.near(1, ip="203.0.113.2").status_code, 200)
        with self.later(places.FAILURE_WINDOW_SECONDS + 1):
            self.assertEqual(self.near().status_code, 200)

    def test_an_outage_stops_paid_calls_for_everyone(self):
        self.broken()
        for n in range(50):
            self.near(n, ip=f"198.51.100.{n}")
        self.assertEqual(self.post.call_count, places.FAILURES_FOR_EVERYONE)

    def test_failures_in_a_day_are_capped(self):
        self.broken()
        #the date is pinned, so moving the clock doesn't start a new day
        with mock.patch.dict(os.environ, {"PLACES_DAILY_LIMIT": "5"}), \
                mock.patch.object(places, "date", **{"today.return_value": "today"}):
            for hour in range(20):
                with self.later(hour * 3600):
                    self.near(hour, ip=f"198.51.100.{hour}")
        self.assertEqual(self.post.call_count, 5)

    def test_error_status_without_an_error_body_is_a_failure(self):
        self.post.return_value = mock.Mock(status_code=503, **{"json.return_value": {}})
        self.assertEqual(self.near().status_code, 502)
        self.assertEqual(places._usage["prices"], 0)

    def test_zip_search_that_fails_halfway_is_not_charged(self):
        self.post.side_effect = [google({"places": [zip_result()]}), requests.Timeout()]
        self.client.get("/api/search?q=10001", environ_base={"REMOTE_ADDR": "203.0.113.1"})
        self.assertEqual(places._people["203.0.113.1"], 0)

    def test_unknown_zip_still_counts(self):
        self.client.get("/api/search?q=99999", environ_base={"REMOTE_ADDR": "203.0.113.1"})
        self.assertEqual(places._people["203.0.113.1"], 1)


class ZipAfterPriceLimit(ApiCase):
    def test_no_call_and_no_charge(self):
        self.post.return_value = google({"places": [STATION]})
        with mock.patch.dict(os.environ, {"PLACES_DAILY_LIMIT": "1"}):
            self.client.get("/api/nearby?lat=40&lng=-74", environ_base={"REMOTE_ADDR": "203.0.113.1"})
            rsp = self.client.get("/api/search?q=10001", environ_base={"REMOTE_ADDR": "203.0.113.2"})
        self.assertEqual(rsp.json["code"], "daily_limit")
        self.assertEqual(self.post.call_count, 1)
        self.assertEqual(places._people.get("203.0.113.2", 0), 0)


class NothingNearby(ApiCase):
    def test_a_rural_zip_is_only_paid_for_once(self):
        self.post.side_effect = [google({"places": [zip_result()]}), google({})]
        for _ in range(3):
            rsp = self.client.get("/api/search?q=10001", environ_base={"REMOTE_ADDR": "203.0.113.1"})
            self.assertEqual((rsp.status_code, rsp.json["stations"]), (200, []))
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(places._people["203.0.113.1"], 1)


class WrongPostalCode(ApiCase):
    def test_another_zip_is_not_accepted(self):
        other = zip_result(34, -118, "Beverly Hills, CA 90210, USA")
        self.assertIsNone(places._pick_place([other], "10001"))
        self.assertIs(places._pick_place([other, right := zip_result()], "10001"), right)

    def test_search_says_not_found(self):
        self.post.return_value = google({"places": [zip_result(address="Beverly Hills, CA 90210, USA")]})
        self.assertEqual(self.client.get("/api/search?q=10001").json["code"], "not_found")


if __name__ == "__main__":
    unittest.main()
