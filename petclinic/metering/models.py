"""Durable per-month distinct-user state for HS_MCP_MONTLY_USER_COUNT.

The ``MonthlyActiveUser`` model stores one row per (calendar month, salted
identity hash). The unique constraint on ``(year_month, identity_hash)``
enables atomic, idempotent recording through
``bulk_create(..., ignore_conflicts=True)``: repeated accesses by the same
user within the same month collapse to a single row without failing the
business request. No personal data is stored.
"""

from django.db import models
from django.utils import timezone


class MonthlyActiveUser(models.Model):
    year_month = models.CharField(max_length=7, db_index=True)
    identity_hash = models.CharField(max_length=64)
    first_seen = models.DateTimeField(default=timezone.now)

    class Meta:
        app_label = 'petclinic'
        unique_together = (('year_month', 'identity_hash'),)

    def __str__(self):
        return '{} / {}'.format(self.year_month, self.identity_hash[:8])
