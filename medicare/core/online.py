"""Additive workflows; existing routes remain unchanged."""
import secrets
from datetime import timedelta
from uuid import uuid4

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .forms import Styled
from .models import Activity, Appointment, AppointmentMessage, DoseLog, Notification, User
from .notifications import enqueue, run_tick


def audit(actor, subject, action, object_id=None):
    Activity.objects.create(actor=actor, subject=subject, action=action, object_id=object_id)


@csrf_exempt  # machine-to-machine, never cookie-authorized
@never_cache
@require_http_methods(["GET", "POST"])
def cron_tick(request):
    token = settings.CRON_SECRET
    if not token or not secrets.compare_digest(request.headers.get('Authorization', ''), 'Bearer '+token):
        return JsonResponse({'ok': False}, status=403)
    sent = run_tick()
    return JsonResponse({'ok': True, 'accepted_pushes': sent})


@never_cache
@login_required
@require_safe
def inbox(request):
    from .services import push_ready
    return render(request, 'notifications.html', {'notices': request.user.notifications.all()[:100],
        'push_ready': push_ready(), 'push_enabled':request.user.push_subs.exists()})


@login_required
@require_POST
def read_notices(request):
    request.user.notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
    return redirect('notifications')


class MessageForm(Styled, forms.Form):
    text = forms.CharField(label='Message', max_length=2000, widget=forms.Textarea(attrs={'rows':3}))


class RescheduleForm(Styled, forms.Form):
    starts_at = forms.DateTimeField(label='New date and time', widget=forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type':'datetime-local'}))

    def clean_starts_at(self):
        value = self.cleaned_data['starts_at']
        if value <= timezone.now():
            raise forms.ValidationError('Choose a future date and time.')
        return value


def accessible_visits(user):
    if user.role == User.Role.DOCTOR:
        return Appointment.objects.filter(assigned_doctor=user)
    if user.is_patient:
        return Appointment.objects.filter(patient=user)
    return Appointment.objects.none()


@never_cache
@login_required
@require_http_methods(['GET','POST'])
def conversation(request, pk):
    visit = get_object_or_404(accessible_visits(request.user).select_related('patient','assigned_doctor'), pk=pk)
    is_doctor = request.user.role == User.Role.DOCTOR
    form = MessageForm()
    reschedule = RescheduleForm(initial={'starts_at':timezone.localtime(visit.starts_at)})
    if request.method == 'POST':
        with transaction.atomic():
            visit = get_object_or_404(accessible_visits(request.user).select_for_update(), pk=pk)
            if visit.cancelled or not visit.assigned_doctor_id:
                raise PermissionDenied
            if request.POST.get('action') == 'reschedule':
                if not is_doctor:
                    raise PermissionDenied
                reschedule = RescheduleForm(request.POST)
                if reschedule.is_valid():
                    new = reschedule.cleaned_data['starts_at']
                    User.objects.select_for_update().get(pk=request.user.pk)
                    if Appointment.objects.filter(assigned_doctor=request.user, starts_at=new, cancelled=False).exclude(pk=pk).exists():
                        reschedule.add_error('starts_at','You already have an appointment at this time.')
                    else:
                        visit.starts_at = new
                        visit.reminder_sent = False
                        visit.save(update_fields=['starts_at','reminder_sent'])
                        audit(request.user, visit.patient, 'Appointment rescheduled by doctor', pk)
                        enqueue(visit.patient, f'changed:{pk}:{uuid4().hex}', 'Appointment changed', 'Your doctor changed the appointment time. Review the new schedule.', f'/appointments/{pk}/')
                        messages.success(request, 'Appointment updated. The patient has an inbox notification.')
                        return redirect('visit_chat', pk=pk)
            elif request.POST.get('action') == 'message':
                form = MessageForm(request.POST)
                if form.is_valid():
                    item = AppointmentMessage.objects.create(appointment=visit, sender=request.user, text=form.cleaned_data['text'])
                    other = visit.patient if is_doctor else visit.assigned_doctor
                    enqueue(other, f'message:{item.pk}', 'New appointment message', 'Open MediCare+ to read your message.', f'/appointments/{pk}/chat/')
                    audit(request.user, visit.patient, 'Appointment message sent', pk)
                    return redirect('visit_chat', pk=pk)
            else:
                return HttpResponse(status=400)
    return render(request, 'conversation.html', {'visit':visit,'thread':visit.conversation.select_related('sender').order_by('-created_at','-pk')[:200][::-1],
        'form':form,'reschedule':reschedule,'is_doctor':is_doctor})


@never_cache
@login_required
@require_safe
def doctor_schedule(request):
    if request.user.role != User.Role.DOCTOR:
        raise PermissionDenied
    visits = request.user.assigned_visits.select_related('patient')
    return render(request, 'doctor_schedule.html', {'visits':visits.filter(cancelled=False, starts_at__gte=timezone.now())[:100],
        'past':visits.filter(Q(cancelled=True)|Q(starts_at__lt=timezone.now())).order_by('-starts_at')[:50]})


@never_cache
@login_required
@require_safe
def calendar_download(request, pk):
    visit = get_object_or_404(accessible_visits(request.user), pk=pk, cancelled=False)
    # Generic summary intentionally excludes medical/clinic details from personal calendar files.
    from datetime import timezone as utc
    stamp = lambda d: d.astimezone(utc.utc).strftime('%Y%m%dT%H%M%SZ')
    content = '\r\n'.join(['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//MediCare+//Visits//EN','BEGIN:VEVENT',
        f'UID:visit-{visit.pk}@medicare-plus',f'DTSTAMP:{stamp(timezone.now())}',f'DTSTART:{stamp(visit.starts_at)}',
        'SUMMARY:MediCare+ appointment','END:VEVENT','END:VCALENDAR',''])
    return HttpResponse(content, content_type='text/calendar; charset=utf-8', headers={'Content-Disposition':'attachment; filename="appointment.ics"'})


@never_cache
@login_required
@require_safe
def adherence(request):
    if not request.user.is_patient:
        raise PermissionDenied
    from . import services
    services.sync([request.user])
    days = 30 if request.GET.get('days') == '30' else 7
    today = timezone.localdate()
    rows=[]
    for i in reversed(range(days)):
        day=today-timedelta(days=i)
        counts=DoseLog.objects.filter(medication__user=request.user, due_at__date=day, due_at__lte=timezone.now()).aggregate(
            taken=Count('id',filter=Q(status='taken')), skipped=Count('id',filter=Q(status='skipped')),
            unconfirmed=Count('id',filter=Q(status='unconfirmed')))
        total=sum(counts.values())
        rows.append({'day':day,**counts,'percent':round(counts['taken']*100/total) if total else None})
    return render(request,'adherence.html',{'rows':rows,'days':days})


@never_cache
@login_required
@require_safe
def analytics(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    return render(request,'analytics.html',{'stats':[
        ('Patients',User.objects.filter(role='patient',is_superuser=False).count()),
        ('Doctors',User.objects.filter(role='doctor').count()),
        ('Caregivers',User.objects.filter(role='caregiver').count()),
        ('Upcoming appointments',Appointment.objects.filter(cancelled=False,starts_at__gte=timezone.now()).count()),
        ('Recorded doses',DoseLog.objects.exclude(status='pending').count()),
        ('Unread notifications',Notification.objects.filter(read_at__isnull=True).count())],
        'events':Activity.objects.select_related('actor','subject')[:100]})


@never_cache
@login_required
@require_safe
def activity(request):
    qs=Activity.objects.filter(subject=request.user)
    if request.user.role==User.Role.DOCTOR:
        qs=Activity.objects.filter(actor=request.user)
    return render(request,'activity.html',{'events':qs.select_related('actor')[:100]})
