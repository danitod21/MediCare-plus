import time

from django.core.management.base import BaseCommand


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
        from core.notifications import run_tick
        sent = run_tick()
        self.stdout.write(f"tick ok, {sent} push(es) sent")
