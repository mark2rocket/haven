"""리서치 URL 관문(부록 K, AC11): 내부 주소, 차단 도메인, 허용 목록, 비밀 값·사용자 정보가 든 주소."""
from __future__ import annotations

import pytest

from haven_marketing.browser import urls
from haven_marketing.connectors import registry

DEFAULT_BLOCK = registry.domains("builtin_chromium")["default_block"]


def reason(url: str, **lists) -> str:
    with pytest.raises(urls.UrlBlocked) as blocked:
        urls.check(url, **lists)
    return blocked.value.reason


@pytest.mark.parametrize("url", [
    "https://example.com/", "http://example.com:8080/a?b=c#d", "https://sub.example.co.kr/경로?q=러닝화",
    "https://한글.kr/", "https://8.8.8.8/", "https://[2606:4700:4700::1111]/", "https://localhost.example.com/",
    "https://EXAMPLE.com./", "https://example.com/?page=2&sort=price",
])
def test_a_public_page_can_be_opened(url):
    assert urls.check(url, block=DEFAULT_BLOCK)


@pytest.mark.parametrize("url", [
    "http://localhost/", "http://localhost:8000/", "http://LOCALHOST./", "http://app.localhost/", "http://printer.local/",
    "http://wiki.internal/", "http://intranet/", "http://db.corp/", "http://router.lan/", "http://nas.home.arpa/",
    "http://127.0.0.1/", "http://127.1/", "http://2130706433/", "http://0x7f000001/", "http://0x7f.0.0.1/", "http://017700000001/",
    "http://0177.0.0.1/", "http://0/", "http://0.0.0.0/", "http://10.0.0.5/", "http://172.16.3.4/", "http://192.168.0.1/",
    "http://169.254.169.254/latest/meta-data/", "http://100.64.0.1/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
    "http://[::ffff:7f00:1]/", "http://[fe80::1]/", "http://[fd00::1]/", "http://[::]/", "http://999.999.999.999/",
    "http://4294967296/", "http://224.0.0.1/",
])
def test_an_internal_address_is_blocked_in_every_spelling_a_browser_accepts(url):
    assert reason(url) == "internal"


@pytest.mark.parametrize(("url", "expected"), [
    ("file:///etc/passwd", "scheme"), ("javascript:alert(1)", "scheme"), ("data:text/html,x", "scheme"), ("ftp://example.com/", "scheme"),
    ("chrome://settings", "scheme"), ("about:blank", "scheme"), ("example.com", "scheme"), ("", "scheme"),
    ("https://user@example.com/", "userinfo"), ("https://user:pw@example.com/", "userinfo"),
    ("https://example.com@evil.example/", "userinfo"),
    ("https://example.com/?access_token=abc123", "secret"), ("https://example.com/cb?code=abc", "secret"),
    ("https://example.com/?api_key=abc", "secret"),
    ("https://exa mple.com/", "malformed"), ("https://example.com\\@evil.example/", "malformed"), ("https://example.com/\n", "malformed"),
    ("https://example.com:0/", "malformed"), ("https://example.com:99999/", "malformed"), ("https:///path", "malformed"),
    ("https://exa%6dple.com/", "malformed"), (None, "malformed"),
])
def test_a_url_that_is_not_a_plain_public_address_is_blocked(url, expected):
    assert reason(url) == expected


@pytest.mark.parametrize("url", [
    "https://mail.google.com/mail/u/0/", "https://MAIL.GOOGLE.COM/", "https://mail.google.com./", "https://accounts.google.com/",
    "https://www.paypal.com/kr", "https://ads.google.com/aw/overview", "https://business.facebook.com/adsmanager",
    "https://deep.sub.kakaobank.com/", "https://searchad.naver.com/",
])
def test_default_blocked_domains_cover_mail_accounts_payment_and_ad_managers(url):
    assert reason(url, block=DEFAULT_BLOCK) == "blocked_domain"
    # 연동의 허용 목록에 올려도 풀리지 않는다.
    assert reason(url, block=DEFAULT_BLOCK, allow=["google.com", "paypal.com", "facebook.com", "kakaobank.com", "naver.com"]) == "blocked_domain"


def test_a_blocked_domain_matches_whole_labels_only():
    block = ["example.com", "xn--bj0bj06e.kr"]
    for url in ("https://example.com/", "https://a.b.example.com/", "https://한글.kr/", "https://www.한글.kr/"):
        assert reason(url, block=block) == "blocked_domain"
    for url in ("https://notexample.com/", "https://example.com.evil.example/", "https://example.co/", "https://myexample.com/"):
        assert urls.check(url, block=block)


def test_a_connector_with_an_allow_list_opens_nothing_else():
    allow = ["example.com"]
    assert urls.check("https://example.com/a", allow=allow) == "example.com"
    assert urls.check("https://docs.example.com/a", allow=allow) == "docs.example.com"
    assert reason("https://example.org/", allow=allow) == "not_allowed"
    assert reason("https://notexample.com/", allow=allow) == "not_allowed"
    assert reason("https://docs.example.com/", allow=allow, block=["docs.example.com"]) == "blocked_domain"


def test_the_host_check_of_hermes_is_added_not_replaced():
    assert reason("https://example.com/x", carries_secret=lambda url: True) == "secret"
    assert urls.check("https://example.com/x", carries_secret=lambda url: False)
