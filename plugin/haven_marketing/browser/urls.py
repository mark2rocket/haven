"""리서치 URL 관문(부록 K). 페이지를 열기 전과 캡처한 뒤에 같은 검사를 한다.

막는 것: http(s) 가 아닌 주소, 사용자 정보가 든 주소, 비밀 값이 실린 주소, 내부 주소, 차단 도메인, 허용 목록 밖의 도메인.
내부 주소는 글자(주소 표기, 내부용 이름)와 이름 풀이 두 가지로 본다: 공개 이름이어도 지금 내부 주소로 풀리면 막는다.
풀이와 브라우저의 연결 사이에 답이 바뀌는 경우(DNS 재바인딩)는 CDP 어댑터가 막는다(cdp.py): 내장 브라우저는 확인한
주소에만 붙게 띄우고, 응답마다 실제로 붙은 주소를 본다. 그 검사가 없는 경로(Aside·ego 의 CLI)는 풀리지 않는 이름도 막는다.
우회하는 설정은 없다.
"""
from __future__ import annotations

import ipaddress
import socket
import threading
from urllib.parse import parse_qsl, urlsplit

from ..state import log

# 내부에서만 쓰는 이름의 끝(RFC 2606·6761·6762·8375 와 흔한 사내 접미사)
_INTERNAL_SUFFIXES = ("localhost", "local", "internal", "intranet", "lan", "home", "corp", "home.arpa", "localdomain")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
RESOLVE_SECONDS = 3.0


class UrlBlocked(ValueError):
    """관문이 그 URL 을 막았다.
    reason: scheme | malformed | userinfo | secret | internal | blocked_domain | not_allowed | unresolved."""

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
    """공개 인터넷의 주소가 아닌가. IPv6 는 안에 든 IPv4(IPv4 대응·호환, NAT64, 6to4, Teredo)도 본다."""
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return _internal_address(address.ipv4_mapped)
        inside = [address.sixtofour, *(address.teredo or ())]
        if int(address) >> 32 == 0 or address in _NAT64:
            inside.append(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF))
        if any(_internal_address(found) for found in inside if found is not None):
            return True
    return not address.is_global or address.is_multicast


def internal_ip(text: str) -> bool:
    """글로 받은 IP 주소(이름 풀이의 답, 브라우저가 붙은 주소)가 내부 주소인가. 주소로 읽을 수 없으면 내부로 본다."""
    try:
        return _internal_address(ipaddress.ip_address(text.strip("[]").split("%")[0]))
    except ValueError:
        return True


def resolve(host: str) -> list[str]:
    """그 이름이 지금 풀리는 주소들. 풀리지 않거나 제때 답이 없으면 빈 목록이다(그러면 브라우저도 열지 못한다)."""
    found: list[str] = []

    def ask() -> None:
        try:
            found.extend(sorted({item[4][0] for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}))
        except (OSError, UnicodeError):
            pass

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    worker.join(RESOLVE_SECONDS)
    return list(found)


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


def literal_address(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """호스트가 이름이 아니라 주소면 그 주소(브라우저가 주소로 읽는 표기 포함)."""
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return _ipv4(host)


def public_addresses(host: str, lookup=None) -> list[str]:
    """그 이름이 풀리는 주소들. 하나라도 내부 주소면 UrlBlocked. 풀리지 않으면 빈 목록."""
    addresses = (lookup or resolve)(host)
    if any(internal_ip(address) for address in addresses):
        raise UrlBlocked("internal", "이 이름은 내부 주소로 풀린다")
    return addresses


def has_secret(url: str, carries_secret=None) -> bool:
    """그 주소에 비밀 값이 실렸는가: 로그가 가리는 쿼리 키, 또는 Hermes 의 판정. 읽을 수 없는 주소는 실린 것으로 본다."""
    try:
        if any(value and log.secret_param(key) for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True)):
            return True
        return bool(carries_secret is not None and carries_secret(url))
    except Exception:
        return True


def check(url: str, *, allow: list[str] | tuple[str, ...] = (), block: list[str] | tuple[str, ...] = (),
          carries_secret=None, lookup=None, must_resolve: bool = False) -> str:
    """그 URL 을 열어도 되는지 본다. 되면 호스트를 돌려주고 아니면 UrlBlocked.
    allow 가 비어 있지 않으면 거기 있는 도메인만 된다. block 은 언제나 이긴다. carries_secret 은 Hermes 의 비밀 값 URL 판정.
    lookup 은 이름 풀이 함수(기본은 `resolve`. 한 번의 읽기 안에서 답을 다시 쓰려는 쪽이 준다).
    must_resolve 면 풀리지 않는 이름도 막는다: 브라우저가 실제로 붙은 주소를 볼 수 없는 경로에서 쓴다."""
    host = host_of(url)
    if has_secret(url, carries_secret):  # 로그가 가리는 쿼리 키면 비밀 값이다
        raise UrlBlocked("secret", "비밀 값이 실린 URL 은 열지 않는다")
    literal = literal_address(host)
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
    if literal is None and not public_addresses(host, lookup) and must_resolve:
        raise UrlBlocked("unresolved", "이 이름을 풀 수 없어 내부 주소가 아닌지 확인할 수 없다")
    return host
