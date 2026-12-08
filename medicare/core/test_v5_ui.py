from django.test import TestCase, override_settings
from django.urls import reverse
from .models import User


@override_settings(STORAGES={"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}, "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}})
class V5PresentationTests(TestCase):
    def test_public_landing_retains_real_login_and_registration(self):
        response = self.client.get(reverse("landing"))
        self.assertContains(response, 'id="hero-title"')
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, reverse("register"))
        self.assertNotContains(response, 'id="theme-select"')
        self.assertNotContains(response, 'id="motion-toggle"')

    def test_preferences_are_centralized_for_every_role(self):
        response = self.client.get(reverse("preferences"))
        for control in ("theme-select", "language-select", "motion-toggle"):
            self.assertContains(response, f'id="{control}"', count=1)
        for role, page in (("patient", "dashboard"), ("doctor", "doctor_schedule"), ("caregiver", "caregivers")):
            account = User.objects.create_user(role, role=role)
            self.client.force_login(account)
            response = self.client.get(reverse(page))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, reverse("preferences"))
            self.assertNotContains(response, 'id="theme-select"')
            self.assertNotContains(response, 'id="motion-toggle"')
            self.assertContains(self.client.get(reverse("preferences")), 'id="theme-select"', count=1)
            self.client.logout()

    def test_language_form_uses_existing_django_endpoint(self):
        response = self.client.post(reverse("set_language"), {"language": "ms", "next": reverse("preferences")})
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.get(reverse("preferences")), "Tetapan")

    def test_patient_dashboard_links_to_real_features(self):
        self.client.force_login(User.objects.create_user("patient"))
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, 'class="mc-bento"')
        for route in ("med_list", "appointments", "reminders", "refills", "notifications", "bp", "history", "caregivers"):
            self.assertContains(response, reverse(route))
