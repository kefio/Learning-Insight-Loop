import uuid

from django.db import models


class AnalysisRun(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        REVIEW_REQUIRED = "review_required", "Review required"
        READY = "ready", "Ready"
        RUNNING = "running", "Running"
        PARTIAL = "partial", "Partial"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.PENDING)
    current_agent = models.CharField(max_length=128, blank=True, default="")
    progress = models.PositiveSmallIntegerField(default=0)

    subject = models.CharField(max_length=120, blank=True, default="")
    class_name = models.CharField(max_length=120, blank=True, default="")
    learning_objective = models.TextField(blank=True, default="")
    pdf_filename = models.CharField(max_length=255, blank=True, default="")
    source_files = models.JSONField(default=list, blank=True)
    pdf_file = models.FileField(upload_to="uploads/", blank=True, null=True)

    document = models.JSONField(default=dict, blank=True)
    assessment = models.JSONField(default=dict, blank=True)
    analysis = models.JSONField(default=dict, blank=True)
    review = models.JSONField(default=dict, blank=True)
    trace = models.JSONField(default=list, blank=True)
    errors = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.id} - {self.status}"
