import logging
from datetime import date, timedelta

import pytest
from dateutil.relativedelta import relativedelta
from django.utils import timezone

from plans.models import Payment, Plan
from users.models import User


@pytest.fixture
def next_payment_data():
    def _calc(base_date, months=1):
        return base_date + relativedelta(months=months)

    return _calc


@pytest.fixture
def inactive_plan(db, valid_user):
    return Plan.objects.create(
        user=valid_user, kind_plan="mensal", is_active=False, expected_payment=timezone.localdate() - timedelta(days=2)
    )


@pytest.fixture
def invalid_plan(db, valid_user):
    return Plan.objects.create(
        user=valid_user,
        kind_plan="mensal",
        is_valid=False,
        is_active=False,
        expected_payment=timezone.localdate() - timedelta(days=2),
    )


@pytest.fixture
def valid_plan_but_with_invalid_date(db, valid_user):
    return Plan.objects.create(
        user=valid_user,
        kind_plan="mensal",
        expected_payment=date(2026, 5, 13),
    )


@pytest.fixture
def payment_mock_valid(valid_user, valid_plan):
    return {
        "status": "approved",
        "transaction_amount": 50.00,
        "additional_info": {"items": [{"id": str(valid_user.id), "category_id": valid_plan.kind_plan}]},
    }


@pytest.fixture
def five_plans_with_invalid_date(db, create_five_users):
    plans = []

    for i in range(5):
        plan = Plan.objects.create(
            user=create_five_users[i],
            kind_plan="mensal",
            expected_payment=timezone.localdate() - timedelta(days=2),
        )

        plans.append(plan)

    return plans


@pytest.fixture
def valid_payment(db, valid_user):
    Payment.objects.create(
        payment_id="123456",
        payment_plan_name="mensal",
        user=valid_user,
    )


@pytest.fixture
def temporary_user_with_payment(db):
    temporary_user = User.objects.create_user(
        username="temporary_user",
        email="temporary_user@gmail.com",
        password="12345678",
    )
    Payment.objects.create(
        payment_id="123456",
        payment_plan_name="mensal",
        user=temporary_user,
    )

    return temporary_user


@pytest.fixture
def payload_webhook(valid_user):
    return {"user_id": str(valid_user.id), "data": {"id": "123456"}}


@pytest.fixture(autouse=True)
def enable_log_propagation(monkeypatch):
    logger = logging.getLogger("plans")
    monkeypatch.setattr(logger, "propagate", True)


@pytest.fixture
def three_invalid_plans(db, create_five_users):
    plans = []
    days = [5, 1, 9]
    for i in range(0, 3):
        plan = Plan.objects.create(
            user=create_five_users[i],
            kind_plan="mensal",
            expected_payment=timezone.localdate() + timedelta(days=days[i]),
        )
        plans.append(plan)

    return plans


@pytest.fixture
def three_expired_plans_in_the_same_day(db):
    def _calc(days, state):
        users = []
        plans = []

        for i in range(0, 3):
            user = User.objects.create_user(
                username=f"user{i}", email=f"user{i}@gmail.com", phone_number=f"999998{i}", password="12345678"
            )
            users.append(user)

        for user in reversed(users):
            plan = Plan.objects.create(
                user=user,
                kind_plan="mensal",
                expected_payment=timezone.localdate() + timedelta(days=days),
                is_valid=state,
            )
            plans.append(plan)

        return plans

    return _calc


@pytest.fixture
def two_valid_plans_and_two_invalid_plans(db):
    plans = []
    days = 5
    valid = [True, False, False, True]

    for i in range(0, 3):
        user = User.objects.create_user(
            username=f"user{i}", email=f"user{i}@gmail.com", phone_number=f"999998{i}", password="12345678"
        )
        plan = Plan.objects.create(
            user=user,
            kind_plan="mensal",
            expected_payment=timezone.localdate() + timedelta(days=days),
            is_valid=valid[i],
        )
        plans.append(plan)

    return plans


@pytest.fixture
def plan_expiring_7_days_and_plan_expiring_8_days(db):
    plans = []
    days = [7, 8]

    for i in range(0, 2):
        user = User.objects.create_user(
            username=f"user{i}", email=f"user{i}@gmail.com", phone_number=f"999998{i}", password="12345678"
        )
        plan = Plan.objects.create(
            user=user,
            kind_plan="mensal",
            expected_payment=timezone.localdate() + timedelta(days=days[i]),
        )
        plans.append(plan)

    return plans


@pytest.fixture
def plan_expiring_today_and_tomorrow(db):
    plans = []

    for i in range(0, 2):
        user = User.objects.create_user(
            username=f"user{i}", email=f"user{i}@gmail.com", phone_number=f"999998{i}", password="12345678"
        )
        plan = Plan.objects.create(
            user=user,
            kind_plan="mensal",
            expected_payment=timezone.localdate() + timedelta(days=i),
        )
        plans.append(plan)

    return plans


@pytest.fixture
def create_payments(db, create_five_users):
    def _calc(plans):
        payments = []
        plan = plans
        start = timezone.localdate().replace(day=1)
        datas = [
            start,
            start - relativedelta(days=1),
            start + relativedelta(months=1) - relativedelta(days=1),
            start + relativedelta(months=1),
            start + relativedelta(days=5),
        ]
        for i in range(0, 5):
            payment = Payment.objects.create(
                payment_id=f"12345{i}",
                payment_plan_name=plan[i][0],
                payment_value=plan[i][1],
                user=create_five_users[i],
            )
            payment.payment_date = datas[i]
            payment.save()

            payments.append(payment)

        return payments

    return _calc


@pytest.fixture
def create_5_payments(create_payments):
    result = create_payments(
        [
            ("trimestral", "120.00"),
            ("mensal", "50.00"),
            ("mensal", "50.00"),
            ("trimestral", "120.00"),
            ("mensal", "50.00"),
        ]
    )

    return result


@pytest.fixture
def create_5_payments_and_payment_value_from_one_is_none(db, create_payments):
    result = create_payments(
        [
            ("trimestral", "120.00"),
            ("mensal", "50.00"),
            ("mensal", None),
            ("trimestral", "120.00"),
            ("mensal", "50.00"),
        ]
    )

    return result


@pytest.fixture
def create_3_payments(db, create_five_users):
    def _calc(days):
        payments = []
        start = timezone.localdate().replace(day=1)

        for i in range(0, 3):
            payment = Payment.objects.create(
                payment_id=f"12345{i}",
                payment_plan_name="mensal",
                payment_value="50.00",
                user=create_five_users[i],
            )
            payment.payment_date = start + relativedelta(days=days[i])
            payment.save()
            payments.append(payment)
        return payments

    return _calc


@pytest.fixture
def create_12_payments(db):
    payments = []

    for i in range(0, 12):
        user = User.objects.create_user(
            username=f"user{i}",
            email=f"user{i}@gmail.com",
            phone_number=f"9999998{i}",
            password="123456",
        )
        payment = Payment.objects.create(
            payment_id=f"12345{i}", payment_plan_name="mensal", payment_value="50.00", user=user
        )
        payment.payment_date = timezone.localdate().replace(day=1)
        payment.save()
        payments.append(payment)

    return payments


@pytest.fixture
def create_payment(db, create_five_users):
    def _calc(payment_value):
        payment = Payment.objects.create(
            payment_id="123456", payment_plan_name="mensal", payment_value=payment_value, user=create_five_users[0]
        )
        return payment

    return _calc


@pytest.fixture
def expired_plans(db, five_plans_with_invalid_date):
    def _calc(days: list):

        for i, plan in enumerate(five_plans_with_invalid_date):
            plan.expected_payment = timezone.localdate() - timedelta(days=days[i])
            plan.is_active = False
            plan.is_valid = False
            plan.save()

        return five_plans_with_invalid_date

    return _calc
