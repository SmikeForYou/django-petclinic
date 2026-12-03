"""Stable per-user identity resolution for the HS_MCP_MONTLY_USER_COUNT measure.

Authenticated users are identified by their stable primary key. Anonymous
visitors receive a server-issued, persistent pseudonymous identifier stored in
a signed cookie; distinct anonymous visitors therefore remain distinct and are
never collapsed into a single identity. The returned value is a salted SHA-256
hash so that neither the database nor the submitted SAP Unified Metering
payload contains a reversible user identifier.
"""

import hashlib
import logging
import uuid

from django.conf import settings

logger = logging.getLogger(__name__)


def _hash_identity(principal):
    salt = getattr(settings, 'METERING_IDENTITY_SALT', '') or ''
    return hashlib.sha256((salt + principal).encode('utf-8')).hexdigest()


def resolve_identity(request, response):
    """Return ``(identity_hash, response)`` for the given request/response pair.

    If an authenticated principal is available on ``request.user`` it is used
    (prefix ``u:``). Otherwise a signed cookie carrying a server-issued UUID is
    read; a new UUID is minted and the cookie is (re)set on the response when
    absent or tampered with. The returned hash is salted with
    ``settings.METERING_IDENTITY_SALT``.
    """
    user = getattr(request, 'user', None)
    try:
        is_auth = bool(user is not None and getattr(user, 'is_authenticated', False))
    except Exception:  # pragma: no cover - defensive
        is_auth = False
    if is_auth:
        pk = getattr(user, 'pk', None)
        if pk is not None:
            return _hash_identity('u:{}'.format(pk)), response

    cookie_name = getattr(settings, 'METERING_COOKIE_NAME', 'pc_visitor')
    max_age = getattr(settings, 'METERING_COOKIE_MAX_AGE', 60 * 60 * 24 * 400)
    visitor = None
    try:
        visitor = request.get_signed_cookie(cookie_name, default=None)
    except Exception:
        # Tampered or otherwise unreadable cookie: treat as new visitor.
        visitor = None
    if not visitor:
        visitor = uuid.uuid4().hex
        try:
            response.set_signed_cookie(
                cookie_name,
                visitor,
                max_age=max_age,
                httponly=True,
                samesite='Lax',
                secure=not getattr(settings, 'DEBUG', False),
            )
        except Exception:
            logger.exception('metering: failed to set visitor cookie')
    return _hash_identity('v:{}'.format(visitor)), response
