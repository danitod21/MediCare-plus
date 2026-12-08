from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.utils import timezone

from .models import WEEKDAYS, BPReading, Medication, Schedule, User

DT_FMT = "%Y-%m-%dT%H:%M"


class Styled:
    """Adds CSS classes to every widget so forms need no per-field template code."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            w = f.widget
            if isinstance(w, forms.CheckboxSelectMultiple):
                continue
            w.attrs["class"] = ("form-check-input" if isinstance(w, forms.CheckboxInput)
                                else "form-select" if isinstance(w, forms.Select) else "form-control")


class LoginForm(Styled, AuthenticationForm):
    pass


class RegisterForm(Styled, UserCreationForm):
    class Meta:
        model = User
        fields = ("username", "email", "role")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].help_text = "Optional"
        self.fields["role"].choices = [(role.value, role.label) for role in (User.Role.PATIENT, User.Role.CAREGIVER)]
        self.fields["role"].label = "I am a"


class MedicationForm(Styled, forms.ModelForm):
    first_dose_time = forms.TimeField(
        required=False, label="First daily reminder time",
        widget=forms.TimeInput(attrs={"type": "time"}), help_text="Optional. You can add more times later in Reminders.")

    class Meta:
        model = Medication
        fields = ["name", "dosage", "instructions", "units_per_dose", "starting_quantity",
                  "refill_threshold", "threshold_type"]
        widgets = {"instructions": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, editing=False, **kwargs):
        super().__init__(*args, **kwargs)
        if editing:
            del self.fields["first_dose_time"]


class ScheduleForm(Styled, forms.Form):
    medication = forms.ModelChoiceField(queryset=Medication.objects.none())
    time = forms.TimeField(label="Time", widget=forms.TimeInput(attrs={"type": "time"}))
    days = forms.MultipleChoiceField(label="Days", choices=WEEKDAYS, widget=forms.CheckboxSelectMultiple,
                                     initial=[str(i) for i, _ in WEEKDAYS])

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["medication"].queryset = user.medications.all()

    def save(self):
        d = self.cleaned_data
        return Schedule.objects.create(medication=d["medication"], time=d["time"],
                                       days=",".join(sorted(d["days"])))


class SettingsForm(Styled, forms.ModelForm):
    class Meta:
        model = User
        fields = ["grace_minutes"]


class BPForm(Styled, forms.ModelForm):
    measured_at = forms.DateTimeField(
        label="When", input_formats=[DT_FMT],
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format=DT_FMT))

    class Meta:
        model = BPReading
        fields = ["systolic", "diastolic", "pulse", "measured_at", "note"]
        labels = {"systolic": "Top number (systolic)", "diastolic": "Bottom number (diastolic)", "pulse": "Pulse (optional)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["measured_at"].initial = lambda: timezone.localtime().replace(second=0, microsecond=0)

    def clean(self):
        c = super().clean()
        s, d, t = c.get("systolic"), c.get("diastolic"), c.get("measured_at")
        if s and d and d >= s:
            self.add_error("diastolic", "The bottom number should be lower than the top number.")
        if t and t > timezone.now() + timezone.timedelta(minutes=5):
            self.add_error("measured_at", "This time is in the future.")
        return c


class GrantForm(Styled, forms.Form):
    share_visits = forms.BooleanField(required=False, label="Share my appointment dates, doctor and location")
    reminder_alerts = forms.BooleanField(required=False, label="Send this caregiver generic reminder alerts for shared information")
    username = forms.CharField(label="Caregiver's username", max_length=150)
    share_meds = forms.BooleanField(required=False, initial=True, label="Let them see my medicines and doses")
    share_bp = forms.BooleanField(required=False, label="Let them see my blood pressure log")

    def __init__(self, patient, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.patient = patient

    def clean_username(self):
        name = self.cleaned_data["username"].strip()
        try:
            u = User.objects.get(username__iexact=name, role=User.Role.CAREGIVER)
        except User.DoesNotExist:
            raise forms.ValidationError("No caregiver account has that username. Ask them to register as a caregiver first.")
        self.caregiver = u
        return name


class BMIForm(Styled, forms.Form):
    height_cm = forms.FloatField(label="Height (cm)", min_value=100, max_value=250)
    weight_kg = forms.FloatField(label="Weight (kg)", min_value=20, max_value=300)
