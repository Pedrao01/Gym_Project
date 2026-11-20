from django.core.exceptions import ObjectDoesNotExist
from rest_framework.views import APIView, Response, status
from rest_framework.permissions import AllowAny

from core.exceptions import PaymentAlreadyUsed
from mercadopago.webhook import InvalidWebhookSignatureError

from .models import Plan, Payment
from users.models import User
from .services import (
    cancel_plan,
    confirm_payment,
    create_preference,
    get_payment_mercadopago,
    user_plan_is_active,
    check_validation_webhook
)


#  Rota: /gym/plan-payment/
class PlanView(APIView):

    def post(self, request) -> Response:
        user = request.user
        data = request.data

        if user_plan_is_active(user):
            return Response({"error": "❌ Plano já está ativo."}, status=status.HTTP_400_BAD_REQUEST)

        else:
            data = create_preference(data["plan"], user)

            return Response(data, status=status.HTTP_200_OK)


#  Rota: /gym/payments/confirm/
class PaymentConfirmView(APIView):
    def post(self, request) -> Response:
        payment_id: str = request.data.get("payment_id")
        if not payment_id or payment_id is None:
            return Response({"error": "PaymentId no provide"}, status=status.HTTP_400_BAD_REQUEST)

        if not payment_id.isnumeric():
            return Response({"error": "Payment is not a number"})
        payment = get_payment_mercadopago(int(payment_id))

        user = request.user
        payment_user_id = payment["additional_info"]["items"][0]["id"]
        if payment_user_id != str(user.id):
            return Response(
                {"error": "The payment ID is not the same as the user ID"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if payment["status"] == "approved" and Payment.objects.filter(user=user).exists():
            plan = user.plan
            return Response(
                {
                    "plan_name": plan.kind_plan,
                    "expires_at": plan.expected_payment,
                    "is_active": plan.is_active,
                },
                status=status.HTTP_200_OK,
            )
        elif payment["status"] == "pending":
            return Response({"status": "Payment pending"}, status=status.HTTP_202_ACCEPTED)

        elif payment["status"] == "approved" and not Payment.objects.filter(user=user).exists():
            return Response({"status": "Processing payment"}, status=status.HTTP_202_ACCEPTED)

        elif payment["status"] == "rejected":
            return Response({"error": "Rejected payment"}, status=status.HTTP_400_BAD_REQUEST)

        else:
            return Response({"error": "Internal server error"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class WebhookView(APIView):
    permission_classes = [AllowAny]

    def post(self, request) -> Response:

        event_type = request.GET.get("type")

        if event_type != "payment":
            return Response({"error": "type is not payment"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            check_validation_webhook(request)
        except InvalidWebhookSignatureError:
            return Response({"error": "Invalid WebHook Signature"}, status=status.HTTP_400_BAD_REQUEST)

        payment_id = request.GET.get("data.id")
        if not payment_id or payment_id is None:
            return Response({"error", "PaymentId not provide"}, status=status.HTTP_400_BAD_REQUEST)

        payment = get_payment_mercadopago(payment_id)
        if payment is None:
            return Response("", status=status.HTTP_404_NOT_FOUND)

        payment_user_id = payment["additional_info"]["items"][0]["id"]
        if request.data.get("user_id") != payment_user_id:
            return Response(
                {"error": "The payment_id  is not teh same as the user id"},
                status=status.HTTP_400_BAD_REQUEST)

        if payment.get("status") != "approved":
            return Response(
                {"error": "Payment not approved"},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not User.objects.filter(id=payment_user_id).exists():
            return Response({"error": "User doesn't exists"}, status=status.HTTP_400_BAD_REQUEST)

        user = User.objects.get(id=payment_user_id)
        try:
            plan_kind = payment["additional_info"]["items"][0]["category_id"]
            plan = confirm_payment(user, payment_id, plan_kind)

            return Response(
                {
                    "plan_name": plan.kind_plan,
                    "expires_at": plan.expected_payment,
                    "is_active": plan.is_active,
                },
                status=status.HTTP_200_OK,
            )
        except PaymentAlreadyUsed:
            if Plan.objects.filter(user=user).exists():
                plan = user.plan

                return Response(
                    {
                        "code": "payment_already_used",
                        "plan_name": plan.kind_plan,
                        "expires_at": plan.expected_payment,
                        "is_active": plan.is_active,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(
                {
                    "code": "payment_already_used",
                    "error": "This payment already was used",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )


#  Route: /gym/payments/status/
class PlanStatusView(APIView):

    def get(self, request) -> Response:
        user = request.user
        try:
            user_plan = user.plan

            if not user_plan.is_valid:
                return Response(
                    {"msg": "The user plan is invalid"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(
                {
                    "plan_name": user_plan.kind_plan,
                    "expires_at": user_plan.expected_payment,
                    "is_active": user_plan.is_active,
                },
                status=status.HTTP_200_OK,
            )

        except ObjectDoesNotExist:
            return Response({"msg": "User does not have plan"}, status=status.HTTP_400_BAD_REQUEST)


#  Route: /gym/plan/cancel/
class PlanCancelView(APIView):
    def post(self, request) -> Response:
        user = request.user
        plan = cancel_plan(user)

        if plan is None:
            return Response(
                {"error": "Internal server error"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            {
                "plan_name": plan.kind_plan,
                "expires_at": plan.expected_payment,
                "is_active": plan.is_active,
            },
            status=status.HTTP_200_OK,
        )
