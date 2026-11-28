import time

from django.core.management.base import BaseCommand

from core import services
from core.models import DoseLog


class Command(BaseCommand):
    help = "Create due doses, mark missed ones Unconfirmed, send push reminders. Run every minute (cron) or use --loop."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Keep running, once a minute")

    def handle(self, *args, **opts):
        while True:
            self.run_once()
            if not opts["loop"]:
                return
            time.sleep(60)

    def run_once(self):
        services.sync()
        today = services.local_now().date()
        from core.visits import send_visit_reminders
        sent = send_visit_reminders(services.local_now())
        for log in DoseLog.objects.filter(status="pending", notified=False).select_related("medication__user"):
            m = log.medication
            sent += services.send_push(
                m.user, f"Time for {m.name}",
                f"{m.dosage + ' · ' if m.dosage else ''}{m.units_per_dose} per dose. Tap to confirm.")
            log.notified = True
            log.save(update_fields=["notified"])
        for m in services.refill_candidates():
            if m.refill_alerted_on != today:
                days = f", about {m.days_left} day(s)" if m.days_left is not None else ""
                sent += services.send_push(m.user, f"Refill soon: {m.name}", f"{m.remaining} left{days}.", "/refills/")
                m.refill_alerted_on = today
                m.save(update_fields=["refill_alerted_on"])
        self.stdout.write(f"tick ok, {sent} push(es) sent")
