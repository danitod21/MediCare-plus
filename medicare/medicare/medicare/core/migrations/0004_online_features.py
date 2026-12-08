from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [('core', '0003_caregiverlink_share_visits_appointment')]
    operations = [
        migrations.AddField(model_name='appointment', name='assigned_doctor', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='assigned_visits', to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name='caregiverlink', name='reminder_alerts', field=models.BooleanField(default=False, verbose_name='Send this caregiver reminder alerts')),
        migrations.CreateModel(name='Notification', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('key', models.CharField(max_length=200)), ('title', models.CharField(max_length=100)),
            ('body', models.CharField(max_length=240)), ('path', models.CharField(default='/notifications/', max_length=200)),
            ('created_at', models.DateTimeField(auto_now_add=True)), ('expires_at', models.DateTimeField()), ('read_at', models.DateTimeField(blank=True, null=True)),
            ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='notifications', to=settings.AUTH_USER_MODEL)),
            ('caregiver_link', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='core.caregiverlink')),
        ], options={'ordering':['-created_at','-pk'], 'constraints':[models.UniqueConstraint(fields=('user','key'), name='unique_user_notification')]}),
        migrations.CreateModel(name='PushDelivery', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('attempts', models.PositiveSmallIntegerField(default=0)), ('next_try', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
            ('sent_at', models.DateTimeField(blank=True, null=True)),
            ('notification', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='deliveries', to='core.notification')),
            ('subscription', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='core.pushsubscription')),
        ], options={'constraints':[models.UniqueConstraint(fields=('notification','subscription'), name='unique_notification_device')]}),
        migrations.CreateModel(name='AppointmentMessage', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('text', models.CharField(max_length=2000)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('appointment', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='conversation', to='core.appointment')),
            ('sender', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
        ], options={'ordering':['created_at','pk']}),
        migrations.CreateModel(name='Activity', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('action', models.CharField(max_length=80)), ('object_id', models.PositiveBigIntegerField(blank=True, null=True)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('actor', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='performed_activities', to=settings.AUTH_USER_MODEL)),
            ('subject', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='activity', to=settings.AUTH_USER_MODEL)),
        ], options={'ordering':['-created_at','-pk']}),
    ]
