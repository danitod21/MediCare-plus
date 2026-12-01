from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from .models import Activity

@receiver(user_logged_in, dispatch_uid='medicare_login_activity')
def log_login(sender, request, user, **kwargs):
    Activity.objects.create(actor=user, subject=user, action='Signed in')
