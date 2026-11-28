"""Bounded OpenFootball HTTPS transport candidate. No IO on import.
The transport itself and public callers check KD-258 before GET.
This private transport is exercised with synthetic connection doubles only.
"""
import http.client
import os
import re
import ssl
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

HOSTS = frozenset(('api.github.com', 'raw.githubusercontent.com'))
MEDIA = frozenset(('application/json','text/plain','application/octet-stream'))

class CaptureError(ValueError):
    """Stable code only: never include response contents or credentials."""

@dataclass(frozen=True)
class Response:
    status: int
    url: str
    content_type: str
    content_encoding: str
    raw: bytes

def get(url, limit, timeout=15, *, connection_factory=None, clock=time.monotonic):
    from candidate.transport_plan import require_capture_authorization
    mode = require_capture_authorization()
    p = urlsplit(url)
    if (p.scheme != 'https' or p.netloc not in HOSTS or p.query or p.fragment
            or not p.path.startswith('/') or any(ord(c) < 33 for c in url)):
        raise CaptureError('URL_NOT_ALLOWED')
    if type(limit) is not int or not 0 < limit <= 4*1024*1024:
        raise CaptureError('BYTE_LIMIT')
    # Only fixed routes built by callers; no arbitrary path or redirect/discovery.
    if p.netloc == 'api.github.com':
        allowed = p.path in (
            '/repos/openfootball/football.json/git/ref/heads/master',
            '/repos/oladeeayo/open-matchday/git/ref/heads/master',
        )
    else:
        allowed_openfootball = re.fullmatch(
            r'/openfootball/football\.json/[a-f0-9]{40}/(?:2025-26|2026-27)/(?:en|es|de|it|fr)\.1\.json|'
            r'/openfootball/football\.json/[a-f0-9]{40}/2026-27/en\.2\.json',
            p.path
        )
        from candidate.open_matchday_adapter import OPEN_MATCHDAY_EXTRA_ROUTES, OPEN_MATCHDAY_ROUTES
        folders = '|'.join(re.escape(folder) for folder in OPEN_MATCHDAY_ROUTES.values())
        allowed_open_matchday = re.fullmatch(
            rf'/oladeeayo/open-matchday/[a-f0-9]{{40}}/(?:build_summary\.json|data/(?:{folders})/(?:fixtures|results)_2627\.csv)',
            p.path
        )
        allowed_extra = False
        if mode == 'OWNER_AUTO_VIEW' and not allowed_open_matchday:
            extra = '|'.join(re.escape(folder) for folder in OPEN_MATCHDAY_EXTRA_ROUTES.values())
            allowed_extra = re.fullmatch(
                rf'/oladeeayo/open-matchday/[a-f0-9]{{40}}/data/(?:{extra})/fixtures_2627\.csv', p.path
            )
        allowed = bool(allowed_openfootball or allowed_open_matchday or allowed_extra)
    if not allowed: raise CaptureError('PATH_NOT_ALLOWED')
    deadline = clock()+timeout
    factory = connection_factory or http.client.HTTPSConnection
    conn = None
    response = None
    try:
        conn = factory(p.netloc, timeout=timeout, context=ssl.create_default_context())
        require_capture_authorization()
        headers = {'User-Agent':'BACAZO-V1-capture-candidate','Accept':'application/json, text/plain','Accept-Encoding':'identity','Connection':'close'}
        if p.netloc == 'api.github.com':
            # Explicit opt-in via process environment. Used for two allowlisted
            # read-only GitHub revision endpoints ONLY; never sent to raw host.
            token = os.environ.get('BALL20V2_GITHUB_API_TOKEN', '')
            if token:
                if (not 20 <= len(token) <= 1024
                        or not token.isascii()
                        or any(c.isspace() or ord(c) < 33 or ord(c) > 126 for c in token)):
                    raise CaptureError('GITHUB_AUTH_CONFIG_INVALID')
                headers['Authorization'] = 'Bearer ' + token
        conn.request('GET', p.path, headers=headers)
        sock = conn.sock
        def remaining():
            t=deadline-clock()
            if t<=0: raise CaptureError('DEADLINE')
            if sock is not None: sock.settimeout(t)
        remaining()
        response=conn.getresponse()
        if response.status != 200:
            # Only allowlisted GitHub status and bounded numeric hints. This evidence
            # travels with the FIRST failed capture, saving a second diagnostic GET.
            # No body, request headers, token, arbitrary response headers or URLs.
            diagnostic = None
            if p.netloc == 'api.github.com' and response.status in (403, 429):
                remaining = response.headers.get_all('X-RateLimit-Remaining') or []
                retry = response.headers.get_all('Retry-After') or []
                resets = response.headers.get_all('X-RateLimit-Reset') or []
                remaining_zero = len(remaining) == 1 and remaining[0].strip() == '0'
                reset_epoch = None
                if len(resets) == 1:
                    raw_reset = resets[0].strip()
                    if raw_reset.isascii() and raw_reset.isdigit() and len(raw_reset) <= 11:
                        candidate = int(raw_reset)
                        now_epoch = time.time()
                        if now_epoch - 60 <= candidate <= now_epoch + 7200:
                            reset_epoch = candidate
                retry_seconds = None
                if len(retry) == 1:
                    raw_retry = retry[0].strip()
                    if raw_retry.isascii() and raw_retry.isdigit() and len(raw_retry) <= 5:
                        candidate = int(raw_retry)
                        if 0 < candidate <= 7200:
                            retry_seconds = candidate
                diagnostic = {
                    'http_status': response.status,
                    'rate_limit_remaining_zero': remaining_zero,
                    'rate_limit_reset_epoch_hint': reset_epoch,
                    'retry_after_seconds_hint': retry_seconds,
                }
                if remaining_zero:
                    error = CaptureError('GITHUB_RATE_LIMIT_PRIMARY')
                    if reset_epoch is not None:
                        error.rate_limit_reset_epoch = reset_epoch
                elif retry_seconds is not None:
                    error = CaptureError('GITHUB_RATE_LIMIT_WAIT')
                    error.retry_after_seconds = retry_seconds
                else:
                    error = CaptureError('HTTP_' + str(response.status))
                error.github_http_diagnostic = diagnostic
                raise error
            raise CaptureError('HTTP_' + str(response.status))
        def header(name, default=''):
            vals=response.headers.get_all(name) or []
            if len(vals)>1: raise CaptureError('DUPLICATE_HEADER')
            return vals[0].strip() if vals else default
        ct=header('Content-Type'); enc=header('Content-Encoding','identity')
        if ct.split(';',1)[0].strip().lower() not in MEDIA: raise CaptureError('CONTENT_TYPE')
        if enc.lower() not in ('','identity'): raise CaptureError('CONTENT_ENCODING')
        length=header('Content-Length',None); te=header('Transfer-Encoding').lower()
        if te and (te!='chunked' or length is not None or not response.chunked): raise CaptureError('FRAMING')
        if length is not None:
            if not length.isascii() or not length.isdigit() or len(length)>10: raise CaptureError('CONTENT_LENGTH')
            length=int(length)
            if not 0<length<=limit: raise CaptureError('BYTE_LIMIT')
        elif te!='chunked': raise CaptureError('FRAMING')
        body=bytearray()
        while length is None or len(body)<length:
            require_capture_authorization()
            remaining()
            chunk=response.read1(min(65536,limit+1-len(body)))
            if not chunk: break
            body.extend(chunk)
            if len(body)>limit: raise CaptureError('BYTE_LIMIT')
        if length is not None and len(body)!=length: raise CaptureError('INCOMPLETE_BODY')
        if not body: raise CaptureError('EMPTY_BODY')
        if clock()>deadline: raise CaptureError('DEADLINE')
        require_capture_authorization()
        return Response(200,url,ct,enc,bytes(body))
    except (CaptureError, PermissionError):
        raise
    except (OSError, http.client.HTTPException, TimeoutError) as exc:
        raise CaptureError('TRANSPORT_FAILED') from exc
    finally:
        try:
            if response is not None: response.close()
        finally:
            if conn is not None: conn.close()
