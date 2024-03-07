"""Authoritative monthly aggregated submission for HS_MCP_MONTLY_USER_COUNT.

This management command is intended to run on a monthly cron (e.g. 1st of
each month, deployment configuration). It computes the distinct-user count
for the requested (or previous) calendar month from the durable
:class:`MonthlyActiveUser` table and submits a single idempotent SAP Unified
Metering event. The command is gated by the same explicit production flag
as the middleware so non-production runs cannot submit usage.
"""

import logging
from datetime import datetime, timezone as _dt_timezone

from django.conf import settings
from django.core.management.base import BaseCommand

from petclinic.metering.config import is_production
from petclinic.metering.models import MonthlyActiveUser
from petclinic.metering.sender import submit_event_batch

logger = logging.getLogger(__name__)


def _previous_calendar_month_utc():
    now = datetime.now(_dt_timezone.utc)
    year = now.year
    month = now.month - 1
    if month == 0:
        month = 12
        year -= 1
    return '{:04d}-{:02d}'.format(year, month)


class Command(BaseCommand):
    help = 'Submit the monthly distinct-user count to SAP Unified Metering.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--year-month',
            dest='year_month',
            default=None,
            help='Calendar month to submit in YYYY-MM form; defaults to the previous UTC month.',
        )

    def handle(self, *args, **options):
        year_month = options.get('year_month') or _previous_calendar_month_utc()
        if not is_production():
            self.stdout.write('metering disabled (METERING_PRODUCTION is not true); skipping submission')
            return
        try:
            value = MonthlyActiveUser.objects.filter(year_month=year_month).count()
        except Exception:
            logger.exception('metering: failed to read MonthlyActiveUser for %s', year_month)
            return
        measure_key = getattr(settings, 'METERING_MEASURE_KEY', 'HS_MCP_MONTLY_USER_COUNT')
        self.stdout.write('submitting {} value={} for {}'.format(measure_key, value, year_month))
        # dedup_key=None yields an idempotent uuid5 for the monthly aggregate.
        submit_event_batch(measure_key, value, year_month)
