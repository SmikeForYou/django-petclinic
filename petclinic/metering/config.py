"""Explicit production gate for SAP Unified Metering collection and submission.

The gate is configured by the ``METERING_PRODUCTION`` Django setting which is
sourced from the environment variable of the same name. It defaults to
``False`` so that non-production deployments never record access events or
submit usage to SAP Unified Metering. Database/backend profile selection does
NOT imply production and is deliberately not consulted here.
"""

from django.conf import settings


def is_production():
    """Return ``True`` iff the service instance is explicitly marked as production.

    Used by both :mod:`petclinic.metering.middleware` (per-request counting)
    and the ``submit_monthly_active_users`` management command.
    """
    return bool(getattr(settings, 'METERING_PRODUCTION', False))
