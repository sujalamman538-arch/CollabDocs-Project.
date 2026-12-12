from rest_framework import serializers

from collabdocs.models import User, Workspace, WorkspaceMember


class WorkspaceSerializer(serializers.ModelSerializer):
    member_count = serializers.IntegerField(read_only=True)
    owner = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = Workspace
        fields = (
            'id',
            'name',
            'owner',
            'is_active',
            'created_at',
            'member_count',
        )
        read_only_fields = ('id', 'owner', 'created_at', 'member_count')


class WorkspaceMemberCreateSerializer(serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())

    class Meta:
        model = WorkspaceMember
        fields = ('user', 'role')
        validators = []


class WorkspaceMemberUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'username', 'first_name', 'last_name', 'email')


class WorkspaceMemberSerializer(serializers.ModelSerializer):
    user = WorkspaceMemberUserSerializer(read_only=True)

    class Meta:
        model = WorkspaceMember
        fields = ('id', 'user', 'role', 'joined_at')
        read_only_fields = ('id', 'joined_at')
