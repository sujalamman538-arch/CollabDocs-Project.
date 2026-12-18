from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from collabdocs.models import (
    AuditLog,
    Comment,
    Document,
    DocumentVersion,
    Tag,
    User,
    Workspace,
    WorkspaceMember,
)
from collabdocs.permissions import (
    CanAccessComment,
    IsWorkspaceAdmin,
    IsWorkspaceEditorOrAdmin,
    IsWorkspaceMember,
)
from collabdocs.serializers.comments import CommentSerializer
from collabdocs.serializers.documents import (
    DocumentSerializer,
    DocumentTagsInputSerializer,
    DocumentVersionSerializer,
)
from collabdocs.serializers.tags import TagSerializer
from collabdocs.serializers.users import UserSerializer
from collabdocs.serializers.workspaces import (
    WorkspaceMemberCreateSerializer,
    WorkspaceMemberSerializer,
    WorkspaceSerializer,
)


def _get_membership(user, workspace):
    if not getattr(user, 'is_authenticated', False) or workspace is None:
        return None
    return WorkspaceMember.objects.filter(
        workspace=workspace,
        user=user,
    ).first()


def _require_workspace_role(user, workspace, roles):
    membership = _get_membership(user, workspace)
    if membership is None or membership.role not in roles:
        raise PermissionDenied(
            'You do not have the required workspace role for this action.'
        )
    return membership


class UserViewSet(
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    queryset = User.objects.all().order_by('-created_at')
    serializer_class = UserSerializer

    def get_permissions(self):
        if self.action == 'create':
            return [AllowAny()]
        return [IsAuthenticated()]


class WorkspaceViewSet(viewsets.ModelViewSet):
    serializer_class = WorkspaceSerializer
    permission_classes = [IsAuthenticated, IsWorkspaceMember]

    def get_queryset(self):
        return (
            Workspace.objects.filter(members__user=self.request.user)
            .annotate(member_count=Count('members', distinct=True))
            .distinct()
            .order_by('-created_at')
        )

    def get_permissions(self):
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsAuthenticated(), IsWorkspaceAdmin()]
        return [IsAuthenticated(), IsWorkspaceMember()]

    def perform_create(self, serializer):
        with transaction.atomic():
            workspace = serializer.save(owner=self.request.user)
            WorkspaceMember.objects.create(
                workspace=workspace,
                user=self.request.user,
                role=WorkspaceMember.Role.ADMIN,
            )

    @action(detail=True, methods=['get'], url_path='stats')
    def stats(self, request, pk=None):
        workspace = self.get_object()
        doc_counts = workspace.documents.aggregate(
            total=Count('id'),
            draft=Count('id', filter=Q(status=Document.Status.DRAFT)),
            published=Count('id', filter=Q(status=Document.Status.PUBLISHED)),
            archived=Count('id', filter=Q(status=Document.Status.ARCHIVED)),
        )
        return Response(
            {
                'workspace_id': str(workspace.id),
                'member_count': workspace.members.count(),
                'documents': doc_counts,
                'comment_count': Comment.objects.filter(
                    document__workspace=workspace
                ).count(),
            }
        )


class WorkspaceMemberListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]

    def get_workspace(self):
        return get_object_or_404(Workspace, pk=self.kwargs['workspace_id'])

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return WorkspaceMemberCreateSerializer
        return WorkspaceMemberSerializer

    def get_queryset(self):
        workspace = self.get_workspace()
        _require_workspace_role(
            self.request.user,
            workspace,
            {
                WorkspaceMember.Role.ADMIN,
                WorkspaceMember.Role.EDITOR,
                WorkspaceMember.Role.VIEWER,
            },
        )
        return (
            WorkspaceMember.objects.filter(workspace=workspace)
            .select_related('user')
            .order_by('joined_at')
        )

    def create(self, request, *args, **kwargs):
        workspace = self.get_workspace()
        _require_workspace_role(
            request.user,
            workspace,
            {WorkspaceMember.Role.ADMIN},
        )

        if not workspace.is_active:
            raise ValidationError(
                {'workspace': 'Cannot modify members of an inactive workspace.'}
            )

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        target_user = serializer.validated_data['user']
        role = serializer.validated_data['role']

        with transaction.atomic():
            member, created = WorkspaceMember.objects.select_for_update().get_or_create(
                workspace=workspace,
                user=target_user,
                defaults={'role': role},
            )
            if not created:
                if (
                    member.user_id == workspace.owner_id
                    and role != WorkspaceMember.Role.ADMIN
                ):
                    raise ValidationError(
                        {'role': 'Workspace owner must remain an admin.'}
                    )
                member.role = role
                member.save(update_fields=['role'])

        output = WorkspaceMemberSerializer(member)
        return Response(
            output.data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class WorkspaceMemberDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = WorkspaceMemberSerializer
    lookup_url_kwarg = 'member_id'

    def get_workspace(self):
        return get_object_or_404(Workspace, pk=self.kwargs['workspace_id'])

    def get_queryset(self):
        workspace = self.get_workspace()
        return WorkspaceMember.objects.filter(
            workspace=workspace
        ).select_related('user', 'workspace')

    def perform_update(self, serializer):
        member = self.get_object()
        _require_workspace_role(
            self.request.user,
            member.workspace,
            {WorkspaceMember.Role.ADMIN},
        )
        new_role = serializer.validated_data.get('role', member.role)
        if (
            member.user_id == member.workspace.owner_id
            and new_role != WorkspaceMember.Role.ADMIN
        ):
            raise ValidationError(
                {'role': 'Workspace owner cannot be demoted from admin.'}
            )
        serializer.save()

    def perform_destroy(self, instance):
        _require_workspace_role(
            self.request.user,
            instance.workspace,
            {WorkspaceMember.Role.ADMIN},
        )
        if instance.user_id == instance.workspace.owner_id:
            raise ValidationError(
                {'detail': 'Workspace owner cannot be removed.'}
            )
        instance.delete()


class DocumentViewSet(viewsets.ModelViewSet):
    serializer_class = DocumentSerializer

    def get_queryset(self):
        queryset = (
            Document.objects.filter(workspace__members__user=self.request.user)
            .select_related('workspace', 'created_by')
            .prefetch_related('tags')
            .annotate(comment_count=Count('comments', distinct=True))
            .distinct()
            .order_by('-updated_at')
        )

        workspace_id = self.request.query_params.get('workspace')
        doc_status = self.request.query_params.get('status')
        tag_name = self.request.query_params.get('tag')
        search = self.request.query_params.get('search')

        if workspace_id:
            queryset = queryset.filter(workspace_id=workspace_id)
        if doc_status:
            queryset = queryset.filter(status=doc_status)
        if tag_name:
            queryset = queryset.filter(tags__name__iexact=tag_name.strip())
        if search:
            queryset = queryset.filter(
                Q(title__icontains=search) | Q(content__icontains=search)
            )

        return queryset

    def get_permissions(self):
        if self.action in ('update', 'partial_update', 'destroy', 'tags'):
            return [IsAuthenticated(), IsWorkspaceEditorOrAdmin()]
        return [IsAuthenticated(), IsWorkspaceMember()]

    def perform_create(self, serializer):
        workspace = serializer.validated_data['workspace']
        _require_workspace_role(
            self.request.user,
            workspace,
            {WorkspaceMember.Role.ADMIN, WorkspaceMember.Role.EDITOR},
        )
        serializer.save(
            created_by=self.request.user,
            _version_saved_by=self.request.user,
        )

    def perform_update(self, serializer):
        serializer.save(_version_saved_by=self.request.user)

    @action(detail=True, methods=['get'], url_path='versions')
    def versions(self, request, pk=None):
        document = self.get_object()
        qs = document.versions.select_related('saved_by').order_by('-version_number')
        serializer = DocumentVersionSerializer(qs, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['get'], url_path='stats')
    def stats(self, request, pk=None):
        document = self.get_object()


# Create your views here.
