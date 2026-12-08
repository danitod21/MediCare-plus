import json
from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.db.models import Avg, Count, Q
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache

from . import services
from .forms import (BMIForm, BPForm, GrantForm, LoginForm, MedicationForm, RegisterForm,
                    ScheduleForm, SettingsForm)
from .models import BPReading, CaregiverLink, DoseLog, Medication, PushSubscription, Schedule


def patient_required(view):
    """Every route that creates, changes or deletes data goes through this: caregivers can never reach it."""
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_patient:
            messages.info(request, "That page is for patients. Caregivers have read-only access.")
            return redirect("caregivers")
        return view(request, *args, **kwargs)
    return wrapper


def _safe_next(request, default):
    nxt = request.POST.get("next", "")
    ok = url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure())
    return nxt if ok and nxt else default


class Landing(LoginView):
    template_name = "landing.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_default_redirect_url(self):
        if self.request.user.role == "doctor" and not self.request.user.has_perm("core.monitor_patients"):
            return reverse("doctor_schedule")
        if self.request.user.has_perm("core.monitor_patients"):
            return reverse("patient_monitor")
        return super().get_default_redirect_url()


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegisterForm(request.POST or None)
    if form.is_valid():
        login(request, form.save())
        messages.success(request, "Welcome to MediCare+! Add your first medicine to get started.")
        return redirect("dashboard")
    return render(request, "register.html", {"form": form})


@patient_required
def dashboard(request):
    user = request.user
    services.sync([user])
    now = services.local_now()
    items = services.doses_for_day(user, now.date(), now)
    meds = list(user.medications.with_stock())
    done = sum(i["state"] in ("taken", "skipped") for i in items)
    next_dose = next((item for item in items if item["state"] in ("pending", "upcoming")), None)
    hour = now.hour
    return render(request, "dashboard.html", {
        "greeting": "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening",
        "today": now.date(),
        "next_dose": next_dose,
        "next_visit": user.appointments.filter(cancelled=False, starts_at__gte=now).first(),
        "items": items,
        "alerts": [m for m in meds if m.needs_refill],
        "taken_n": sum(i["state"] == "taken" for i in items),
        "unconfirmed_n": sum(i["state"] == "unconfirmed" for i in items),
        "summary": f"{done} of {len(items)} doses answered today" if items else "",
    })


# ---- medicines -------------------------------------------------------------
@patient_required
def med_list(request):
    return render(request, "med_list.html", {"meds": request.user.medications.with_stock()})


@patient_required
def med_add(request):
    form = MedicationForm(request.POST or None)
    if form.is_valid():
        med = form.save(commit=False)
        med.user = request.user
        med.save()
        from .online import audit
        audit(request.user, request.user, "Medicine added", med.pk)
        t = form.cleaned_data.get("first_dose_time")
        if t:
            Schedule.objects.create(medication=med, time=t)
        messages.success(request, f"{med.name} added.")
        return redirect("reminders" if not t else "med_list")
    return render(request, "med_form.html", {"form": form, "title": "Add a medicine"})


@patient_required
def med_edit(request, pk):
    med = get_object_or_404(Medication, pk=pk, user=request.user)
    form = MedicationForm(request.POST or None, instance=med, editing=True)
    if form.is_valid():
        form.save()
        from .online import audit
        audit(request.user, request.user, "Medicine edited", med.pk)
        messages.success(request, f"{med.name} updated.")
        return redirect("med_list")
    return render(request, "med_form.html", {"form": form, "title": f"Edit {med.name}", "med": med})


@patient_required
@require_POST
def med_delete(request, pk):
    med = get_object_or_404(Medication, pk=pk, user=request.user)
    med.delete()
    from .online import audit
    audit(request.user, request.user, "Medicine removed", pk)
    messages.success(request, f"{med.name} deleted.")
    return redirect("med_list")


# ---- reminders & dose responses -------------------------------------------
@patient_required
def reminders(request):
    user = request.user
    sform, gform = ScheduleForm(user), SettingsForm(instance=user)
    if request.method == "POST":
        if request.POST.get("which") == "settings":
            gform = SettingsForm(request.POST, instance=user)
            if gform.is_valid():
                gform.save()
                from .online import audit
                audit(request.user, request.user, "Reminder preferences saved")
                messages.success(request, "Saved.")
                return redirect("reminders")
        else:
            sform = ScheduleForm(user, request.POST)
            if sform.is_valid():
                slot = sform.save()
                from .online import audit
                audit(request.user, request.user, "Reminder added", slot.pk)
                messages.success(request, "Reminder added.")
                return redirect("reminders")
    return render(request, "reminders.html", {
        "meds": user.medications.with_stock(), "sform": sform, "gform": gform,
        "push_enabled": user.push_subs.exists(), "push_ready": services.push_ready()})


@patient_required
@require_POST
def schedule_delete(request, pk):
    get_object_or_404(Schedule, pk=pk, medication__user=request.user).delete()
    from .online import audit
    audit(request.user, request.user, "Reminder removed", pk)
    messages.success(request, "Reminder removed.")
    return redirect("reminders")


@patient_required
@require_POST
def dose_respond(request):
    action = request.POST.get("action")
    if action not in ("taken", "skipped"):
        return HttpResponseBadRequest("Bad action")
    now = services.local_now()
    if request.POST.get("log"):
        log = get_object_or_404(DoseLog, pk=request.POST["log"], medication__user=request.user)
    else:
        s = get_object_or_404(Schedule, pk=request.POST.get("schedule"), medication__user=request.user)
        log, _ = DoseLog.objects.get_or_create(
            schedule=s, due_at=services.due_at(s, now.date()), defaults={"medication": s.medication})
    log.status, log.responded_at = action, now
    log.save(update_fields=["status", "responded_at"])
    from .online import audit
    audit(request.user, request.user, "Dose outcome recorded", log.pk)
    messages.success(request, f"{log.medication.name}: marked {action}.")
    return redirect(_safe_next(request, "dashboard"))


@patient_required
def history(request):
    user = request.user
    services.sync([user])
    status = request.GET.get("status", "")
    since = services.local_now() - timedelta(days=30)
    base = DoseLog.objects.filter(medication__user=user, due_at__gte=since).exclude(status="pending")
    c = base.aggregate(taken=Count("id", filter=Q(status="taken")), skipped=Count("id", filter=Q(status="skipped")),
                       unconfirmed=Count("id", filter=Q(status="unconfirmed")))
    total = sum(c.values())
    logs = base.filter(status=status) if status in ("taken", "skipped", "unconfirmed") else base
    return render(request, "history.html", {
        "logs": logs.select_related("medication")[:150], "counts": c, "status": status,
        "rate": round(100 * c["taken"] / total) if total else None})


# ---- stock ----------------------------------------------------------------
@patient_required
def refills(request):
    meds = sorted(request.user.medications.with_stock(), key=lambda m: (not m.needs_refill, m.name.lower()))
    return render(request, "refills.html", {"meds": meds})


@patient_required
@require_POST
def refill_add(request, pk):
    med = get_object_or_404(Medication, pk=pk, user=request.user)
    try:
        qty = int(request.POST.get("qty", ""))
        assert 1 <= qty <= 100000
    except (ValueError, AssertionError):
        messages.error(request, "Enter a quantity between 1 and 100000.")
        return redirect("refills")
    med.starting_quantity += qty
    med.refill_alerted_on = None
    med.save(update_fields=["starting_quantity", "refill_alerted_on"])
    from .online import audit
    audit(request.user, request.user, "Refill recorded", med.pk)
    messages.success(request, f"Added {qty} to {med.name}.")
    return redirect("refills")


# ---- health tools ---------------------------------------------------------
@patient_required
def bmi(request):
    form = BMIForm(request.GET) if request.GET else BMIForm()
    result = None
    if request.GET and form.is_valid():
        h, w = form.cleaned_data["height_cm"] / 100, form.cleaned_data["weight_kg"]
        v = round(w / (h * h), 1)
        label = ("Below the usual range" if v < 18.5 else "Within the usual range" if v < 25
                 else "Above the usual range" if v < 30 else "Well above the usual range")
        result = {"value": v, "label": label}
    return render(request, "bmi.html", {"form": form, "result": result})


@patient_required
def bp(request):
    form = BPForm(request.POST or None)
    if form.is_valid():
        r = form.save(commit=False)
        r.user = request.user
        r.save()
        from .online import audit
        audit(request.user, request.user, "Blood pressure reading saved", r.pk)
        messages.success(request, "Reading saved.")
        return redirect("bp")
    readings = request.user.bp_readings.all()[:30]
    week = request.user.bp_readings.filter(measured_at__gte=services.local_now() - timedelta(days=7))
    avg = week.aggregate(s=Avg("systolic"), d=Avg("diastolic"))
    return render(request, "bp.html", {
        "form": form, "readings": readings,
        "avg": f"{round(avg['s'])}/{round(avg['d'])}" if avg["s"] else None})


@patient_required
@require_POST
def bp_delete(request, pk):
    get_object_or_404(BPReading, pk=pk, user=request.user).delete()
    from .online import audit
    audit(request.user, request.user, "Blood pressure reading removed", pk)
    messages.success(request, "Reading deleted.")
    return redirect("bp")


# ---- caregivers (patients manage; caregivers read) --------------------------
@login_required
def caregivers(request):
    user = request.user
    if not user.is_patient:
        links = user.patient_links.select_related("patient")
        return render(request, "caregivers.html", {"links": links})
    form = GrantForm(user, request.POST or None)
    if form.is_valid():
        d = form.cleaned_data
        CaregiverLink.objects.update_or_create(
            patient=user, caregiver=form.caregiver,
            defaults={"share_meds": d["share_meds"], "share_bp": d["share_bp"], "share_visits": d["share_visits"], "reminder_alerts": d["reminder_alerts"]})
        from .online import audit
        audit(request.user, request.user, "Caregiver permissions saved")
        messages.success(request, f"Access saved for {form.caregiver.username}.")
        return redirect("caregivers")
    return render(request, "caregivers.html", {
        "form": form, "links": user.caregiver_links.select_related("caregiver")})


@patient_required
@require_POST
def caregiver_revoke(request, pk):
    get_object_or_404(CaregiverLink, pk=pk, patient=request.user).delete()
    from .online import audit
    audit(request.user, request.user, "Caregiver access revoked", pk)
    messages.success(request, "Access removed.")
    return redirect("caregivers")


@login_required
def caregiver_patient(request, patient_id):
    """Read-only view. GET only, no writes, and only for a patient who granted this caregiver access."""
    link = get_object_or_404(CaregiverLink, patient_id=patient_id, caregiver=request.user)
    patient, now = link.patient, services.local_now()
    ctx = {"link": link, "patient": patient}
    if link.share_meds:
        ctx["items"] = services.doses_for_day(patient, now.date(), now)
        ctx["meds"] = patient.medications.with_stock()
    if link.share_visits:
        ctx["visits"] = patient.appointments.filter(starts_at__gte=now, cancelled=False)
    if link.share_bp:
        ctx["readings"] = patient.bp_readings.all()[:7]
    return render(request, "caregiver_patient.html", ctx)


# ---- push -----------------------------------------------------------------
@login_required
@require_POST
def push_subscribe(request):
    try:
        data = json.loads(request.body)
        endpoint, keys = data["endpoint"], data["keys"]
        p256dh, auth = keys["p256dh"], keys["auth"]
        from .notifications import safe_endpoint
        if not safe_endpoint(endpoint) or not all(isinstance(k,str) and 0 < len(k) <= 255 for k in (p256dh,auth)):
            raise ValueError
    except (ValueError, KeyError, TypeError, AssertionError):
        return JsonResponse({"ok": False}, status=400)
    # A browser may change accounts; never send another user's queued events to this endpoint.
    from django.db import transaction
    with transaction.atomic():
        sub, created = PushSubscription.objects.select_for_update().get_or_create(
            endpoint=endpoint, defaults={"user": request.user, "p256dh": p256dh, "auth": auth})
        if not created and sub.user_id != request.user.pk:
            from .models import PushDelivery
            PushDelivery.objects.filter(subscription=sub).delete()
        sub.user, sub.p256dh, sub.auth = request.user, p256dh, auth
        sub.save(update_fields=["user","p256dh","auth"])
    return JsonResponse({"ok": True})


@login_required
@require_POST
def push_test(request):
    from .notifications import deliver

    subscriptions = list(request.user.push_subs.all())
    if not services.push_ready():
        messages.error(request, "Web Push is not configured on the server.")
    elif not subscriptions:
        messages.error(request, "No devices are registered. Turn on notifications on this device first.")
    else:
        accepted = sum(deliver(sub, "MediCare+ test", "This is a test notification.", "/notifications/")
                       for sub in subscriptions)
        if accepted:
            messages.success(request, f"The push service accepted the test for {accepted} of {len(subscriptions)} registered device(s).")
        elif not request.user.push_subs.exists():
            messages.error(request, "The device subscription expired. Turn on notifications again and retry the test.")
        else:
            messages.error(request, "The push service did not accept the test. Check the server's VAPID configuration and try again.")
    return redirect("notifications" if request.POST.get("inbox") else "reminders" if request.user.is_patient else "notifications")


@login_required
@require_POST
def push_unsubscribe(request):
    try:
        endpoint = json.loads(request.body)["endpoint"]
        if not isinstance(endpoint, str):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok":False}, status=400)
    request.user.push_subs.filter(endpoint=endpoint).delete()
    return JsonResponse({"ok":True})


def service_worker(request):
    resp = render(request, "sw.js", content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/"
    resp["Cache-Control"] = "no-cache"
    return resp
