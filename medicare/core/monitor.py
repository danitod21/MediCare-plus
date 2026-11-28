from collections import defaultdict
from datetime import datetime, time, timedelta

from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db.models import OuterRef, Q, Subquery
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from . import services
from .models import BPReading, DoseLog, Medication, User


@never_cache
@login_required
@permission_required("core.monitor_patients", raise_exception=True)
@require_safe
def patient_monitor(request):
    now = services.local_now()
    day = now.date()
    start = timezone.make_aware(datetime.combine(day, time.min))
    query = request.GET.get("q", "").strip()
    patients = User.objects.filter(role=User.Role.PATIENT, is_superuser=False)
    if query:
        patients = patients.filter(Q(username__icontains=query) | Q(first_name__icontains=query)
                                   | Q(last_name__icontains=query))
    latest = BPReading.objects.filter(user=OuterRef("pk")).order_by("-measured_at", "-pk")
    patients = patients.annotate(latest_bp_id=Subquery(latest.values("pk")[:1])).order_by("username")
    page = Paginator(patients, 20).get_page(request.GET.get("page"))
    people = list(page.object_list)
    ids = [p.pk for p in people]
    readings = BPReading.objects.in_bulk([p.latest_bp_id for p in people if p.latest_bp_id])
    medications = defaultdict(list)
    for med in Medication.objects.with_stock().select_related("user").filter(user_id__in=ids):
        medications[med.user_id].append(med)
    logs = {(log.schedule_id, log.due_at): log for log in DoseLog.objects.filter(
        medication__user_id__in=ids, due_at__gte=start, due_at__lt=start + timedelta(days=1))}
    rows = []
    for patient in people:
        meds = medications[patient.pk]
        schedules = (slot for med in meds for slot in med.schedules.all())
        doses = services.scheduled_items(schedules, logs, day, now)
        rows.append({"patient": patient, "doses": doses,
                     "unconfirmed": sum(d["state"] == "unconfirmed" for d in doses),
                     "refills": [m for m in meds if m.needs_refill],
                     "bp": readings.get(patient.latest_bp_id)})
    return render(request, "patient_monitor.html", {"rows": rows, "page": page, "query": query, "now": now})
