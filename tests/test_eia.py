import contextlib
import io
import os
import unittest
from unittest import mock

import requests

import get_gas_prices


class EiaKeyStaysPrivate(unittest.TestCase):
    def run_lookup(self, **get):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"EIA_API_KEY": "SECRET123"}), \
                mock.patch.object(get_gas_prices.requests, "get", **get), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            result = get_gas_prices.get_eia_ny_weekly()
        self.assertNotIn("SECRET123", out.getvalue() + result)
        return result

    def test_success_prints_nothing_secret(self):
        rsp = mock.Mock(status_code=200)
        rsp.json.return_value = {"response": {"data": [{"period": "2026-12-14", "value": "3.1"}]}}
        self.assertIn("$3.100", self.run_lookup(return_value=rsp))

    def test_network_error_does_not_leak_the_url(self):
        error = requests.ConnectionError("https://api.eia.gov/?api_key=SECRET123")
        self.assertEqual(self.run_lookup(side_effect=error), "EIA error: request failed")


if __name__ == "__main__":
    unittest.main()
