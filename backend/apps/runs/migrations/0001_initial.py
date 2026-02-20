from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="AnalysisRun",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("status", models.CharField(choices=[("pending", "Pending"), ("review_required", "Review required"), ("ready", "Ready"), ("running", "Running"), ("partial", "Partial"), ("completed", "Completed"), ("failed", "Failed")], default="pending", max_length=32)),
                ("current_agent", models.CharField(blank=True, default="", max_length=128)),
                ("progress", models.PositiveSmallIntegerField(default=0)),
                ("subject", models.CharField(blank=True, default="", max_length=120)),
                ("class_name", models.CharField(blank=True, default="", max_length=120)),
                ("learning_objective", models.TextField(blank=True, default="")),
                ("pdf_filename", models.CharField(blank=True, default="", max_length=255)),
                ("source_files", models.JSONField(blank=True, default=list)),
                ("pdf_file", models.FileField(blank=True, null=True, upload_to="uploads/")),
                ("document", models.JSONField(blank=True, default=dict)),
                ("assessment", models.JSONField(blank=True, default=dict)),
                ("analysis", models.JSONField(blank=True, default=dict)),
                ("review", models.JSONField(blank=True, default=dict)),
                ("trace", models.JSONField(blank=True, default=list)),
                ("errors", models.JSONField(blank=True, default=list)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
    ]
