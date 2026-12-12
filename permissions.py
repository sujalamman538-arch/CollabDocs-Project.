
from rest_framework.permissions import SAFE_METHODS, BasePermission

from collabdocs.models import Workspace, WorkspaceMember


def _workspace_for(obj):
    if isinstance(obj, Workspace):
        return obj

    document = getattr(obj, 'document', None)

    if document is not None:
        return getattr(document, 'workspace', None)

    return getattr(obj, 'workspace', None)


def _membership_for(user, workspace):
    if not getattr(user, 'is_authenticated', False) or workspace is None:
        return None

    return WorkspaceMember.objects.filter(
        workspace=workspace,
        user=user,
    ).first()


class IsWorkspaceMember(BasePermission):
    message = 'You must be a member of this workspace.'

    def has_permission(self, request, view):
        return bool(getattr(request.user, 'is_authenticated', False))

    def has_object_permission(self, request, view, obj):
        workspace = _workspace_for(obj)
        return _membership_for(request.user, workspace) is not None


class IsWorkspaceAdmin(IsWorkspaceMember):
    message = 'Only workspace admins can manage members.'

    def has_object_permission(self, request, view, obj):
        membership = _membership_for(
            request.user,
            _workspace_for(obj)
        )

        return bool(
            membership
            and membership.role == WorkspaceMember.Role.ADMIN
        )


class IsWorkspaceEditorOrAdmin(IsWorkspaceMember):
    message = 'Only workspace admins and editors can modify documents.'

    def has_object_permission(self, request, view, obj):
        membership = _membership_for(
            request.user,
            _workspace_for(obj)
        )

        return bool(
            membership
            and membership.role in (
                WorkspaceMember.Role.ADMIN,
                WorkspaceMember.Role.EDITOR,
            )
        )


class IsCommentAuthor(IsWorkspaceMember):
    message = 'Only the comment author can edit this comment.'

    def has_object_permission(self, request, view, obj):
        return (
            super().has_object_permission(request, view, obj)
            and obj.author_id == request.user.pk
        )


class IsCommentAuthorOrWorkspaceAdmin(IsWorkspaceMember):
    message = (
        'Only the comment author or a workspace admin '
        'can delete this comment.'
    )

    def has_object_permission(self, request, view, obj):
        membership = _membership_for(
            request.user,
            _workspace_for(obj)
        )

        return bool(
            membership
            and (
                obj.author_id == request.user.pk
                or membership.role == WorkspaceMember.Role.ADMIN
            )
        )


class CanAccessComment(IsWorkspaceMember):
    """Workspace members can read comments; authors can edit;
    authors and workspace admins can delete.
    """

    def has_object_permission(self, request, view, obj):
        membership = _membership_for(
            request.user,
            _workspace_for(obj)
        )

        if membership is None:
            self.message = 'You must be a member of this workspace.'
            return False

        if request.method in SAFE_METHODS:
            return True

        is_author = obj.author_id == request.user.pk

        if request.method == 'DELETE':
            if is_author or membership.role == WorkspaceMember.Role.ADMIN:
                return True

            self.message = (
                'Only the comment author or a workspace admin '
                'can delete this comment.'
            )
            return False

        if is_author:
            return True

        self.message = 'You can only edit your own comments.'
        return False
