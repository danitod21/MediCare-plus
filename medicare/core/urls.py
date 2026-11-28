from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views as v
from . import visits
from .monitor import patient_monitor

urlpatterns = [
    path("appointments/", visits.planner, name="appointments"),
    path("appointments/add/", visits.edit_visit, name="visit_add"),
    path("appointments/<int:pk>/", visits.planner, name="visit"),
    path("appointments/<int:pk>/edit/", visits.edit_visit, name="visit_edit"),
    path("appointments/<int:pk>/cancel/", visits.cancel_visit, name="visit_cancel"),
    path("patients/<int:patient_id>/visit-report.pdf", visits.report, name="visit_report"),
    path("monitor/", patient_monitor, name="patient_monitor"),
    path("", v.Landing.as_view(), name="landing"),
    path("register/", v.register, name="register"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("dashboard/", v.dashboard, name="dashboard"),
    path("medications/", v.med_list, name="med_list"),
    path("medications/add/", v.med_add, name="med_add"),
    path("medications/<int:pk>/edit/", v.med_edit, name="med_edit"),
    path("medications/<int:pk>/delete/", v.med_delete, name="med_delete"),
    path("reminders/", v.reminders, name="reminders"),
    path("schedule/<int:pk>/delete/", v.schedule_delete, name="schedule_delete"),
    path("dose/respond/", v.dose_respond, name="dose_respond"),
    path("history/", v.history, name="history"),
    path("refills/", v.refills, name="refills"),
    path("refills/<int:pk>/add/", v.refill_add, name="refill_add"),
    path("bmi/", v.bmi, name="bmi"),
    path("bp/", v.bp, name="bp"),
    path("bp/<int:pk>/delete/", v.bp_delete, name="bp_delete"),
    path("caregivers/", v.caregivers, name="caregivers"),
    path("caregivers/revoke/<int:pk>/", v.caregiver_revoke, name="caregiver_revoke"),
    path("caregivers/view/<int:patient_id>/", v.caregiver_patient, name="caregiver_patient"),
    path("push/subscribe/", v.push_subscribe, name="push_subscribe"),
    path("push/test/", v.push_test, name="push_test"),
    path("sw.js", v.service_worker, name="sw"),
]
