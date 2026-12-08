from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from . import models

@admin.register(models.User)
class AccountAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("MediCare+", {"fields": ("role",)}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("MediCare+", {"fields": ("role",)}),)
for m in (models.Medication, models.Schedule, models.DoseLog, models.CaregiverLink,
          models.BPReading, models.PushSubscription):
    admin.site.register(m)

admin.site.register(models.Appointment)
