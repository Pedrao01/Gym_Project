import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ObjectDoesNotExist
from django.utils import timezone
from mercadopago.webhook import InvalidWebhookSignatureError
from rest_framework import generics
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.views import APIView, Response, status

from core.exceptions import IdDoesNotExists, MercadoPagoError, PaymentAlreadyUsed
from users.models import User

from .models import Payment, Plan
from .plans import PLANS
from .serializers import (
    DaysSerializer,
    ExpiredPlansSerializer,
    ExpiringPlansSerializer,
    KindPlanSerializer,
    PaginatorRecentPaymentsSerializer,
    WebhookPayloadSerializer,
)
from .services import (
    cancel_plan,
    check_validation_webhook,
    confirm_payment,
    create_preference,
    get_payment_mercadopago,
    payments_data_of_month,
    user_plan_is_active,
)

logger = logging.getLogger(__name__)


#  Rota: /gym/plan-payment/
class PlanView(APIView):

    def post(self, request) -> Response:
        user = request.user
        data = KindPlanSerializer(data=request.data)

        if user_plan_is_active(user):
            return Response({"error": "❌ Plano já está ativo."}, status=status.HTTP_400_BAD_REQUEST)

        if not data.is_valid():
            return Response({"error": "invalid field kind_plan"}, status.HTTP_400_BAD_REQUEST)

        data = create_preference(data.validated_data["kind_plan"], user)

        return Response(data, status=status.HTTP_200_OK)


#  Rota: /gym/payments/confirm/
class PaymentConfirmView(APIView):
    def post(self, request) -> Response:

        payment_id: str = request.data.get("payment_id")
        user = request.user
        if not payment_id or payment_id is None:
            return Response({"error": "PaymentId no provide"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            payment_id: int = int(payment_id)
            if payment_id < 0:
                raise ValueError
        except (ValueError, TypeError):
            return Response({"error": "Invalid payment id"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            payment = get_payment_mercadopago(payment_id)
        except IdDoesNotExists:
            logger.warning(
                "Payment error: payment_id=%s motive=%s",
                payment_id,
                "id does not exists",
            )
            return Response(
                {"error": "Payment ID not found", "code": "not_payment"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except MercadoPagoError as e:
            logger.error(
                "Confirm Payment Error: user_id=%s payment_id=%s motive=%s",
                user.id,
                payment_id,
                str(e),
            )
            return Response(
                {"error": "MP Internal Error", "code": "internal_error"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        try:
            payment_user_id = payment["additional_info"]["items"][0]["id"]
        except (KeyError, IndexError, TypeError):
            logger.info(
                "It is not from your app: payment_id=%s user_id=%s",
                payment_id,
                user.id,
            )
            return Response(
                {"error": "Not is from your app", "code": "not_my_app"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if payment_user_id != str(user.id):
            logger.warning(
                "Payment of another user: payment_id=%s user_id=%s",
                payment_id,
                user.id,
            )
            return Response(
                {"error": "The payment ID is not the same as the user ID", "code": "not_your_payment"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        exist_payment = Payment.objects.filter(payment_id=payment_id).exists()

        if payment["status"] == "approved" and exist_payment:
            plan = user.plan
            return Response(
                {
                    "plan_name": plan.kind_plan,
                    "expires_at": plan.expected_payment,
                    "is_active": plan.is_active,
                },
                status=status.HTTP_200_OK,
            )
        if payment["status"] == "pending":
            return Response({"status": "Payment pending", "code": "payment_pending"}, status=status.HTTP_202_ACCEPTED)

        if payment["status"] == "approved" and not exist_payment:
            return Response(
                {"status": "Processing payment", "code": "payment_processing"}, status=status.HTTP_202_ACCEPTED
            )

        if payment["status"] == "in_process":
            return Response(
                {"status": "Payment in process", "code": "payment_pending"}, status=status.HTTP_202_ACCEPTED
            )

        if payment["status"] == "rejected":
            return Response(
                {"error": "Rejected payment", "code": "payment_rejected"}, status=status.HTTP_400_BAD_REQUEST
            )

        if payment["status"] == "cancelled":
            return Response(
                {"error": "Payment cancelled", "code": "payment_cancelled"}, status=status.HTTP_400_BAD_REQUEST
            )

        logger.error(
            "Unexpected error: payment_id=%s status=%s user_id=%s",
            payment_id,
            payment["status"],
            user.id,
        )
        return Response({"error": "Internal server error"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class WebhookView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = []
    authentication_classes = []

    def post(self, request) -> Response:

        event_type = request.query_params.get("type")

        if event_type != "payment":
            return Response({"error": "type is not payment"}, status=status.HTTP_400_BAD_REQUEST)

        serializer = WebhookPayloadSerializer(data=request.data)

        if not serializer.is_valid():
            logger.warning(
                "webhook ignored: motive=%s",
                "payment_not_provide",
            )
            return Response({"error": "Invalid request"}, status=status.HTTP_200_OK)

        payment_id_body = serializer.validated_data["data"]["id"]
        payment_id = request.query_params.get("data.id")

        if payment_id != payment_id_body:
            return Response({"error": "Invalid request - payments different"}, status=status.HTTP_200_OK)

        try:
            check_validation_webhook(request)
        except InvalidWebhookSignatureError:
            logger.warning(
                "webhook ignored: x-request-id=%s id=%s",
                request.headers.get("x-request-id"),
                payment_id,
            )
            return Response({"error": "Invalid WebHook Signature"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            result_payment = get_payment_mercadopago(payment_id)

        except IdDoesNotExists:
            logger.warning(
                "webhook ignored: payment_id=%s motive=%s",
                payment_id,
                "id does not exists",
            )
            return Response({"error": "payment not found"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        except MercadoPagoError as e:
            logger.error(
                "error: payment_id=%s motive=%s",
                payment_id,
                str(e),
            )
            return Response({}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        if result_payment.get("status") != "approved":
            logger.info(
                "webhook ignored: payment_id=%s motive=%s status=%s",
                payment_id,
                "payment_not_approved",
                result_payment.get("status"),
            )
            return Response({"error": "payment not approved"}, status=status.HTTP_200_OK)

        try:
            payment_user_id = result_payment["additional_info"]["items"][0]["id"]
            plan_kind = result_payment["additional_info"]["items"][0]["category_id"]
        except (KeyError, IndexError, TypeError):
            logger.warning(
                "webhook ignored: payment_id=%s motive=%s",
                payment_id,
                "not_from_app",
            )
            return Response({"error": "payment is not provide from app"}, status=status.HTTP_200_OK)

        if plan_kind not in PLANS.keys():
            logger.error("Error: payment_id=%s user_id=%s motive=%s", payment_id, payment_user_id, "invalid-kind-plan")

            return Response({}, status.HTTP_200_OK)

        payment_value = result_payment.get("transaction_amount")

        if payment_value is not None:
            try:
                payment_value = Decimal(str(payment_value))

                if not payment_value.is_finite() or payment_value < 0:
                    raise ValueError

                if payment_value != Decimal(str(PLANS[plan_kind]["unit_price"])):
                    logger.error(
                        "MP Error: payment_id=%s value=%s motive=%s",
                        payment_id,
                        payment_value,
                        "unexpected-payment-value",
                    )

            except (InvalidOperation, TypeError, ValueError):
                logger.error(
                    "MP Error: payment_id=%s value=%s motive=%s",
                    payment_id,
                    payment_value,
                    "Invalid-payment-amount-in-response-MP",
                )
                payment_value = None
        else:
            logger.error("MP Error: payment_id=%s value=%s motive=%s", payment_id, payment_value, "Payment-is-None")
        try:
            user = User.objects.get(id=payment_user_id)
        except (ObjectDoesNotExist, ValueError):
            logger.error(
                "error: payment_id=%s motive=%s",
                payment_id,
                "user_not_found",
            )
            return Response({"error": "User doesn't exists"}, status=status.HTTP_200_OK)

        try:
            plan: Plan = confirm_payment(user, str(payment_id), plan_kind, payment_value)

            logger.info(
                "webhook success: payment_id=%s user_id=%s plan_status=%s",
                payment_id,
                user.id,
                plan.is_active,
            )

            return Response(
                {"code": "plan_activated"},
                status=status.HTTP_201_CREATED,
            )

        except PaymentAlreadyUsed:
            logger.info(
                "webhook ignored: payment_id=%s motive=%s",
                payment_id,
                "payment_already_used",
            )
            return Response(
                {
                    "code": "payment_already_used",
                    "error": "This payment already was used",
                },
                status=status.HTTP_200_OK,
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


class ExpiringPlansView(generics.ListAPIView):
    permission_classes = [IsAdminUser]
    serializer_class = ExpiringPlansSerializer
    pagination_class = None

    def get_queryset(self):
        request = self.request.query_params
        serializer_days = DaysSerializer(data=request)
        serializer_days.is_valid(raise_exception=True)
        today = timezone.localdate()
        limit = today + timedelta(days=serializer_days.validated_data["days"])
        queryset = (
            Plan.objects.filter(
                is_valid=True,
                expected_payment__range=(today, limit),
            )
            .select_related("user")
            .order_by("expected_payment", "user__id")
        )

        return queryset


class ExpiredPlansView(generics.ListAPIView):
    permission_classes = [IsAdminUser]
    serializer_class = ExpiredPlansSerializer
    pagination_class = None

    def get_queryset(self):
        query_params = self.request.query_params
        serializer_days = DaysSerializer(data=query_params)
        serializer_days.is_valid(raise_exception=True)
        today = timezone.localdate()
        limit = today - timedelta(days=serializer_days.validated_data["days"])
        queryset = (
            Plan.objects.filter(is_valid=False, expected_payment__range=(limit, today))
            .select_related("user")
            .order_by("-expected_payment", "-user__id")
        )

        return queryset


class MonthlyPaymentsSummaryView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        result = payments_data_of_month()

        return Response(result, status.HTTP_200_OK)


class RecentPaymentsView(generics.ListAPIView):
    permission_classes = [IsAdminUser]
    serializer_class = PaginatorRecentPaymentsSerializer

    def get_queryset(self):
        query_set = Payment.objects.all().select_related("user").order_by("-payment_date", "-id")

        return query_set
