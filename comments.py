
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from collabdocs.models import Comment, Document, WorkspaceMember


class CommentSerializer(serializers.ModelSerializer):
    document = serializers.PrimaryKeyRelatedField(
        queryset=Document.objects.select_related('workspace'),
    )
    parent = serializers.PrimaryKeyRelatedField(
        queryset=Comment.objects.all(),
        required=False,
        allow_null=True,
    )
    author = serializers.PrimaryKeyRelatedField(read_only=True)
    author_username = serializers.SerializerMethodField()
    author_name = serializers.SerializerMethodField()
    reply_count = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = (
            'id',
            'document',
            'author',
            'author_username',
            'author_name',
            'content',
            'parent',
            'reply_count',
            'created_at',
        )
        read_only_fields = (
            'id',
            'author',
            'author_username',
            'author_name',
            'reply_count',
            'created_at',
        )

    def get_author_username(self, obj):
        return obj.author.username if obj.author else None

    def get_author_name(self, obj):
        if obj.author:
            return obj.author.get_full_name() or obj.author.username
        return 'Unknown user'

    def get_reply_count(self, obj):
        count = getattr(obj, 'reply_count', None)
        if count is None:
            count = obj.replies.count()
        return count

    def validate_document(self, document):
        request = self.context.get('request')

        is_member = (
            request is not None
            and WorkspaceMember.objects.filter(
                workspace_id=document.workspace_id,
                user=request.user,
            ).exists()
        )

        if self.instance is None and not is_member:
            raise PermissionDenied(
                'You must be a member of this workspace to comment.'
            )

        return document

    def validate_content(self, value):
        content = value.strip()

        if not content:
            raise serializers.ValidationError(
                'Comment cannot be empty.'
            )

        if len(content) > 5000:
            raise serializers.ValidationError(
                'Comment cannot be longer than 5000 characters.'
            )

        return content

    def validate(self, attrs):
        instance = self.instance

        if instance is not None:
            if (
                'document' in attrs
                and attrs['document'].pk != instance.document_id
            ):
                raise serializers.ValidationError(
                    {
                        'document': (
                            'A comment cannot be moved to another document.'
                        )
                    }
                )

            if 'parent' in attrs:
                new_parent = attrs['parent']
                new_parent_id = new_parent.pk if new_parent else None

                if new_parent_id != instance.parent_id:
                    raise serializers.ValidationError(
                        {
                            'parent': (
                                'The parent of a comment cannot be changed.'
                            )
                        }
                    )

            document = instance.document

        else:
            document = attrs['document']
            parent = attrs.get('parent')

            if parent is not None and parent.document_id != document.pk:
                raise serializers.ValidationError(
                    {
                        'parent': (
                            'The parent comment must belong to the same document.'
                        )
                    }
                )

        if not document.workspace.is_active:
            raise serializers.ValidationError(
                {
                    'document': (
                        'This workspace is inactive. Comments cannot be '
                        'added or edited in it.'
                    )
                }
            )

        return attrs
