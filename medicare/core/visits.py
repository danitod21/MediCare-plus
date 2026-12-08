from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .forms import Styled
from .models import Appointment, User
from .reports import visit_pdf
from .views import patient_required


class VisitForm(Styled, forms.ModelForm):
    starts_at = forms.DateTimeField(label="Date and time", widget=forms.DateTimeInput(
        format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}))

    class Meta:
        model = Appointment
        fields = ["starts_at", "clinic", "doctor", "location", "remind", "assigned_doctor"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        f = self.fields["assigned_doctor"]
        f.queryset = User.objects.filter(role=User.Role.DOCTOR, is_active=True).order_by("username")
        f.label = "MediCare+ doctor account (optional)"
        f.help_text = "Choose only the doctor you know. They can read this visit conversation and reschedule it."
        if self.instance.pk and self.instance.assigned_doctor_id:
            f.queryset = User.objects.filter(pk=self.instance.assigned_doctor_id)
            f.disabled = True
            f.help_text = "This visit is linked to a doctor. Create a new visit for a different doctor."


class PreparationForm(Styled, forms.ModelForm):
    packed = forms.MultipleChoiceField(label="What I have ready", required=False,
        widget=forms.CheckboxSelectMultiple,
        choices=[("list", "Medicine list"), ("letter", "Referral letter"), ("id", "Identification")])

    class Meta:
        model = Appointment
        fields = ["packed", "questions", "notes"]
        widgets = {key: forms.Textarea(attrs={"rows": 2}) for key in ("questions", "notes")}


@patient_required
@require_http_methods(["GET", "POST"])
def planner(request, pk=None):
    visits = request.user.appointments.all()
    now = timezone.now()
    current = get_object_or_404(visits, pk=pk) if pk else visits.filter(starts_at__gte=now, cancelled=False).first()
    if request.method == "POST" and not current:
        return redirect("appointments")
    form = PreparationForm(request.POST if request.method == "POST" else None, instance=current)
    if request.method == "POST" and form.is_valid():
        form.save(commit=False).save(update_fields=["packed", "questions", "notes"])
        from .online import audit
        audit(request.user, request.user, "Visit preparation saved", current.pk)
        messages.success(request, "Visit preparation saved.")
        return redirect("visit", pk=current.pk)
    others = visits.exclude(pk=current.pk) if current else visits
    return render(request, "appointments.html", {"visit": current, "form": form, "others": others,
                  "is_next": current and current == visits.filter(starts_at__gte=now, cancelled=False).first()})


@patient_required
@require_http_methods(["GET", "POST"])
def edit_visit(request, pk=None):
    visits = request.user.appointments
    instance = get_object_or_404(visits, pk=pk) if pk else None
    initial = {}
    if not pk and request.GET.get("followup"):
        previous = get_object_or_404(visits, pk=request.GET["followup"])
        initial = {f: getattr(previous, f) for f in ("clinic", "doctor", "location")}
    form = VisitForm(request.POST if request.method == "POST" else None, instance=instance, initial=initial)
    if request.method == "POST" and form.is_valid():
        visit = form.save(commit=False)
        visit.patient = request.user
        if {"starts_at", "remind"}.intersection(form.changed_data):
            visit.reminder_sent = False
        if instance:
            fields = list(VisitForm.Meta.fields)
            if {"starts_at", "remind"}.intersection(form.changed_data):
                fields.append("reminder_sent")
            visit.save(update_fields=fields)
        else:
            visit.save()
        from .online import audit
        from .notifications import enqueue
        from uuid import uuid4
        audit(request.user, request.user, "Appointment saved", visit.pk)
        if visit.assigned_doctor_id and (not instance or form.changed_data):
            enqueue(visit.assigned_doctor, f"visit-update:{visit.pk}:{uuid4().hex}", "Appointment updated", "Review your appointment schedule.", f"/appointments/{visit.pk}/chat/")
        return redirect("visit", pk=visit.pk)
    return render(request, "appointment_form.html", {"form": form, "visit": instance})


@patient_required
@require_POST
def cancel_visit(request, pk):
    visit = get_object_or_404(request.user.appointments, pk=pk)
    visit.cancelled = True
    visit.save(update_fields=["cancelled"])
    from .online import audit
    from .notifications import enqueue
    audit(request.user, request.user, "Appointment cancelled", pk)
    if visit.assigned_doctor_id:
        enqueue(visit.assigned_doctor, f"cancelled:{pk}", "Appointment cancelled", "Review your schedule.", f"/appointments/{pk}/chat/")
    return redirect("visit", pk=pk)


@never_cache
@login_required
@require_safe
def report(request, patient_id):
    if patient_id != request.user.pk and not request.user.has_perm("core.monitor_patients"):
        raise PermissionDenied
    patient = get_object_or_404(User, pk=patient_id, role=User.Role.PATIENT)
    content = visit_pdf(patient)
    return HttpResponse(content, content_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="MediCare-visit-{patient.pk}-{timezone.localdate()}.pdf"'})


def send_visit_reminders(now):
    from .services import send_push
    sent = 0
    visits = Appointment.objects.filter(remind=True, cancelled=False, reminder_sent=False,
                                       starts_at__gt=now, starts_at__lte=now + timedelta(days=1))
    for visit in visits.select_related("patient"):
        claimed = visits.filter(pk=visit.pk).update(reminder_sent=True)
        if claimed:
            delivered = send_push(visit.patient, "Appointment reminder", "You have a visit within the next day.",
                                  f"/appointments/{visit.pk}/")
            if not delivered:
                Appointment.objects.filter(pk=visit.pk, starts_at=visit.starts_at).update(reminder_sent=False)
            sent += delivered
    return sent
