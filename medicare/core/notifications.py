"""Durable notification inbox and bounded, retryable Web Push delivery."""
import json
import logging
from datetime import timedelta
from time import monotonic
from urllib.parse import urlsplit

from django.conf import settings
from django.db.models import F
from django.utils import timezone

from .models import Appointment, CaregiverLink, DoseLog, Notification, PushDelivery, PushSubscription
from . import services

logger = logging.getLogger(__name__)


def safe_endpoint(endpoint):
    # Explicit allowlist; do not permit arbitrary network targets or redirects.
    if not isinstance(endpoint, str) or len(endpoint) > 2048:
        return False
    try:
        u = urlsplit(endpoint)
        host = u.hostname or ''
        return (u.scheme == 'https' and u.port in (None, 443) and not u.username and not u.password
                and not u.fragment and (host in {'fcm.googleapis.com', 'updates.push.services.mozilla.com', 'web.push.apple.com', 'android.googleapis.com'}
                or host.endswith('.push.apple.com') or host.endswith('.notify.windows.com')))
    except ValueError:
        return False


def enqueue(user, key, title, body, path='/notifications/', expires=None, link=None):
    n, _ = Notification.objects.get_or_create(user=user, key=key, defaults={
        'title': title, 'body': body, 'path': path, 'expires_at': expires or timezone.now()+timedelta(days=2),
        'caregiver_link': link})
    if n.expires_at > timezone.now():
        PushDelivery.objects.bulk_create([PushDelivery(notification=n, subscription=s)
            for s in user.push_subs.all()], ignore_conflicts=True)
    return n


def caregiver_alert(patient, key, share, title, expires):
    for link in CaregiverLink.objects.filter(patient=patient, reminder_alerts=True, **{share: True}).select_related('caregiver'):
        enqueue(link.caregiver, f'care:{link.pk}:{key}', title, 'Open MediCare+ to review shared information.',
                '/caregivers/', expires, link)


def collect(now):
    services.sync(now=now)
    for log in DoseLog.objects.filter(due_at__gt=now-timedelta(days=1), due_at__lte=now,
            status__in=['pending','unconfirmed']).select_related('medication__user'):
        user = log.medication.user
        if log.status == 'pending':
            expires = log.due_at + timedelta(minutes=user.grace_minutes)
            if not log.notified or Notification.objects.filter(user=user, key=f"dose:{log.pk}").exists():
                enqueue(user, f'dose:{log.pk}', 'Medication reminder', 'A scheduled dose is due. Open MediCare+ to review.', '/dashboard/', expires)
        else:
            expires = log.due_at + timedelta(days=1)
            enqueue(user, f'missed:{log.pk}', 'Unconfirmed dose', 'No outcome has been recorded. Review your schedule.', '/history/', expires)
            caregiver_alert(user, f'missed:{log.pk}', 'share_meds', 'Shared reminder', expires)
    for m in services.refill_candidates():
        key = f'refill:{m.pk}:{services.local_now(now).date()}'
        enqueue(m.user, key, 'Refill reminder', 'Review your estimated medication supply.', '/refills/', now+timedelta(days=1))
        caregiver_alert(m.user, key, 'share_meds', 'Shared refill reminder', now+timedelta(days=1))
    for visit in Appointment.objects.filter(remind=True, cancelled=False, reminder_sent=False,
            starts_at__gt=now, starts_at__lte=now+timedelta(days=1)).select_related('patient'):
        key = f'visit:{visit.pk}:{visit.starts_at.timestamp()}'
        enqueue(visit.patient, key, 'Appointment reminder', 'You have an upcoming appointment.', f'/appointments/{visit.pk}/', visit.starts_at)
        caregiver_alert(visit.patient, key, 'share_visits', 'Shared appointment reminder', visit.starts_at)


def deliver(sub, title='MediCare+', body='You have a new reminder. Open MediCare+ to review.', path='/notifications/'):
    if not services.push_ready() or not safe_endpoint(sub.endpoint):
        return False
    try:
        from pywebpush import webpush
        import requests
        class NoRedirect(requests.Session):
            def request(self, *args, **kwargs):
                kwargs['allow_redirects'] = False
                return super().request(*args, **kwargs)
        with NoRedirect() as session:
            response = webpush(subscription_info={'endpoint': sub.endpoint, 'keys': {'p256dh':sub.p256dh,'auth':sub.auth}},
                data=json.dumps({'title':title,'body':body,'url':path}), vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={'sub':f'mailto:{settings.VAPID_CLAIM_EMAIL}'}, ttl=300, timeout=4, requests_session=session)
            return 200 <= response.status_code < 300
    except Exception as exc:
        response = getattr(exc, 'response', None)
        if response is not None and response.status_code in (404,410):
            sub.delete()
        # Do not log endpoint, credentials, or payload.
        logger.warning('Push failed (%s, HTTP status: %s)', type(exc).__name__,
                       response.status_code if response is not None else 'unavailable')
        return False


def eligible(n):
    if n.caregiver_link_id:
        link = CaregiverLink.objects.filter(pk=n.caregiver_link_id, caregiver=n.user, reminder_alerts=True).first()
        if not link or not (link.share_visits if ':visit:' in n.key else link.share_meds):
            return False
    key = n.key.split(':')
    if key[0] == 'care':
        key = key[2:]
    if key[0] in ('dose','missed'):
        return DoseLog.objects.filter(pk=key[1], status='pending' if key[0]=='dose' else 'unconfirmed').exists()
    if key[0] == 'visit':
        visit = Appointment.objects.filter(pk=key[1], cancelled=False, remind=True, starts_at__gt=timezone.now()).first()
        return bool(visit and str(visit.starts_at.timestamp()) == key[2])
    if key[0] == 'message':
        from .models import AppointmentMessage
        msg = AppointmentMessage.objects.filter(pk=key[1]).select_related('appointment').first()
        return bool(msg and n.user_id in (msg.appointment.patient_id, msg.appointment.assigned_doctor_id))
    if key[0] in ('visit-update','cancelled','changed'):
        visit = Appointment.objects.filter(pk=key[1]).first()
        return bool(visit and n.user_id in (visit.patient_id, visit.assigned_doctor_id))
    if key[0] == 'refill':
        from .models import Medication
        med = Medication.objects.filter(pk=key[1]).first()
        return bool(med and med.needs_refill)
    return True


def run_tick():
    started = monotonic()
    now = timezone.now()
    collect(now)
    sent = 0
    if not services.push_ready():
        return sent
    pending = PushDelivery.objects.filter(sent_at__isnull=True, attempts__lt=8, next_try__lte=now,
        notification__expires_at__gt=now).select_related('notification__user','subscription').order_by('next_try','pk')[:50]
    for d in pending:
        if monotonic()-started > 19:
            break
        n = d.notification
        if d.subscription.user_id != n.user_id or not eligible(n):
            PushDelivery.objects.filter(pk=d.pk).update(attempts=8)
            continue
        # Claim with compare-and-swap. If a worker dies, retry after the lease.
        if not PushDelivery.objects.filter(pk=d.pk, attempts=d.attempts, sent_at__isnull=True, next_try__lte=now).update(
                attempts=F('attempts')+1, next_try=now+timedelta(minutes=min(60,2**(d.attempts+1)))):
            continue
        if deliver(d.subscription):
            PushDelivery.objects.filter(pk=d.pk).update(sent_at=timezone.now())
            sent += 1
            if n.key.startswith('dose:'):
                DoseLog.objects.filter(pk=n.key.split(':')[1]).update(notified=True)
    return sent
