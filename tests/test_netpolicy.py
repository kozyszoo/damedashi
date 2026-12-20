import unittest

from damedashi.netpolicy import Policy

DNS = {"example.com": {"93.184.216.34"}, "intra.corp": {"10.0.0.5"}, "mapped.test": {"::ffff:127.0.0.1"}}


def policy():
    return Policy(resolver=lambda host, port: DNS.get(host, {"127.0.0.1"}))


class NetPolicy(unittest.TestCase):
    def test_public_allowed(self):
        self.assertTrue(policy().check("https://example.com/x")[0])

    def test_refused(self):
        p = policy()
        for url in ("http://intra.corp/", "http://127.0.0.1:8080/", "http://[::1]/", "http://169.254.169.254/latest",
                    "http://localhost:3000/", "file:///etc/hosts", "ftp://example.com/", "http://mapped.test/", "http://0.0.0.0/"):
            self.assertFalse(p.check(url)[0], url)

    def test_internal_schemes(self):
        self.assertTrue(policy().check("data:image/png;base64,AA")[0])

    def test_named_local_target_only_that_port(self):
        p = policy()
        p.allow_target("http://localhost:3000/app")
        self.assertTrue(p.check("http://localhost:3000/api")[0])
        self.assertFalse(p.check("http://localhost:3001/")[0])
        self.assertFalse(p.check("http://127.0.0.1:3000/")[0], "allow-listing is by exact host:port")


if __name__ == "__main__":
    unittest.main()
