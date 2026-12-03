import uuid
from django.db import models


class ImportBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    fingerprint = models.CharField(max_length=64, unique=True)
    document = models.JSONField()
    reviewed_checks = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-created_at"]


class Site(models.Model):
    domain = models.CharField(max_length=253, primary_key=True)
    aliases = models.JSONField(default=list)
    requested_php = models.CharField(max_length=16, blank=True)
    latest_import = models.ForeignKey(ImportBatch, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["domain"]
