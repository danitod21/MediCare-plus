import random
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core import services
from core.models import BPReading, CaregiverLink, DoseLog, Medication, Schedule, User

PASSWORD = "Demo12345!"


class Command(BaseCommand):
    help = "Create demo accounts and sample data (development only)."

    def handle(self, *args, **opts):
        if not settings.DEBUG:
            raise CommandError("seed_demo only runs when DJANGO_DEBUG=1")
        if User.objects.filter(username="demo_patient").exists():
            raise CommandError("Demo data already exists")
        p = User.objects.create_user("demo_patient", password=PASSWORD, first_name="Aminah")
        c = User.objects.create_user("demo_caregiver", password=PASSWORD, first_name="Hafiz", role="caregiver")
        CaregiverLink.objects.create(patient=p, caregiver=c, share_meds=True, share_bp=True)
        specs = [("Metformin", "500 mg tablet", "Take after food", 1, 60, ["08:00", "20:00"]),
                 ("Amlodipine", "5 mg tablet", "Take in the morning", 1, 14, ["08:00"]),
                 ("Vitamin D", "1000 IU capsule", "", 1, 90, ["13:00"])]
        today, rnd = timezone.localdate(), random.Random(1)
        for name, dosage, ins, upd, qty, times in specs:
            m = Medication.objects.create(user=p, name=name, dosage=dosage, instructions=ins,
                                          units_per_dose=upd, starting_quantity=qty)
            for t in times:
                h, mi = map(int, t.split(":"))
                s = Schedule.objects.create(medication=m, time=timezone.datetime(2000, 1, 1, h, mi).time())
                for back in range(1, 8):
                    DoseLog.objects.create(
                        medication=m, schedule=s, due_at=services.due_at(s, today - timedelta(days=back)),
                        status=rnd.choices(["taken", "skipped", "unconfirmed"], [8, 1, 1])[0])
        for back in range(6):
            BPReading.objects.create(user=p, systolic=rnd.randint(118, 138), diastolic=rnd.randint(72, 88),
                                     pulse=rnd.randint(62, 80), measured_at=timezone.now() - timedelta(days=back, hours=2))
        self.stdout.write(f"Created demo_patient and demo_caregiver, password {PASSWORD}")
