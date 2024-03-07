"""Fire-and-forget SAP Unified Metering (BTP datastream) sender.

The sender reads the metering-service binding from ``VCAP_SERVICES`` at call
time. The binding supplies the PEM certificate and key under ``credentials``
and the ingestion endpoint under ``endpoints.usageIngestion``. mTLS is
configured on the HTTP client via the ``requests`` library.

Missing bindings, missing production gate, non-2xx responses or any exception
are logged and swallowed; the business request is never delayed or failed.
The payload holds only the measure id, value, timestamp, non-personal
consumer/product identifiers from configuration, and an idempotent UUIDv5 id
derived from (measure_key, year_month, dedup_key). The salted identity hash
is used only locally to seed the uuid5 and is NOT included in the payload.
"""

import json
import logging
import os
import tempfile
import threading
import uuid
from datetime import datetime, timezone as _dt_timezone

from django.conf import settings

from .config import is_production

logger = logging.getLogger(__name__)

_BATCH_PATH = '/namespaces/metering/datastreams/eventBatch'


def _find_metering_binding():
    """Locate the metering-service binding inside ``VCAP_SERVICES``.

    Returns the credentials ``dict`` on success, or ``None`` when the binding
    is absent or malformed (a legitimate non-production situation).
    """
    raw = os.environ.get('VCAP_SERVICES')
    if not raw:
        return None
    try:
        vcap = json.loads(raw)
    except (ValueError, TypeError):
        logger.warning('metering: VCAP_SERVICES is not valid JSON; skipping submission')
        return None
    if not isinstance(vcap, dict):
        return None
    for service_name, instances in vcap.items():
        label = (service_name or '').lower()
        if 'metering' not in label:
            continue
        if not isinstance(instances, list):
            continue
        for instance in instances:
            if not isinstance(instance, dict):
                continue
            creds = instance.get('credentials')
            if isinstance(creds, dict):
                return creds
    return None


def _consumer_block():
    consumer = {}
    region = getattr(settings, 'METERING_CONSUMER_REGION', '') or ''
    if region:
        consumer['region'] = region
    btp = {}
    env = getattr(settings, 'METERING_CONSUMER_BTP_ENVIRONMENT', '') or ''
    if env:
        btp['environment'] = env
    sub = getattr(settings, 'METERING_CONSUMER_BTP_SUBACCOUNT', '') or ''
    if sub:
        btp['subAccount'] = sub
    else:
        glob = getattr(settings, 'METERING_CONSUMER_BTP_GLOBALACCOUNT', '') or ''
        if glob:
            btp['globalAccount'] = glob
    if btp:
        consumer['btp'] = btp
    return consumer


def _build_event(measure_key, value, year_month, dedup_key, when):
    stable_name = '{}:{}:{}'.format(measure_key, year_month, dedup_key or 'agg')
    event_id = str(uuid.uuid5(uuid.NAMESPACE_URL, stable_name))
    ts = when if when is not None else datetime.now(_dt_timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=_dt_timezone.utc)
    else:
        ts = ts.astimezone(_dt_timezone.utc)
    timestamp = ts.strftime('%Y-%m-%dT%H:%M:%S.') + '{:03d}Z'.format(int(ts.microsecond / 1000))
    product_service_id = getattr(settings, 'METERING_PRODUCT_SERVICE_ID', '') or ''
    event = {
        'id': event_id,
        'timestamp': timestamp,
        'consumer': _consumer_block(),
        'measure': {
            'id': measure_key,
            'value': int(value),
        },
    }
    if product_service_id:
        event['product'] = {'service': {'id': product_service_id}}
    return event


def submit_event_batch(measure_key, value, year_month, dedup_key=None, when=None):
    """POST a single-event batch to SAP Unified Metering over mutual TLS.

    Fire-and-forget: every failure mode is logged and swallowed. Missing
    credentials or a disabled production gate cause a silent skip (expected
    in the checkout and non-production deployments).
    """
    try:
        if not is_production():
            logger.debug('metering: production gate disabled, skipping submission')
            return
        creds = _find_metering_binding()
        if not creds:
            logger.info('metering: no metering-service binding available, skipping submission')
            return
        cert_pem = creds.get('certificate') or creds.get('cert')
        key_pem = creds.get('key')
        endpoints = creds.get('endpoints') or {}
        usage_ingestion = endpoints.get('usageIngestion') if isinstance(endpoints, dict) else None
        if not (cert_pem and key_pem and usage_ingestion):
            logger.info('metering: metering-service binding incomplete, skipping submission')
            return
        try:
            import requests  # local import keeps module importable without the dep
        except Exception:
            logger.exception('metering: "requests" library unavailable, skipping submission')
            return
        event = _build_event(measure_key, value, year_month, dedup_key, when)
        url = usage_ingestion.rstrip('/') + _BATCH_PATH
        cert_file = tempfile.NamedTemporaryFile(mode='w', suffix='.pem', delete=False)
        key_file = tempfile.NamedTemporaryFile(mode='w', suffix='.pem', delete=False)
        try:
            cert_file.write(cert_pem)
            cert_file.flush()
            cert_file.close()
            key_file.write(key_pem)
            key_file.flush()
            key_file.close()
            try:
                resp = requests.post(
                    url,
                    json=[event],
                    cert=(cert_file.name, key_file.name),
                    timeout=10,
                    headers={'Content-Type': 'application/json'},
                )
            except Exception:
                logger.exception('metering: POST to %s failed', url)
                return
            status = getattr(resp, 'status_code', 0)
            if 200 <= status < 300:
                logger.debug('metering: submitted %s value=%s ym=%s status=%s',
                             measure_key, value, year_month, status)
            else:
                body = ''
                try:
                    body = (resp.text or '')[:500]
                except Exception:
                    body = ''
                logger.warning('metering: non-2xx response status=%s body=%s', status, body)
        finally:
            for path in (cert_file.name, key_file.name):
                try:
                    os.unlink(path)
                except OSError:
                    pass
    except Exception:
        logger.exception('metering: unexpected error while submitting event batch')


def submit_event_async(measure_key, value, year_month, dedup_key=None, when=None):
    """Schedule :func:`submit_event_batch` on a daemon thread; never raises."""
    try:
        thread = threading.Thread(
            target=submit_event_batch,
            args=(measure_key, value, year_month, dedup_key, when),
            daemon=True,
            name='metering-submit',
        )
        thread.start()
    except Exception:
        logger.exception('metering: failed to schedule async submission')
