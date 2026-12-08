from datetime import timedelta
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from .models import Activity, Appointment, AppointmentMessage, CaregiverLink, Notification, PushDelivery, PushSubscription, User
from .notifications import collect, enqueue, run_tick, safe_endpoint


@override_settings(STORAGES={'default': {'BACKEND':'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}}, SECURE_SSL_REDIRECT=False, CRON_SECRET='test-secret', VAPID_PUBLIC_KEY='public', VAPID_PRIVATE_KEY='private')
class OnlineTests(TestCase):
    def setUp(self):
        self.patient = User.objects.create_user('patient')
        self.other = User.objects.create_user('other')
        self.doctor = User.objects.create_user('doctor', role='doctor')
        self.other_doctor = User.objects.create_user('otherdoctor', role='doctor')
        self.cg = User.objects.create_user('caregiver', role='caregiver')
        self.visit = Appointment.objects.create(patient=self.patient, assigned_doctor=self.doctor,
            clinic='Test clinic', starts_at=timezone.now()+timedelta(hours=2), remind=True)

    def test_cron_auth_and_method(self):
        url = reverse('cron_tick')
        self.assertEqual(self.client.get(url).status_code,403)
        self.assertEqual(self.client.head(url).status_code,405)
        self.assertEqual(self.client.post(url).status_code,403)
        with patch('core.online.run_tick', return_value=1) as tick:
            for request in (self.client.get, self.client.post):
                response = request(url, HTTP_AUTHORIZATION='Bearer test-secret')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {'ok': True, 'accepted_pushes': 1})
            self.assertEqual(tick.call_count, 2)

    def test_push_test_reports_provider_acceptance(self):
        self.client.force_login(self.patient)
        url = reverse('push_test')
        with patch('core.notifications.deliver', return_value=True) as deliver:
            response = self.client.post(url, {'inbox': '1'}, follow=True)
            self.assertContains(response, 'No devices are registered')
            deliver.assert_not_called()
            sub = PushSubscription.objects.create(user=self.patient,
                endpoint='https://fcm.googleapis.com/fcm/send/test', p256dh='a', auth='b')
            PushSubscription.objects.create(user=self.other,
                endpoint='https://fcm.googleapis.com/fcm/send/other', p256dh='a', auth='b')
            response = self.client.post(url, {'inbox': '1'}, follow=True)
            self.assertContains(response, 'accepted the test for 1 of 1 registered device')
            deliver.assert_called_once_with(sub, 'MediCare+ test', 'This is a test notification.', '/notifications/')

    def test_chat_is_private(self):
        url=reverse('visit_chat',args=[self.visit.pk])
        for user in (self.other,self.other_doctor,self.cg):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code,404)
            self.assertEqual(self.client.post(url,{'action':'message','text':'not allowed'}).status_code,404)
        self.client.force_login(self.patient)
        self.assertEqual(self.client.post(url,{'action':'message','text':'Can we reschedule?'}).status_code,302)
        self.assertEqual(AppointmentMessage.objects.count(),1)
        self.assertTrue(Notification.objects.filter(user=self.doctor).exists())
        self.client.force_login(self.doctor)
        self.assertContains(self.client.get(url),'Can we reschedule?')

    def test_reschedule_only_assigned_doctor(self):
        url=reverse('visit_chat',args=[self.visit.pk])
        new=timezone.localtime(timezone.now()+timedelta(days=3)).replace(second=0,microsecond=0)
        data={'action':'reschedule','starts_at':new.strftime('%Y-%m-%dT%H:%M')}
        self.client.force_login(self.patient)
        self.assertEqual(self.client.post(url,data).status_code,403)
        self.client.force_login(self.doctor)
        self.assertEqual(self.client.post(url,data).status_code,302)
        self.visit.refresh_from_db()
        self.assertEqual(self.visit.starts_at,new)
        self.assertTrue(Notification.objects.filter(user=self.patient,title='Appointment changed').exists())
        self.assertTrue(Activity.objects.filter(actor=self.doctor,subject=self.patient).exists())

    def test_ics_and_analytics_authorization(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('visit_calendar',args=[self.visit.pk])).status_code,404)
        self.assertEqual(self.client.get(reverse('analytics')).status_code,403)
        self.client.force_login(self.patient)
        r=self.client.get(reverse('visit_calendar',args=[self.visit.pk]))
        self.assertEqual(r.status_code,200)
        self.assertIn(b'BEGIN:VCALENDAR',r.content)
        self.assertNotIn(b'Test clinic',r.content)

    def test_caregiver_consent_and_dedup(self):
        link=CaregiverLink.objects.create(patient=self.patient,caregiver=self.cg,share_visits=True)
        collect(timezone.now())
        self.assertEqual(Notification.objects.filter(user=self.patient).count(),1)
        self.assertFalse(Notification.objects.filter(user=self.cg).exists())
        link.reminder_alerts=True;link.save()
        collect(timezone.now());collect(timezone.now())
        self.assertEqual(Notification.objects.filter(user=self.cg).count(),1)
        link.delete()
        self.assertFalse(Notification.objects.filter(user=self.cg).exists())

    def test_retry_after_failure(self):
        sub=PushSubscription.objects.create(user=self.patient,endpoint='https://fcm.googleapis.com/fcm/send/test',p256dh='a',auth='b')
        n=enqueue(self.patient,'example','Test','Test')
        with patch('core.notifications.collect'),patch('core.notifications.deliver',return_value=False):
            self.assertEqual(run_tick(),0)
        d=PushDelivery.objects.get(notification=n,subscription=sub)
        self.assertIsNone(d.sent_at);self.assertEqual(d.attempts,1)
        PushDelivery.objects.filter(pk=d.pk).update(next_try=timezone.now()-timedelta(seconds=1))
        with patch('core.notifications.collect'),patch('core.notifications.deliver',return_value=True):
            self.assertEqual(run_tick(),1);self.assertEqual(run_tick(),0)
        d.refresh_from_db();self.assertIsNotNone(d.sent_at)

    def test_push_hosts(self):
        for url in ('http://fcm.googleapis.com','https://localhost/a','https://fcm.googleapis.com.evil.test/a','https://fcm.googleapis.com:444/a','https://fcm.googleapis.com@evil.test/a'):
            self.assertFalse(safe_endpoint(url))
        self.assertTrue(safe_endpoint('https://fcm.googleapis.com/fcm/send/test'))

    def test_inbox_read_only_own(self):
        a=enqueue(self.patient,'a','First','Test');b=enqueue(self.other,'b','Second','Test')
        self.client.force_login(self.patient)
        self.assertContains(self.client.get(reverse('notifications')),'First')
        self.assertNotContains(self.client.get(reverse('notifications')),'Second')
        self.client.post(reverse('notifications_read'))
        a.refresh_from_db();b.refresh_from_db();self.assertIsNotNone(a.read_at);self.assertIsNone(b.read_at)

    def test_malay_and_existing_pages(self):
        self.client.force_login(self.patient)
        self.client.post(reverse('set_language'),{'language':'ms','next':'/dashboard/'})
        self.assertContains(self.client.get(reverse('dashboard')),'Janji temu')
        for route in ('med_list','reminders','history','refills','bp','bmi','caregivers','appointments','adherence','activity','notifications'):
            self.assertEqual(self.client.get(reverse(route)).status_code,200,route)
