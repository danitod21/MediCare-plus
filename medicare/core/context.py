from django.conf import settings


def site(request):
    user = request.user
    return {"VAPID_PUBLIC_KEY": settings.VAPID_PUBLIC_KEY,
            "unread_count": user.notifications.filter(read_at__isnull=True).count() if user.is_authenticated else 0}
