from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Count, Q
from django.utils import timezone

WEEKDAYS = [(0, "Mon"), (1, "Tue"), (2, "Wed"), (3, "Thu"), (4, "Fri"), (5, "Sat"), (6, "Sun")]

# state -> (icon, label, css key). Badges always carry icon + text, never colour alone.
BADGES = {
    "taken": ("✅", "Taken", "taken"),
    "skipped": ("⏭️", "Skipped", "skipped"),
    "unconfirmed": ("❓", "Unconfirmed", "unconfirmed"),
    "pending": ("⏰", "Due now", "due"),
    "upcoming": ("🕒", "Upcoming", "upcoming"),
}


class User(AbstractUser):
    class Role(models.TextChoices):
        PATIENT = "patient", "I take medicines (patient)"
        CAREGIVER = "caregiver", "I help someone (caregiver)"

        DOCTOR = "doctor", "Doctor"

    class Meta(AbstractUser.Meta):
        permissions = [("monitor_patients", "Can monitor all patient records")]

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.PATIENT)
    grace_minutes = models.PositiveSmallIntegerField(
        "Minutes before a missed dose becomes Unconfirmed", default=30,
        validators=[MinValueValidator(5), MaxValueValidator(240)])

    @property
    def is_patient(self):
        return self.role == self.Role.PATIENT

    @property
    def display_name(self):
        return self.first_name or self.username


class MedicationQuerySet(models.QuerySet):
    def with_stock(self):
        """Annotate taken-dose counts so remaining stock needs no per-row query."""
        return self.annotate(taken_n=Count("doses", filter=Q(doses__status="taken"))).prefetch_related("schedules")


class Medication(models.Model):
    class Threshold(models.TextChoices):
        DAYS = "days", "days of medicine left"
        UNITS = "units", "units (tablets etc.) left"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="medications")
    name = models.CharField(max_length=80)
    dosage = models.CharField("Strength / form", max_length=80, blank=True, help_text="For example: 500 mg tablet")
    instructions = models.TextField("Instructions", blank=True, max_length=400, help_text="For example: take after food")
    units_per_dose = models.PositiveSmallIntegerField(
        "Units per dose", default=1, validators=[MinValueValidator(1), MaxValueValidator(20)])
    starting_quantity = models.PositiveIntegerField(
        "Total quantity received", validators=[MaxValueValidator(100000)],
        help_text="Remaining = this number minus doses you mark as Taken")
    refill_threshold = models.PositiveIntegerField("Warn me when only", default=7, validators=[MaxValueValidator(10000)])
    threshold_type = models.CharField(max_length=5, choices=Threshold.choices, default=Threshold.DAYS)
    refill_alerted_on = models.DateField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = MedicationQuerySet.as_manager()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def taken_count(self):
        n = getattr(self, "taken_n", None)
        return n if n is not None else self.doses.filter(status="taken").count()

    @property
    def remaining(self):
        return max(0, self.starting_quantity - self.taken_count * self.units_per_dose)

    @property
    def doses_per_day(self):
        return sum(len(s.weekday_list) / 7 for s in self.schedules.all())

    @property
    def days_left(self):
        dpd = self.doses_per_day
        return None if dpd == 0 else int(self.remaining / (self.units_per_dose * dpd))

    @property
    def needs_refill(self):
        if self.remaining == 0:
            return True
        if self.threshold_type == self.Threshold.UNITS:
            return self.remaining <= self.refill_threshold
        return self.days_left is not None and self.days_left <= self.refill_threshold


class Schedule(models.Model):
    medication = models.ForeignKey(Medication, on_delete=models.CASCADE, related_name="schedules")
    time = models.TimeField()
    days = models.CharField(max_length=13, default="0,1,2,3,4,5,6")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["time"]

    @property
    def weekday_list(self):
        return [int(x) for x in self.days.split(",") if x != ""]

    @property
    def days_label(self):
        wl = self.weekday_list
        return "Every day" if len(wl) == 7 else ", ".join(n for i, n in WEEKDAYS if i in wl)


class DoseLog(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Due now"  # internal: due, waiting for a response
        TAKEN = "taken", "Taken"
        SKIPPED = "skipped", "Skipped"
        UNCONFIRMED = "unconfirmed", "Unconfirmed"

    medication = models.ForeignKey(Medication, on_delete=models.CASCADE, related_name="doses")
    schedule = models.ForeignKey(Schedule, null=True, on_delete=models.SET_NULL, related_name="doses")
    due_at = models.DateTimeField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    responded_at = models.DateTimeField(null=True, blank=True)
    notified = models.BooleanField(default=False)

    class Meta:
        ordering = ["-due_at"]
        constraints = [models.UniqueConstraint(fields=["schedule", "due_at"], name="one_log_per_slot")]
        indexes = [models.Index(fields=["medication", "due_at"])]

    @property
    def badge(self):
        return BADGES[self.status]


class CaregiverLink(models.Model):
    reminder_alerts = models.BooleanField("Send this caregiver reminder alerts", default=False)
    share_visits = models.BooleanField("Appointment dates and locations", default=False)
    patient = models.ForeignKey(User, on_delete=models.CASCADE, related_name="caregiver_links")
    caregiver = models.ForeignKey(User, on_delete=models.CASCADE, related_name="patient_links")
    share_meds = models.BooleanField("Medicines and doses", default=True)
    share_bp = models.BooleanField("Blood pressure log", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["patient", "caregiver"], name="one_link_per_pair")]


class BPReading(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="bp_readings")
    systolic = models.PositiveSmallIntegerField(validators=[MinValueValidator(60), MaxValueValidator(260)])
    diastolic = models.PositiveSmallIntegerField(validators=[MinValueValidator(30), MaxValueValidator(160)])
    pulse = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(30), MaxValueValidator(220)])
    measured_at = models.DateTimeField(default=timezone.now)
    note = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["-measured_at"]


class PushSubscription(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="push_subs")
    endpoint = models.TextField(unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)


class Appointment(models.Model):
    patient = models.ForeignKey(User, on_delete=models.CASCADE, related_name="appointments")
    assigned_doctor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="assigned_visits")
    starts_at = models.DateTimeField("Date and time")
    clinic = models.CharField(max_length=100)
    doctor = models.CharField(max_length=100, blank=True)
    location = models.CharField("Room or address", max_length=180, blank=True)
    questions = models.TextField("Questions for my doctor", max_length=1500, blank=True)
    notes = models.TextField("Notes after the visit", max_length=1500, blank=True)
    packed = models.JSONField(default=list)
    remind = models.BooleanField("Remind me one day before by push notification", default=False)
    reminder_sent = models.BooleanField(default=False)
    cancelled = models.BooleanField(default=False)

    class Meta:
        ordering = ["starts_at", "pk"]
        indexes = [models.Index(fields=["patient", "starts_at"])]


class Notification(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    key = models.CharField(max_length=200)
    title = models.CharField(max_length=100)
    body = models.CharField(max_length=240)
    path = models.CharField(max_length=200, default="/notifications/")
    caregiver_link = models.ForeignKey(CaregiverLink, null=True, blank=True, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="unique_user_notification")]


class PushDelivery(models.Model):
    notification = models.ForeignKey(Notification, on_delete=models.CASCADE, related_name="deliveries")
    subscription = models.ForeignKey(PushSubscription, on_delete=models.CASCADE)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_try = models.DateTimeField(default=timezone.now, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["notification", "subscription"], name="unique_notification_device")]


class AppointmentMessage(models.Model):
    appointment = models.ForeignKey(Appointment, on_delete=models.CASCADE, related_name="conversation")
    sender = models.ForeignKey(User, on_delete=models.CASCADE)
    text = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]


class Activity(models.Model):
    actor = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="performed_activities")
    subject = models.ForeignKey(User, on_delete=models.CASCADE, related_name="activity")
    action = models.CharField(max_length=80)
    object_id = models.PositiveBigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
