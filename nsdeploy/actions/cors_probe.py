import re
from typing import Any
from typing import Dict
from typing import List
from typing import Set

from nsdeploy.actions.fetcher import Fetcher
from nsdeploy.actions.public_url import PublicUrl


class CorsProbe:
    """
    Checks whether a browser on the publishing site may call an action's URLs.

    A cross-origin call is checked with a CORS preflight (OPTIONS) only. No business operation is
    run, so a permitted preflight is evidence, not proof, that the browser call will work.
    """

    PLACEHOLDER: str = "nsdeploy-probe"
    NOTE: str = ("OPTIONS only; actual browser execution and response CORS remain unverified. "
                 "No business operation was run.")

    @staticmethod
    def probe(action: Dict[str, Any], site_url: str,
              fetcher: Fetcher) -> Dict[str, Any]:
        """
        Probe whether the browser may call an action's URLs from the publishing site via CORS preflight.

        :param action: The action dictionary.
        :param site_url: The publishing site URL, or an empty string when unknown.
        :param fetcher: The fetcher that sends the preflight.
        :return: A dictionary with the per-URL checks and a note.
        :raises ValueError: If the site URL or an action URL is not a public HTTP(S) URL.
        """
        request: Dict[str, Any] = action.get("request")
        # A form action also reads its page at run time, to check the form is unchanged.
        urls: List[str] = [request.get("url")]
        if request.get("kind") == "form":
            urls.append(request.get("page"))
        checks: List[Dict[str, Any]] = []
        index: int
        url: str
        # The first URL is called with the action's method; the page is read with GET.
        for index, url in enumerate(urls):
            if not site_url:
                checks.append({
                    "url": url,
                    "status": "unverified",
                    "reason": "No --site-url provided.",
                })
                continue
            site_origin: str = PublicUrl.origin(site_url)
            if PublicUrl.origin(url) == site_origin:
                checks.append({"url": url, "status": "same-origin"})
                continue
            method: str = request.get("method") if index == 0 else "GET"
            headers: Dict[str, str] = {"Origin": site_origin, "Access-Control-Request-Method": method}
            # Only the action URL sends the JSON body, so only its preflight asks for the content-type header.
            if request.get("body") and index == 0:
                headers["Access-Control-Request-Headers"] = "content-type"
            try:
                checks.append(CorsProbe._preflight(url, method, headers, site_origin, fetcher))
            except (ValueError, OSError) as exc:
                checks.append({
                    "url": url,
                    "status": "unverified",
                    "reason": str(exc),
                })
        return {"checks": checks, "note": CorsProbe.NOTE}

    @staticmethod
    # pylint: disable-next=too-many-arguments,too-many-positional-arguments
    def _preflight(url: str, method: str, headers: Dict[str, str], site_origin: str,
                   fetcher: Fetcher) -> Dict[str, Any]:
        """
        Send one CORS preflight and judge its answer.

        :param url: The URL to check; a path template is filled with a placeholder.
        :param method: The method the browser will use.
        :param headers: The preflight request headers.
        :param site_origin: The origin of the publishing site.
        :param fetcher: The fetcher that sends the preflight.
        :return: The check, with status "preflight-permitted" or "unverified" and the HTTP status.
        :raises ValueError: If the fetch fails.
        :raises OSError: If the connection fails.
        """
        probe_url: str = re.sub(r"\{[^}]+\}", CorsProbe.PLACEHOLDER, url)
        response: Dict[str, Any] = fetcher.fetch(probe_url, "OPTIONS", headers)
        response_headers: Dict[str, str] = response.get("headers")
        status: int = response.get("status")
        answer: Dict[str, str] = {}
        name: str
        value: str
        # Header names are case-insensitive.
        for name, value in response_headers.items():
            answer[name.lower()] = value
        needs_headers: bool = "Access-Control-Request-Headers" in headers
        permitted: bool = 200 <= status < 300 and CorsProbe._permits(answer, site_origin, method, needs_headers)
        result: str = "preflight-permitted" if permitted else "unverified"
        return {
            "url": url,
            "status": result,
            "httpStatus": status,
        }

    @staticmethod
    def _permits(answer: Dict[str, str], site_origin: str, method: str, needs_headers: bool) -> bool:
        """
        Tell whether a preflight answer permits the call.

        :param answer: The preflight response headers, with lowercase names.
        :param site_origin: The origin of the publishing site.
        :param method: The method the browser will use.
        :param needs_headers: Whether the call sends a Content-Type header that needs permission.
        :return: True if the origin, the method and, when needed, the header are all permitted.
        """
        origin_allowed: bool = answer.get("access-control-allow-origin") in ("*", site_origin)
        methods: Set[str] = CorsProbe._tokens(answer.get("access-control-allow-methods", ""))
        method_allowed: bool = method.lower() in methods or "*" in methods
        allowed_headers: Set[str] = CorsProbe._tokens(answer.get("access-control-allow-headers", ""))
        headers_allowed: bool = not needs_headers or bool(allowed_headers & {"*", "content-type"})
        return origin_allowed and method_allowed and headers_allowed

    @staticmethod
    def _tokens(value: str) -> Set[str]:
        """
        Split a comma-separated header value into lowercase tokens.

        :param value: The header value, e.g. "GET, POST".
        :return: The set of tokens, e.g. {"get", "post"}.
        """
        tokens: Set[str] = set()
        token: str
        # Each comma-separated part is one token.
        for token in value.split(","):
            tokens.add(token.strip().lower())
        return tokens
