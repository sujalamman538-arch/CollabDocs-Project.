
import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models, transaction
from django.db.models import Max


class UUIDModel(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    class Meta:
        abstract = True


class User(AbstractUser):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )
    first_name = models.CharField(max_length=50)
    last_name = models.CharField(max_length=50)
    email = models.CharField(max_length=254, unique=True)
    phone = models.CharField(max_length=15, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.email


class Workspace(UUIDModel):
    name = models.CharField(max_length=255)
    owner = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='owned_workspaces',
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class WorkspaceMember(UUIDModel):
    class Role(models.TextChoices):
        ADMIN = 'admin', 'Admin'
        EDITOR = 'editor', 'Editor'
        VIEWER = 'viewer', 'Viewer'

    workspace = models.ForeignKey(
        Workspace,
        on_delete=models.CASCADE,
        related_name='members',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='workspace_memberships',
    )
    role = models.CharField(max_length=6, choices=Role.choices)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['workspace', 'user'],
                name='unique_workspace_member',
            ),
        ]

    def __str__(self):
        return f'{self.user} - {self.workspace} ({self.role})'


class Document(UUIDModel):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'
        ARCHIVED = 'archived', 'Archived'

    title = models.CharField(max_length=255)
    content = models.TextField()
    workspace = models.ForeignKey(
        Workspace,
        on_delete=models.CASCADE,
        related_name='documents',
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='created_documents',
    )
    status = models.CharField(max_length=9, choices=Status.choices)
    updated_at = models.DateTimeField(auto_now=True)
    version_counter = models.PositiveIntegerField(
        default=0,
        editable=False
    )

    def save(self, *args, **kwargs):
        if hasattr(self, '_version_saved_by'):
            version_saved_by = self._version_saved_by
        else:
            version_saved_by = getattr(
                self,
                '_saved_by',
                self.created_by,
            )

        explicit_actor = (
            getattr(self, '_version_saved_by', None)
            or getattr(self, '_saved_by', None)
        )
        missing_actor = object()
        previous_audit_actor = getattr(
            self,
            '_audit_actor',
            missing_actor,
        )

        if explicit_actor is not None:
            self._audit_actor = explicit_actor

        if hasattr(self, '_version_saved_by'):
            del self._version_saved_by

        if hasattr(self, '_saved_by'):
            del self._saved_by

        try:
            with transaction.atomic():
                if self._state.adding:
                    self.version_counter = 0
                    super().save(*args, **kwargs)

                    locked_document = type(self).objects.select_for_update().get(
                        pk=self.pk
                    )
                else:
                    locked_document = type(self).objects.select_for_update().get(
                        pk=self.pk
                    )
                    self.version_counter = locked_document.version_counter
                    super().save(*args, **kwargs)

                latest_version_number = (
                    DocumentVersion.objects.filter(
                        document_id=self.pk
                    ).aggregate(
                        max_version=Max('version_number')
                    )['max_version'] or 0
                )

                version_number = max(
                    locked_document.version_counter,
                    latest_version_number,
                ) + 1

                type(self).objects.filter(pk=self.pk).update(
                    version_counter=version_number
                )

                self.version_counter = version_number

                DocumentVersion.objects.create(
                    document=self,
                    content=self.content,
                    version_number=version_number,
                    saved_by=version_saved_by,
                )
        finally:
            if previous_audit_actor is missing_actor:
                self.__dict__.pop('_audit_actor', None)
            else:
                self._audit_actor = previous_audit_actor

    def __str__(self):
        return self.title


class DocumentVersion(UUIDModel):
    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name='versions',
    )
    content = models.TextField()
    version_number = models.PositiveIntegerField()
    saved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='saved_document_versions',
    )
    saved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['document', 'version_number'],
                name='unique_document_version_number',
            ),
            models.CheckConstraint(
                condition=models.Q(version_number__gte=1),
                name='document_version_positive',
            ),
        ]

    def __str__(self):
        return f'{self.document} (version {self.version_number})'


class Comment(UUIDModel):
    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name='comments',
    )
    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='comments',
    )
    content = models.TextField()
    parent = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='replies',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'Comment on {self.document} by {self.author or "Unknown user"}'


class Tag(UUIDModel):
    name = models.CharField(max_length=100, unique=True)
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='created_tags',
        editable=False,
    )
    documents = models.ManyToManyField(
        Document,
        related_name='tags',
        blank=True,
    )

    def __str__(self):
        return self.name


class AuditLog(UUIDModel):
    actor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='audit_logs',
    )
    action = models.CharField(max_length=50)
    model_name = models.CharField(max_length=100)
    object_id = models.CharField(max_length=100)
    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.action} {self.model_name} {self.object_id}'
