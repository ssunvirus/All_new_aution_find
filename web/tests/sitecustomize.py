"""HTTP fixtures for local integration tests only (explicit opt-in)."""
import os

if os.environ.get('AUCTION_TEST_HTTP') == '1':
    import requests
    from crawler_regression import get, post
    requests.Session.get = get
    requests.Session.post = post
