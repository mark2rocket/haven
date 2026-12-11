"""리서치 URL 관문(부록 K). 페이지를 열기 전과 캡처한 뒤에 같은 검사를 한다.

막는 것: http(s) 가 아닌 주소, 사용자 정보가 든 주소, 비밀 값이 실린 주소, 내부 주소, 차단 도메인, 허용 목록 밖의 도메인.
이름과 글자로만 판정한다. DNS 는 묻지 않는다(공개 이름이 내부 주소로 풀리는 경우는 여기서 걸러내지 못한다).
우회하는 설정은 없다. 시험용 페이지도 공개 이름으로 열어야 한다.
"""
from __future__ import annotations

import ipaddress
from urllib.parse import parse_qsl, urlsplit

from ..state import log

# 내부에서만 쓰는 이름의 끝(RFC 2606·6761·6762·8375 와 흔한 사내 접미사)
_INTERNAL_SUFFIXES = ("localhost", "local", "internal", "intranet", "lan", "home", "corp", "home.arpa", "localdomain")


class UrlBlocked(ValueError):
    """관문이 그 URL 을 막았다. reason: scheme | malformed | userinfo | secret | internal | blocked_domain | not_allowed."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def _number(part: str) -> int | None:
    """브라우저가 주소의 한 마디로 읽는 수: 10진, 0x 16진, 0 으로 시작하는 8진."""
    try:
        if part.lower().startswith("0x"):
            return int(part[2:] or "0", 16)
        if len(part) > 1 and part.startswith("0"):
            return int(part, 8)
        return int(part, 10) if part.isdigit() else None
    except ValueError:
        return None


def _ipv4(host: str) -> ipaddress.IPv4Address | None:
    """브라우저(WHATWG URL)가 IPv4 로 읽는 호스트: `127.1`, `2130706433`, `0x7f.0.0.1`, `017700000001` 도 주소다."""
    parts = host.split(".")
    if not 1 <= len(parts) <= 4:
        return None
    numbers = [_number(part) for part in parts]
    if any(number is None for number in numbers):
        return None
    *head, last = numbers
    if any(number > 255 for number in head) or last >= 256 ** (4 - len(head)):
        return ipaddress.IPv4Address(0)  # 주소 모양인데 범위를 벗어났다: 내부 주소처럼 막는다
    value = last
    for position, number in enumerate(head):
        value += number << (8 * (3 - position))
    return ipaddress.IPv4Address(value)


def _internal_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return not address.is_global or address.is_multicast


def host_of(url: str) -> str:
    """검사한 URL 의 호스트(소문자, IDNA, 끝의 점 없음). URL 모양이 아니면 UrlBlocked."""
    if not isinstance(url, str) or "\\" in url or any(ord(char) <= 32 or ord(char) == 127 for char in url):
        raise UrlBlocked("malformed", "URL 에 공백·제어 문자·역슬래시가 있다")
    try:
        parsed = urlsplit(url)
        port = parsed.port
        host = (parsed.hostname or "").rstrip(".").lower()
        if not host.startswith("[") and ":" not in host:
            host = host.encode("idna").decode("ascii")
    except (ValueError, UnicodeError):
        raise UrlBlocked("malformed", "URL 을 읽을 수 없다") from None
    if parsed.scheme not in ("http", "https"):
        raise UrlBlocked("scheme", "http 또는 https 주소만 열 수 있다")
    if not host or "%" in host or port == 0:
        raise UrlBlocked("malformed", "URL 의 호스트나 포트가 올바르지 않다")
    if parsed.username is not None or parsed.password is not None:
        raise UrlBlocked("userinfo", "사용자 정보가 든 URL 은 열지 않는다")
    return host


def _under(host: str, domain: str) -> bool:
    """host 가 그 도메인이거나 그 하위 도메인인가(마디 단위로 본다: `notexample.com` 은 `example.com` 아래가 아니다)."""
    return host == domain or host.endswith("." + domain)


def check(url: str, *, allow: list[str] | tuple[str, ...] = (), block: list[str] | tuple[str, ...] = (),
          carries_secret=None) -> str:
    """그 URL 을 열어도 되는지 본다. 되면 호스트를 돌려주고 아니면 UrlBlocked.
    allow 가 비어 있지 않으면 거기 있는 도메인만 된다. block 은 언제나 이긴다. carries_secret 은 Hermes 의 비밀 값 URL 판정."""
    host = host_of(url)
    secret = any(value and log.secret_param(key) for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True))
    if secret or (carries_secret is not None and carries_secret(url)):  # 로그가 가리는 쿼리 키면 비밀 값이다
        raise UrlBlocked("secret", "비밀 값이 실린 URL 은 열지 않는다")
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = _ipv4(host)
    if literal is not None:
        if _internal_address(literal):
            raise UrlBlocked("internal", "내부 주소는 열지 않는다")
    elif "." not in host or any(_under(host, suffix) for suffix in _INTERNAL_SUFFIXES):
        raise UrlBlocked("internal", "내부 주소는 열지 않는다")
    blocked = next((domain for domain in block if _under(host, domain)), None)
    if blocked is not None:
        raise UrlBlocked("blocked_domain", f"차단 도메인이다: {blocked}")
    if allow and not any(_under(host, domain) for domain in allow):
        raise UrlBlocked("not_allowed", "이 연동의 허용 도메인 목록에 없다")
    return host
