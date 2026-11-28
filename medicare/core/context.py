from django.conf import settings


def site(request):
    return {"VAPID_PUBLIC_KEY": settings.VAPID_PUBLIC_KEY}
