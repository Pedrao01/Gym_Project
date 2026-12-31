from rest_framework import serializers

from users.models import User

from .models import Payment, Plan


class PlanSerializer(serializers.ModelSerializer):

    class Meta:
        model = Plan
        fields = ["id", "kind_plan", "is_active"]


class InnerDataSerializer(serializers.Serializer):
    id = serializers.CharField(required=True, allow_blank=False)


class WebhookPayloadSerializer(serializers.Serializer):
    data = InnerDataSerializer(required=True)


class UserBaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "phone_number", "email"]


class ExpiringPlansSerializer(serializers.ModelSerializer):
    user = UserBaseSerializer(read_only=True)

    class Meta:
        model = Plan
        fields = ["id", "kind_plan", "is_active", "expected_payment", "user"]


class DaysSerializer(serializers.Serializer):
    days = serializers.IntegerField(default=7)

    def validate_days(self, value):
        if 0 < value <= 10:
            return value

        raise serializers.ValidationError("days outside the range")


class KindPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plan
        fields = ["kind_plan"]


class UserToPaginator(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username"]


class PaginatorRecentPaymentsSerializer(serializers.ModelSerializer):
    user = UserToPaginator(read_only=True)

    class Meta:
        model = Payment
        fields = ["id", "payment_id", "payment_plan_name", "payment_value", "payment_date", "user"]


class ExpiredPlansSerializer(serializers.ModelSerializer):
    user = UserBaseSerializer(read_only=True)

    class Meta:
        model = Plan
        fields = ["id", "kind_plan", "expected_payment", "user"]
