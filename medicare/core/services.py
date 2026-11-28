"""Dose scheduling, Unconfirmed handling and push sending. All functions take `now` so they are testable."""
import json
from datetime import datetime, time, timedelta

from django.conf import settings
from django.utils import timezone

from .models import BADGES, DoseLog, Medication, Schedule


def local_now(now=None):
    return timezone.localtime(now or timezone.now())


def due_at(sched, day):
    return timezone.make_aware(datetime.combine(day, sched.time))


def _grace(sched):
    return timedelta(minutes=sched.medication.user.grace_minutes)


def doses_for_day(user, day, now=None):
    """Every dose slot for one day with its state. Pure read: nothing is written."""
    now = local_now(now)
    start = timezone.make_aware(datetime.combine(day, time.min))
    logs = {(l.schedule_id, l.due_at): l for l in
            DoseLog.objects.filter(medication__user=user, due_at__gte=start, due_at__lt=start + timedelta(days=1))}
    schedules = Schedule.objects.filter(medication__user=user).select_related("medication__user")
    return scheduled_items(schedules, logs, day, now)


def scheduled_items(schedules, logs, day, now):
    items = []
    for s in schedules:
        if day.weekday() not in s.weekday_list:
            continue
        d = due_at(s, day)
        log = logs.get((s.id, d))
        if log:
            state = log.status
            if state == "pending" and d + _grace(s) <= now:
                state = "unconfirmed"
        elif d > now:
            state = "upcoming"
        elif d < s.created_at:
            continue  # slot passed before this reminder existed
        else:
            state = "unconfirmed" if d + _grace(s) <= now else "pending"
        items.append({"med": s.medication, "sched": s, "due": d, "log": log, "state": state, "badge": BADGES[state]})
    return sorted(items, key=lambda i: i["due"])


def sync(users=None, now=None):
    """Create DoseLog rows for slots that are due (yesterday + today) and turn expired ones Unconfirmed."""
    now = local_now(now)
    qs = Schedule.objects.select_related("medication__user")
    if users is not None:
        qs = qs.filter(medication__user__in=users)
    for s in qs:
        for day in (now.date() - timedelta(days=1), now.date()):
            if day.weekday() not in s.weekday_list:
                continue
            d = due_at(s, day)
            if d > now or d < s.created_at:
                continue
            status = "unconfirmed" if d + _grace(s) <= now else "pending"
            DoseLog.objects.get_or_create(schedule=s, due_at=d, defaults={"medication": s.medication, "status": status})
    pend = DoseLog.objects.filter(status="pending").select_related("medication__user")
    if users is not None:
        pend = pend.filter(medication__user__in=users)
    for log in pend:
        if log.due_at + timedelta(minutes=log.medication.user.grace_minutes) <= now:
            log.status = "unconfirmed"
            log.save(update_fields=["status"])


def push_ready():
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def send_push(user, title, body, url="/dashboard/"):
    """Send a Web Push to every device of `user`. Returns the number delivered."""
    if not push_ready():
        return 0
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        return 0
    sent = 0
    for sub in user.push_subs.all():
        try:
            webpush(
                subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                data=json.dumps({"title": title, "body": body, "url": url}),
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": f"mailto:{settings.VAPID_CLAIM_EMAIL}"},
            )
            sent += 1
        except WebPushException as exc:
            if exc.response is not None and exc.response.status_code in (404, 410):
                sub.delete()  # device unsubscribed
    return sent


def refill_candidates():
    return [m for m in Medication.objects.with_stock().select_related("user") if m.needs_refill]
