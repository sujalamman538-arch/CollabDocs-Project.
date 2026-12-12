from rest_framework import serializers

from collabdocs.models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor_username = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = (
            'id',
            'actor',
            'actor_username',
            'action',
            'model_name',
            'object_id',
            'timestamp',
        )
        read_only_fields = fields

    def get_actor_username(self, obj):
        return obj.actor.username if obj.actor else None