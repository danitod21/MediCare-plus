from datetime import datetime, time, timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import BPReading, CaregiverLink, DoseLog, Medication, Schedule, User

PLAIN = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
         "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}


def at(h, m=0, days=0):
    """A local aware datetime today (+days) at h:m."""
    d = timezone.localdate() + timedelta(days=days)
    return timezone.make_aware(datetime.combine(d, time(h, m)))


@override_settings(STORAGES=PLAIN, SECURE_SSL_REDIRECT=False)
class Base(TestCase):
    def setUp(self):
        self.pat = User.objects.create_user("pat", password="x-Strong-pw-1")
        self.cg = User.objects.create_user("cara", password="x-Strong-pw-1", role="caregiver")
        self.med = Medication.objects.create(user=self.pat, name="Metformin", starting_quantity=10,
                                             refill_threshold=3, threshold_type="days")
        self.sched = Schedule.objects.create(medication=self.med, time=time(8, 0))
        Schedule.objects.filter(pk=self.sched.pk).update(created_at=at(0, 1, days=-3))  # exists since before the test days


class StockAndRefill(Base):
    def test_remaining_counts_only_taken(self):
        for i, st in enumerate(["taken", "taken", "skipped", "unconfirmed"]):
            DoseLog.objects.create(medication=self.med, schedule=self.sched, due_at=at(8, days=-i - 1), status=st)
        self.assertEqual(Medication.objects.with_stock().get(pk=self.med.pk).remaining, 8)

    def test_units_per_dose_and_days_left(self):
        self.med.units_per_dose = 2
        self.med.save()
        DoseLog.objects.create(medication=self.med, schedule=self.sched, due_at=at(8, days=-1), status="taken")
        m = Medication.objects.with_stock().get(pk=self.med.pk)
        self.assertEqual((m.remaining, m.days_left), (8, 4))  # 8 units, 2 per dose, 1 dose/day

    def test_refill_alert_threshold_days_and_units(self):
        m = Medication.objects.with_stock().get(pk=self.med.pk)
        self.assertFalse(m.needs_refill)  # 10 days left, threshold 3
        Medication.objects.filter(pk=self.med.pk).update(refill_threshold=10)
        self.assertTrue(Medication.objects.with_stock().get(pk=self.med.pk).needs_refill)
        Medication.objects.filter(pk=self.med.pk).update(threshold_type="units", refill_threshold=9)
        self.assertFalse(Medication.objects.with_stock().get(pk=self.med.pk).needs_refill)
        Medication.objects.filter(pk=self.med.pk).update(refill_threshold=10)
        self.assertTrue(Medication.objects.with_stock().get(pk=self.med.pk).needs_refill)

    def test_refill_add_increases_stock(self):
        self.client.force_login(self.pat)
        self.client.post(reverse("refill_add", args=[self.med.pk]), {"qty": "30"})
        self.med.refresh_from_db()
        self.assertEqual(self.med.starting_quantity, 40)
        self.client.post(reverse("refill_add", args=[self.med.pk]), {"qty": "-5"})
        self.med.refresh_from_db()
        self.assertEqual(self.med.starting_quantity, 40)


class ThreeStates(Base):
    def test_due_then_unconfirmed_after_grace(self):
        services.sync(now=at(8, 10))
        self.assertEqual(DoseLog.objects.get(due_at=at(8)).status, "pending")
        self.assertEqual(DoseLog.objects.get(due_at=at(8, days=-1)).status, "unconfirmed")  # yesterday's slot
        services.sync(now=at(8, 31))  # default grace 30 min
        self.assertEqual(DoseLog.objects.get(due_at=at(8)).status, "unconfirmed")

    def test_upcoming_has_no_log(self):
        services.sync(now=at(7, 0))
        self.assertFalse(DoseLog.objects.filter(due_at=at(8)).exists())  # today's 8:00 not due yet
        self.assertEqual(services.doses_for_day(self.pat, timezone.localdate(), at(7, 0))[0]["state"], "upcoming")

    def test_taken_and_skipped_via_view_and_change_of_mind(self):
        self.client.force_login(self.pat)
        url = reverse("dose_respond")
        self.client.post(url, {"schedule": self.sched.pk, "action": "taken"})
        log = DoseLog.objects.get(due_at=at(8))
        self.assertEqual(log.status, "taken")
        self.client.post(url, {"log": log.pk, "action": "skipped"})
        log.refresh_from_db()
        self.assertEqual(log.status, "skipped")
        self.assertEqual(self.client.post(url, {"log": log.pk, "action": "bogus"}).status_code, 400)

    def test_unconfirmed_can_still_be_marked_taken(self):
        services.sync(now=at(9, 0))
        log = DoseLog.objects.get(due_at=at(8))
        self.assertEqual(log.status, "unconfirmed")
        self.client.force_login(self.pat)
        self.client.post(reverse("dose_respond"), {"log": log.pk, "action": "taken"})
        log.refresh_from_db()
        self.assertEqual(log.status, "taken")

    def test_other_users_log_is_untouchable(self):
        other = User.objects.create_user("eve", password="x-Strong-pw-1")
        self.client.force_login(other)
        r = self.client.post(reverse("dose_respond"), {"schedule": self.sched.pk, "action": "taken"})
        self.assertEqual(r.status_code, 404)

    def test_tick_command(self):
        out = StringIO()
        call_command("tick", stdout=out)
        self.assertIn("tick ok", out.getvalue())


class Caregiver(Base):
    def link(self, **kw):
        return CaregiverLink.objects.create(patient=self.pat, caregiver=self.cg, **kw)

    def test_caregiver_cannot_reach_any_write_route(self):
        self.link()
        self.client.force_login(self.cg)
        for name, args in [("med_add", []), ("med_edit", [self.med.pk]), ("reminders", []), ("refills", []),
                           ("bp", []), ("dashboard", []), ("history", [])]:
            r = self.client.get(reverse(name, args=args))
            self.assertRedirects(r, reverse("caregivers"), fetch_redirect_response=False, msg_prefix=name)
        for name, args, data in [("dose_respond", [], {"schedule": self.sched.pk, "action": "taken"}),
                                 ("med_delete", [self.med.pk], {}), ("refill_add", [self.med.pk], {"qty": "5"}),
                                 ("bp_delete", [1], {})]:
            r = self.client.post(reverse(name, args=args), data)
            self.assertEqual(r.status_code, 302, name)
        self.assertEqual(DoseLog.objects.count(), 0)
        self.assertTrue(Medication.objects.filter(pk=self.med.pk).exists())
        self.med.refresh_from_db()
        self.assertEqual(self.med.starting_quantity, 10)

    def test_view_requires_link_and_respects_flags(self):
        self.client.force_login(self.cg)
        url = reverse("caregiver_patient", args=[self.pat.pk])
        self.assertEqual(self.client.get(url).status_code, 404)  # no link yet
        BPReading.objects.create(user=self.pat, systolic=121, diastolic=79)
        link = self.link(share_meds=True, share_bp=False)
        r = self.client.get(url)
        self.assertContains(r, "Metformin")
        self.assertNotContains(r, "121/79")
        self.assertNotContains(r, 'name="action"')  # no Taken/Skip buttons
        link.share_meds, link.share_bp = False, True
        link.save()
        r = self.client.get(url)
        self.assertContains(r, "121/79")
        self.assertNotContains(r, "Metformin")

    def test_grant_and_revoke(self):
        self.client.force_login(self.pat)
        r = self.client.post(reverse("caregivers"), {"username": "nobody"})
        self.assertContains(r, "No caregiver account")
        self.client.post(reverse("caregivers"), {"username": "CARA", "share_meds": "on"})
        link = CaregiverLink.objects.get()
        self.assertTrue(link.share_meds and not link.share_bp)
        self.client.post(reverse("caregiver_revoke", args=[link.pk]))
        self.assertEqual(CaregiverLink.objects.count(), 0)
        self.client.force_login(self.cg)
        self.assertEqual(self.client.get(reverse("caregiver_patient", args=[self.pat.pk])).status_code, 404)


class Pages(Base):
    def test_all_pages_render(self):
        self.client.force_login(self.pat)
        for name in ["dashboard", "med_list", "med_add", "reminders", "history", "refills", "bmi", "bp", "caregivers"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertEqual(self.client.get(reverse("med_edit", args=[self.med.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("sw")).status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("landing")).status_code, 200)
        self.assertEqual(self.client.get(reverse("register")).status_code, 200)
        self.client.force_login(self.cg)
        CaregiverLink.objects.create(patient=self.pat, caregiver=self.cg)
        self.assertEqual(self.client.get(reverse("caregivers")).status_code, 200)

    def test_anonymous_is_sent_to_login(self):
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)

    def test_register_and_login_flow(self):
        r = self.client.post(reverse("register"), {"username": "newbie", "role": "patient",
                                                    "password1": "Tr1cky-Pass-99", "password2": "Tr1cky-Pass-99"})
        self.assertRedirects(r, reverse("dashboard"))
        self.client.logout()
        r = self.client.post(reverse("landing"), {"username": "newbie", "password": "Tr1cky-Pass-99"})
        self.assertRedirects(r, reverse("dashboard"))

    def test_add_medication_with_first_time_creates_schedule(self):
        self.client.force_login(self.pat)
        self.client.post(reverse("med_add"), {"name": "Aspirin", "units_per_dose": 1, "starting_quantity": 30,
                                              "refill_threshold": 5, "threshold_type": "units", "first_dose_time": "09:30"})
        self.assertEqual(Schedule.objects.filter(medication__name="Aspirin", time=time(9, 30)).count(), 1)

    def test_schedule_form_saves_days(self):
        self.client.force_login(self.pat)
        self.client.post(reverse("reminders"), {"which": "schedule", "medication": self.med.pk, "time": "21:00", "days": ["0", "2"]})
        self.assertEqual(Schedule.objects.get(time=time(21, 0)).days_label, "Mon, Wed")

    def test_bmi(self):
        self.client.force_login(self.pat)
        r = self.client.get(reverse("bmi"), {"height_cm": 170, "weight_kg": 65})
        self.assertContains(r, "22.5")

    def test_bp_validation(self):
        self.client.force_login(self.pat)
        r = self.client.post(reverse("bp"), {"systolic": 80, "diastolic": 120, "measured_at": timezone.localtime().strftime("%Y-%m-%dT%H:%M")})
        self.assertContains(r, "should be lower")
        self.client.post(reverse("bp"), {"systolic": 120, "diastolic": 80, "measured_at": timezone.localtime().strftime("%Y-%m-%dT%H:%M")})
        self.assertEqual(BPReading.objects.count(), 1)

    def test_push_subscribe_and_genvapid(self):
        self.client.force_login(self.pat)
        ok = self.client.post(reverse("push_subscribe"), '{"endpoint":"https://fcm.googleapis.com/fcm/send/test","keys":{"p256dh":"a","auth":"b"}}',
                              content_type="application/json")
        self.assertEqual(ok.status_code, 200)
        bad = self.client.post(reverse("push_subscribe"), '{"endpoint":"http://x"}', content_type="application/json")
        self.assertEqual(bad.status_code, 400)
        out = StringIO()
        call_command("genvapid", stdout=out)
        self.assertIn("VAPID_PUBLIC_KEY=", out.getvalue())


class PatientMonitorTests(Base):
    def test_monitor_permissions_and_read_only_access(self):
        from django.contrib.auth.models import Permission

        url = reverse("patient_monitor")
        self.assertEqual(self.client.get(url).status_code, 302)
        doctor = User.objects.create_user("dr_review", role="doctor", is_staff=True)
        for user in (self.pat, self.cg, doctor):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 403)
        doctor.user_permissions.add(Permission.objects.get(codename="monitor_patients"))
        self.client.force_login(doctor)
        response = self.client.get(url)
        self.assertContains(response, "Metformin")
        self.assertEqual([r["patient"].pk for r in response.context["rows"]], [self.pat.pk])
        self.assertEqual(self.client.post(url).status_code, 405)
        self.assertFalse(DoseLog.objects.exists())
        self.assertContains(self.client.get(url, {"q": "nonmatching"}), "No patients match")
        self.assertRedirects(self.client.get(reverse("landing")), url)

    def test_monitor_shows_distinct_dose_states_refill_and_latest_reading(self):
        admin = User.objects.create_superuser("site-admin", password="example-password")
        self.client.force_login(admin)
        DoseLog.objects.create(medication=self.med, schedule=self.sched, due_at=at(8), status="skipped")
        Medication.objects.filter(pk=self.med.pk).update(starting_quantity=0)
        BPReading.objects.create(user=self.pat, systolic=120, diastolic=80, measured_at=at(8, days=-1))
        BPReading.objects.create(user=self.pat, systolic=121, diastolic=81, measured_at=at(8))
        response = self.client.get(reverse("patient_monitor"))
        self.assertContains(response, "Skipped")
        self.assertContains(response, "121/81")
        self.assertNotContains(response, "120/80")
        self.assertContains(response, "0 units remaining")
        self.assertEqual(response.context["rows"][0]["unconfirmed"], 0)

    def test_public_registration_excludes_doctor(self):
        from .forms import RegisterForm

        form = RegisterForm(data={"username": "publicdoctor", "role": "doctor",
                                  "password1": "Example-password-19", "password2": "Example-password-19"})
        self.assertFalse(form.is_valid())
        self.assertIn("role", form.errors)


class VisitWorkflowTests(Base):
    def test_patient_preparation_and_followup(self):
        self.client.force_login(self.pat)
        r = self.client.post(reverse("visit_add"), {"clinic": "Willow Clinic", "doctor": "Dr Noor",
            "location": "Room 2", "starts_at": at(10, 30, 2).strftime("%Y-%m-%dT%H:%M")})
        visit = self.pat.appointments.get()
        self.assertRedirects(r, reverse("visit", args=[visit.pk]))
        self.assertContains(self.client.get(reverse("dashboard")), "Willow Clinic")
        self.client.post(r.url, {"packed": ["list"], "questions": "Review evening schedule?", "notes": ""})
        visit.refresh_from_db()
        self.assertEqual(visit.packed, ["list"])
        self.assertEqual(visit.questions, "Review evening schedule?")
        self.assertContains(self.client.get(reverse("visit_add"), {"followup": visit.pk}), "Willow Clinic")
        self.client.post(reverse("visit_cancel", args=[visit.pk]))
        self.assertNotContains(self.client.get(reverse("dashboard")), "Willow Clinic")

    def test_pdf_and_appointment_access(self):
        from django.contrib.auth.models import Permission
        visit = self.pat.appointments.create(clinic="Willow", starts_at=at(9, days=2))
        url = reverse("visit_report", args=[self.pat.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        for who in (self.cg, User.objects.create_user("otherpatient")):
            self.client.force_login(who)
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(reverse("visit_edit", args=[visit.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("visit_cancel", args=[visit.pk])).status_code, 404)
        doctor = User.objects.create_user("authorized", role="doctor")
        doctor.user_permissions.add(Permission.objects.get(codename="monitor_patients"))
        for who in (self.pat, doctor):
            self.client.force_login(who)
            response = self.client.get(url)
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertTrue(response.content.startswith(b"%PDF"))
            self.assertIn("no-store", response["Cache-Control"])
        self.assertContains(self.client.get(reverse("patient_monitor")), url)

    def test_caregiver_shared_appointments_and_reminders(self):
        from unittest.mock import patch
        from .visits import send_visit_reminders
        visit = self.pat.appointments.create(clinic="Willow", questions="Private question", remind=True,
                                             starts_at=timezone.now()+timedelta(hours=2))
        link = CaregiverLink.objects.create(patient=self.pat, caregiver=self.cg)
        self.client.force_login(self.cg)
        url = reverse("caregiver_patient", args=[self.pat.pk])
        self.assertNotContains(self.client.get(url), "Willow")
        link.share_visits = True
        link.save()
        self.assertContains(self.client.get(url), "Willow")
        self.assertNotContains(self.client.get(url), "Private question")
        with patch("core.services.send_push", return_value=1):
            self.assertEqual(send_visit_reminders(timezone.now()), 1)
            self.assertEqual(send_visit_reminders(timezone.now()), 0)
