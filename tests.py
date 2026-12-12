from django.db import IntegrityError, transaction
from django.contrib import admin
from django.test import RequestFactory
from django.test import TestCase
from django.urls import reverse
from unittest.mock import patch
from rest_framework import status
from rest_framework.test import APITestCase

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
from collabdocs.admin import DocumentAdmin
from collabdocs.serializers.documents import (
    CommentSerializer,
    DocumentSerializer,
    TagSerializer,
)


class ModelAndSerializerTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username='owner',
            email='owner@example.com',
            phone='1111111111',
            password='Strong-pass-123',
        )
        self.workspace = Workspace.objects.create(
            name='Engineering',
            owner=self.owner,
        )
        WorkspaceMember.objects.create(
            workspace=self.workspace,
            user=self.owner,
            role=WorkspaceMember.Role.ADMIN,
        )
        self.document = Document.objects.create(
            title='Architecture',
            content='Initial content',
            workspace=self.workspace,
            created_by=self.owner,
            status=Document.Status.DRAFT,
        )

    def test_eight_models_have_uuid_primary_keys_and_text_choices(self):
        model_classes = (
            User,
            Workspace,
            WorkspaceMember,
            Document,
            DocumentVersion,
            Comment,
            Tag,
            AuditLog,
        )
        for model in model_classes:
            pk = model._meta.pk
            self.assertTrue(pk.primary_key)
            self.assertIn(pk.get_internal_type(), ('UUIDField',))

        self.assertEqual(
            set(WorkspaceMember.Role.values),
            {'admin', 'editor', 'viewer'},
        )
        self.assertEqual(
            set(Document.Status.values),
            {'draft', 'published', 'archived'},
        )

    def test_document_version_is_integral_and_unique(self):
        self.assertEqual(self.document.version_counter, 1)
        self.assertEqual(self.document.versions.count(), 1)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                DocumentVersion.objects.create(
                    document=self.document,
                    content='Duplicate',
                    version_number=1,
                    saved_by=self.owner,
                )

    def test_document_save_updates_counter_and_version_in_one_transaction(self):
        self.document.content = 'Updated content'
        self.document.save()

        self.document.refresh_from_db()
        self.assertEqual(self.document.version_counter, 2)
        self.assertEqual(
            set(self.document.versions.values_list('version_number', flat=True)),
            {1, 2},
        )

    def test_document_version_numbers_remain_sequential(self):
        for content in ('Second', 'Third'):
            self.document.content = content
            self.document.save()

        self.assertEqual(
            list(
                self.document.versions.order_by('version_number').values_list(
                    'version_number',
                    flat=True,
                )
            ),
            [1, 2, 3],
        )

    def test_document_admin_update_attributes_version_to_admin_user(self):
        request = RequestFactory().post('/admin/collabdocs/document/')
        request.user = self.owner
        document_admin = DocumentAdmin(Document, admin.site)
        document = Document.objects.get(pk=self.document.pk)
        document.content = 'Changed by admin'

        document_admin.save_model(request, document, form=None, change=True)

        latest_version = document.versions.order_by('-version_number').first()
        self.assertEqual(latest_version.saved_by, self.owner)
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='Document',
                object_id=str(document.pk),
                action='updated',
                actor=self.owner,
            ).count(),
            1,
        )

    def test_serializer_method_fields_are_meaningful(self):
        comment = Comment.objects.create(
            document=self.document,
            author=self.owner,
            content='Useful comment',
        )
        tag = Tag.objects.create(name='backend')
        tag.documents.add(self.document)

        document_data = DocumentSerializer(self.document).data
        comment_data = CommentSerializer(comment).data
        tag_data = TagSerializer(tag).data

        self.assertTrue(document_data['is_published'] is False)
        self.assertEqual(document_data['tag_count'], 1)
        self.assertEqual(comment_data['reply_count'], 0)
        self.assertEqual(comment_data['author_name'], 'owner')
        self.assertEqual(tag_data['document_count'], 1)


class ApiAuditTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username='owner',
            email='owner@example.com',
            phone='1111111111',
            password='Strong-pass-123',
        )
        self.member = User.objects.create_user(
            username='member',
            email='member@example.com',
            phone='2222222222',
            password='Strong-pass-123',
        )
        self.workspace = Workspace.objects.create(
            name='Team',
            owner=self.owner,
        )
        WorkspaceMember.objects.create(
            workspace=self.workspace,
            user=self.owner,
            role=WorkspaceMember.Role.ADMIN,
        )
        self.member_membership = WorkspaceMember.objects.create(
            workspace=self.workspace,
            user=self.member,
            role=WorkspaceMember.Role.VIEWER,
        )
        self.document = Document.objects.create(
            title='Launch Plan',
            content='Initial',
            workspace=self.workspace,
            created_by=self.owner,
            status=Document.Status.DRAFT,
        )
        self.client.force_authenticate(self.owner)

    def test_middleware_and_document_delete_audit(self):
        response = self.client.get(
            reverse('document-detail', kwargs={'id': self.document.id})
        )
        self.assertIn('X-Request-ID', response)

        document_id = str(self.document.id)
        response = self.client.delete(
            reverse('document-detail', kwargs={'id': self.document.id})
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(
            AuditLog.objects.filter(
                action='document_deleted',
                model_name='Document',
                object_id=document_id,
                actor=self.owner,
            ).count(),
            1,
        )

    def test_comment_create_edit_delete_audit(self):
        url = reverse('document-comments', kwargs={'id': self.document.id})
        response = self.client.post(url, {'content': 'Ship this'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        comment = Comment.objects.get(pk=response.data['id'])

        detail_url = reverse('comment-detail', kwargs={'id': comment.id})
        response = self.client.patch(detail_url, {'content': 'Edited'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        response = self.client.delete(detail_url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        actions = set(
            AuditLog.objects.filter(model_name='Comment').values_list(
                'action',
                flat=True,
            )
        )
        self.assertIn('comment_created', actions)
        self.assertIn('comment_updated', actions)
        self.assertIn('comment_deleted', actions)
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='Comment',
                object_id=str(comment.id),
                action='comment_deleted',
                actor=self.owner,
            ).count(),
            1,
        )

    def test_tag_create_rename_delete_audit(self):
        create_url = reverse('tag-list')
        response = self.client.post(
            create_url,
            {
                'name': 'Research',
                'documents': [str(self.document.id)],
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        tag = Tag.objects.get(pk=response.data['id'])

        detail_url = reverse('tag-detail', kwargs={'id': tag.id})
        response = self.client.patch(detail_url, {'name': 'Planning'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        response = self.client.delete(detail_url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        actions = set(AuditLog.objects.filter(model_name='Tag').values_list('action', flat=True))
        self.assertIn('tag_created', actions)
        self.assertIn('tag_renamed', actions)
        self.assertIn('tag_deleted', actions)
        for action in ('tag_created', 'tag_renamed', 'tag_deleted'):
            self.assertEqual(
                AuditLog.objects.filter(
                    model_name='Tag',
                    action=action,
                    actor=self.owner,
                ).count(),
                1,
            )

    def test_workspace_membership_role_change_and_removal_audit(self):
        url = reverse('workspace-members', kwargs={'id': self.workspace.id})
        response = self.client.patch(
            url,
            {'user': str(self.member.id), 'role': WorkspaceMember.Role.EDITOR},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.member_membership.refresh_from_db()
        self.assertEqual(self.member_membership.role, WorkspaceMember.Role.EDITOR)

        response = self.client.delete(
            url,
            {'user': str(self.member.id)},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        actions = set(
            AuditLog.objects.filter(model_name='WorkspaceMember').values_list(
                'action',
                flat=True,
            )
        )
        self.assertIn('workspace_member_role_changed', actions)
        self.assertIn('workspace_member_removed', actions)
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='WorkspaceMember',
                action='workspace_member_role_changed',
                actor=self.owner,
            ).count(),
            1,
        )
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='WorkspaceMember',
                action='workspace_member_removed',
                actor=self.owner,
            ).count(),
            1,
        )

    def test_duplicate_membership_returns_conflict_without_duplicate_audit(self):
        url = reverse('workspace-members', kwargs={'id': self.workspace.id})
        before = AuditLog.objects.filter(
            model_name='WorkspaceMember',
            action='workspace_member_added',
        ).count()

        response = self.client.post(
            url,
            {'user': str(self.member.id), 'role': WorkspaceMember.Role.VIEWER},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(
            WorkspaceMember.objects.filter(
                workspace=self.workspace,
                user=self.member,
            ).count(),
            1,
        )
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='WorkspaceMember',
                action='workspace_member_added',
            ).count(),
            before,
        )

    def test_workspace_document_and_membership_audits_use_request_actor_once(self):
        response = self.client.post(
            reverse('workspace-list'),
            {'name': 'New workspace'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        workspace_id = response.data['id']
        workspace = Workspace.objects.get(pk=workspace_id)
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='Workspace',
                object_id=workspace_id,
                action='workspace_created',
                actor=self.owner,
            ).count(),
            1,
        )
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='WorkspaceMember',
                object_id=str(
                    WorkspaceMember.objects.get(
                        workspace=workspace,
                        user=self.owner,
                    ).id
                ),
                action='workspace_member_added',
                actor=self.owner,
            ).count(),
            1,
        )

        response = self.client.post(
            reverse('document-list'),
            {
                'title': 'New document',
                'content': 'Created in request',
                'workspace': workspace_id,
                'status': Document.Status.DRAFT,
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        document_id = response.data['id']
        document = Document.objects.get(pk=document_id)
        self.assertEqual(
            document.versions.get().saved_by,
            self.owner,
        )
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='Document',
                object_id=document_id,
                action='created',
                actor=self.owner,
            ).count(),
            1,
        )

        response = self.client.post(
            reverse('workspace-members', kwargs={'id': workspace_id}),
            {'user': str(self.member.id), 'role': WorkspaceMember.Role.VIEWER},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='WorkspaceMember',
                object_id=response.data['id'],
                action='workspace_member_added',
                actor=self.owner,
            ).count(),
            1,
        )

    def test_tags_are_isolated_and_shared_tag_edits_require_all_workspace_roles(self):
        tag_response = self.client.post(
            reverse('tag-list'),
            {'name': 'Shared', 'documents': [str(self.document.id)]},
            format='json',
        )
        self.assertEqual(tag_response.status_code, status.HTTP_201_CREATED)
        tag_id = tag_response.data['id']
        tag = Tag.objects.get(pk=tag_id)

        outsider = User.objects.create_user(
            username='outsider',
            email='outsider@example.com',
            phone='3333333333',
            password='Strong-pass-123',
        )
        other_workspace = Workspace.objects.create(
            name='Other team',
            owner=outsider,
        )
        WorkspaceMember.objects.create(
            workspace=other_workspace,
            user=outsider,
            role=WorkspaceMember.Role.ADMIN,
        )
        WorkspaceMember.objects.create(
            workspace=other_workspace,
            user=self.owner,
            role=WorkspaceMember.Role.VIEWER,
        )
        other_document = Document.objects.create(
            title='Other document',
            content='Private',
            workspace=other_workspace,
            created_by=outsider,
            status=Document.Status.DRAFT,
        )
        tag.documents.add(other_document)

        self.client.force_authenticate(outsider)
        response = self.client.get(reverse('tag-list'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([item['id'] for item in response.data], [str(tag.id)])

        self.client.force_authenticate(self.owner)
        detail_url = reverse('tag-detail', kwargs={'id': tag_id})
        response = self.client.patch(detail_url, {'name': 'Changed'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        WorkspaceMember.objects.filter(
            workspace=other_workspace,
            user=self.owner,
        ).update(role=WorkspaceMember.Role.EDITOR)
        response = self.client.patch(detail_url, {'name': 'Changed'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='Tag',
                action='tag_renamed',
                actor=self.owner,
            ).count(),
            1,
        )

        self.client.force_authenticate(User.objects.create_user(
            username='no-access',
            email='no-access@example.com',
            phone='4444444444',
            password='Strong-pass-123',
        ))
        response = self.client.get(reverse('tag-list'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, [])

    def test_comment_author_admin_and_member_permissions(self):
        comment = Comment.objects.create(
            document=self.document,
            author=self.member,
            content='Member note',
        )
        detail_url = reverse('comment-detail', kwargs={'id': comment.id})

        self.client.force_authenticate(self.owner)
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        response = self.client.patch(detail_url, {'content': 'Owner edit'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        response = self.client.delete(detail_url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        own_comment = Comment.objects.create(
            document=self.document,
            author=self.member,
            content='Own note',
        )
        own_url = reverse('comment-detail', kwargs={'id': own_comment.id})
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.get(own_url).status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.patch(
                own_url,
                {'content': 'Updated own note'},
                format='json',
            ).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(self.client.delete(own_url).status_code, status.HTTP_204_NO_CONTENT)

        outsider = User.objects.create_user(
            username='comment-outsider',
            email='comment-outsider@example.com',
            phone='5555555555',
            password='Strong-pass-123',
        )
        self.client.force_authenticate(outsider)
        self.assertEqual(
            self.client.get(detail_url).status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_comment_create_and_update_audits_use_request_actor_once(self):
        url = reverse('document-comments', kwargs={'id': self.document.id})
        response = self.client.post(url, {'content': 'Owner note'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        comment_id = response.data['id']
        detail_url = reverse('comment-detail', kwargs={'id': comment_id})
        self.client.patch(detail_url, {'content': 'Edited by owner'}, format='json')

        for action in ('comment_created', 'comment_updated'):
            logs = AuditLog.objects.filter(
                model_name='Comment',
                object_id=comment_id,
                action=action,
            )
            self.assertEqual(logs.count(), 1)
            self.assertEqual(logs.get().actor, self.owner)

    def test_document_version_saves_actual_updating_user(self):
        self.member_membership.role = WorkspaceMember.Role.EDITOR
        self.member_membership.save(update_fields=['role'])
        self.client.force_authenticate(self.member)

        detail_url = reverse('document-detail', kwargs={'id': self.document.id})
        for content in ('Edited by member', 'Edited again by member'):
            response = self.client.patch(
                detail_url,
                {'content': content},
                format='json',
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK)

        versions = list(
            self.document.versions.order_by('version_number').values_list(
                'version_number',
                'saved_by_id',
            )
        )
        self.assertEqual([number for number, _ in versions], [1, 2, 3])
        self.assertEqual(versions[0][1], self.owner.id)
        self.assertEqual(versions[1][1], self.member.id)
        self.assertEqual(versions[2][1], self.member.id)
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='Document',
                object_id=str(self.document.id),
                action='updated',
                actor=self.member,
            ).count(),
            2,
        )

    def test_document_update_rolls_back_document_version_and_audit(self):
        detail_url = reverse('document-detail', kwargs={'id': self.document.id})
        initial_content = self.document.content
        initial_version_count = self.document.versions.count()
        initial_audit_count = AuditLog.objects.filter(
            model_name='Document',
            object_id=str(self.document.id),
            action='updated',
        ).count()

        with patch(
            'collabdocs.models.DocumentVersion.objects.create',
            side_effect=IntegrityError('simulated version write failure'),
        ):
            response = self.client.patch(
                detail_url,
                {'content': 'Must roll back'},
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.document.refresh_from_db()
        self.assertEqual(self.document.content, initial_content)
        self.assertEqual(self.document.version_counter, 1)
        self.assertEqual(self.document.versions.count(), initial_version_count)
        self.assertEqual(
            AuditLog.objects.filter(
                model_name='Document',
                object_id=str(self.document.id),
                action='updated',
            ).count(),
            initial_audit_count,
        )

    def test_stats_summary_and_search_queries(self):
        Comment.objects.create(
            document=self.document,
            author=self.owner,
            content='Visible comment',
        )
        stats = self.client.get(
            reverse('document-stats', kwargs={'id': self.document.id})
        )
        self.assertEqual(stats.status_code, status.HTTP_200_OK)
        self.assertEqual(stats.data['comment_count'], 1)

        summary = self.client.get(
            reverse('workspace-summary', kwargs={'id': self.workspace.id})
        )
        self.assertEqual(summary.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(summary.data['document_count'], 1)

        search = self.client.get(
            reverse('document-list'),
            {'search': 'launch'},
        )
        self.assertEqual(search.status_code, status.HTTP_200_OK)
