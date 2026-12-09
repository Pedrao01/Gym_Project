from rest_framework import serializers

from .models import Plan


class PlanSerializer(serializers.ModelSerializer):

    class Meta:
        model = Plan
        fields = ["id", "kind_plan", "is_active"]


class InnerDataSerializer(serializers.Serializer):
    id = serializers.CharField(required=True, allow_blank=False)


class WebhookPayloadSerializer(serializers.Serializer):
    data = InnerDataSerializer(required=True)
