"""Django middleware implementing HS_MCP_MONTLY_USER_COUNT collection.

Every inbound HTTP request flows through Django middleware exactly once, which
makes this the natural counting point for every user-driven access to the
exposed service surface (DRF APIViews UserList/OwnerList/VetList and any
other handler). The middleware:

* resolves a stable per-user identity (authenticated principal or server-issued
  signed pseudonymous visitor cookie) via :mod:`petclinic.metering.identity`;
* records the (year_month, identity_hash) pair in the durable
  :class:`MonthlyActiveUser` table via ``bulk_create(..., ignore_conflicts=True)``
  so concurrent duplicate accesses collapse atomically without failing the
  business request;
* fires an idempotent SAP Unified Metering event on a background daemon thread
  so the sink is reachable from every business root without affecting request
  latency.

The middleware is gated by :func:`petclinic.metering.config.is_production` so
non-production deployments neither count nor submit. All metering errors are
logged and swallowed.
"""

import logging

from django.utils import timezone

logger = logging.getLogger(__name__)


class MeteringMiddleware(object):
    """Observe every user access exactly once and record it for metering."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        try:
            self._record(request, response)
        except Exception:
            # Metering MUST NOT affect the business response.
            logger.exception('metering: unexpected error while recording access')
        return response

    def _record(self, request, response):
        # Imports are local so that import-time failures in the metering
        # subsystem can never prevent the application from serving requests.
        from django.conf import settings

        from .config import is_production
        from .identity import resolve_identity
        from .models import MonthlyActiveUser
        from .sender import submit_event_async

        if not is_production():
            return

        identity_hash, response = resolve_identity(request, response)
        now = timezone.now()
        year_month = now.strftime('%Y-%m')

        try:
            MonthlyActiveUser.objects.bulk_create(
                [MonthlyActiveUser(
                    year_month=year_month,
                    identity_hash=identity_hash,
                    first_seen=now,
                )],
                ignore_conflicts=True,
            )
        except Exception:
            logger.exception('metering: failed to record MonthlyActiveUser row')

        measure_key = getattr(settings, 'METERING_MEASURE_KEY', 'HS_MCP_MONTLY_USER_COUNT')
        submit_event_async(measure_key, 1, year_month, dedup_key=identity_hash, when=now)
