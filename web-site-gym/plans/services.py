import decimal

import decouple
from dateutil.relativedelta import relativedelta
from decouple import config
from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError, transaction
from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from mercadopago.webhook import WebhookSignatureValidator
from requests.exceptions import RequestException

from core.exceptions import IdDoesNotExists, IncorrectToken, MPUnavailable, PaymentAlreadyUsed
from users.models import User

from .models import Payment, Plan
from .plans import PLANS
from .utils import get_sdk


def create_preference(plan_id: str, user: User):
    sdk = get_sdk()
    plan = PLANS.get(plan_id)
    back_url = config("BACK_URL")

    preference_data = {
        "items": [
            {
                "id": str(user.id),
                "title": plan["title"],
                "quantity": 1,
                "currency_id": "BRL",
                "unit_price": plan["unit_price"],
                "description": plan["description"],
                "category_id": plan_id,
            },
        ],
        "back_urls": {
            "success": f"{back_url}/?status=approved",
            "failure": f"{back_url}/?status=failure",
            "pending": f"{back_url}/?status=pending",
        },
        "auto_return": "all",
    }

    result = sdk.preference().create(preference_data)
    payment = result["response"]

    return payment


def get_payment_mercadopago(payment_id: int) -> dict:
    sdk = get_sdk()

    try:
        request = sdk.payment().get(payment_id=payment_id)
    except RequestException as e:
        raise MPUnavailable("MP unavailable") from e
    status = request.get("status")
    if status == 200:
        return request["response"]
    if status == 404:
        raise IdDoesNotExists("id-not-found")
    if status in (401, 403):
        raise IncorrectToken("incorrect-token")
    raise MPUnavailable(f"MP unavailable - status: {status}")


def update_plan(user: User, plan_kind: str):
    with transaction.atomic():
        plan = Plan.objects.get(user=user)
        number_months = PLANS.get(plan_kind).get("number_months")
        plan = update_next_payment(plan, number_months)
        plan.is_active = True
        plan.is_valid = True
        plan.kind_plan = plan_kind
        plan.save(update_fields=["is_active", "is_valid", "kind_plan"])

        return plan


def create_plan(user: User, kind_plan: str) -> Plan:
    number_months = PLANS.get(kind_plan).get("number_months")

    with transaction.atomic():
        plan = Plan.objects.create(user=user, kind_plan=kind_plan)

        new_plan = update_next_payment(plan, number_months)

        return new_plan


def update_next_payment(plan: Plan, plan_months: int):
    today = timezone.localdate()
    plan_date = plan.expected_payment
    if plan_date is None:
        plan_date = today
    elif plan_date <= today:
        plan_date = today

    next_payment = plan_date + relativedelta(months=plan_months)

    plan.expected_payment = next_payment
    plan.save(update_fields=["expected_payment"])

    return plan


def cancel_plan(user: User):
    plan = user.plan
    today_date = timezone.localdate()
    if plan.expected_payment is None:
        return None

    if today_date <= plan.expected_payment:
        with transaction.atomic():
            plan.is_active = False
            plan.save(update_fields=["is_active"])

            return plan


def user_plan_is_active(user: User):
    try:
        plan = Plan.objects.get(user=user)

        if plan.is_active:
            return True

        return False

    except ObjectDoesNotExist:
        return False


def create_payment(user: User, payment_id: str, payment_plan_name: str, payment_value: decimal.Decimal):
    try:
        with transaction.atomic():
            payment_user = Payment.objects.create(
                payment_id=payment_id,
                payment_plan_name=payment_plan_name,
                payment_value=payment_value,
                user=user,
            )

            return payment_user
    except IntegrityError:
        raise PaymentAlreadyUsed("This payment was already used")


def confirm_payment(user: User, payment_id: str, plan_kind: str, payment_value: decimal.Decimal):
    with transaction.atomic():
        create_payment(user, payment_id, plan_kind, payment_value)

        if Plan.objects.filter(user=user).exists():
            plan = update_plan(user, plan_kind)

            return plan

        plan = create_plan(user, plan_kind)

        return plan


def check_validation_webhook(request):
    secret = decouple.config("MERCADOPAGO_WEBHOOK_SECRET")

    WebhookSignatureValidator.validate(
        request.headers.get("x-signature"),
        request.headers.get("x-request-id"),
        request.query_params.get("data.id"),
        secret,
    )


def payments_data_of_month():
    today = timezone.localdate()
    start = today.replace(day=1)
    end = start + relativedelta(months=1)

    stats = Payment.objects.filter(payment_date__gte=start, payment_date__lt=end).aggregate(
        total=Coalesce(Sum("payment_value"), Value(decimal.Decimal("0.00")), output_field=DecimalField()),
        payment_count=Count("id", filter=Q(payment_value__isnull=False)),
        payment_without_value=Count("id", filter=Q(payment_value__isnull=True)),
    )

    total = stats["total"].quantize(decimal.Decimal("0.01"))

    data = {
        "month": today.strftime("%Y-%m"),
        "total": str(total),
        "payment_count": stats["payment_count"],
        "payment_without_value": stats["payment_without_value"],
    }

    return data
