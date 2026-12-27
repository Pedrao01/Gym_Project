from decimal import Decimal
from unittest.mock import patch

import pytest
from django.utils import timezone
from requests.exceptions import RequestException

from core.exceptions import IdDoesNotExists, IncorrectToken, MPUnavailable, PaymentAlreadyUsed
from plans.models import Payment, Plan
from plans.plans import PLANS
from plans.services import (
    cancel_plan,
    confirm_payment,
    create_payment,
    create_plan,
    get_payment_mercadopago,
    payments_data_of_month,
    update_next_payment,
    update_plan,
    user_plan_is_active,
)


def test_plan_create_successful(valid_user, next_payment_data):
    today = timezone.localdate()

    plan = create_plan(user=valid_user, kind_plan="mensal")

    assert plan.is_active is True
    assert plan.is_valid is True
    assert plan.user == valid_user
    assert plan.kind_plan == "mensal"
    assert plan.expected_payment == next_payment_data(today)


def test_update_plan_when_is_not_active(valid_user, inactive_plan, next_payment_data):

    updated_plan = update_plan(user=valid_user, plan_kind="mensal")

    assert updated_plan.user == valid_user
    assert updated_plan.expected_payment == next_payment_data(timezone.localdate())
    assert updated_plan.is_active is True


def test_update_plan_next_payment(valid_plan_but_with_invalid_date, next_payment_data):
    number_months = PLANS[valid_plan_but_with_invalid_date.kind_plan]["number_months"]

    updated_plan = update_next_payment(valid_plan_but_with_invalid_date, number_months)

    assert updated_plan.expected_payment == next_payment_data(timezone.localdate())


def test_update_next_payment_when_plan_is_invalid(valid_user, invalid_plan, next_payment_data):
    data = timezone.localdate()

    updated_plan = update_next_payment(invalid_plan, 1)

    assert updated_plan.expected_payment == next_payment_data(data, 1)


def test_update_next_payment_when_expected_payment_is_None(invalid_plan, next_payment_data):
    invalid_plan.expected_payment = None
    invalid_plan.save()

    plan = update_next_payment(invalid_plan, 1)

    assert plan.expected_payment == next_payment_data(timezone.localdate())


def test_cancel_plan_while_is_valid(valid_user, valid_plan):

    canceled_plan = cancel_plan(valid_user)

    assert canceled_plan.is_active is False
    assert canceled_plan.is_valid is True
    assert canceled_plan.expected_payment == valid_plan.expected_payment


def test_when_expected_payment_already_is_none(valid_user, invalid_plan):
    invalid_plan.expected_payment = None
    invalid_plan.save()

    canceled_plan = cancel_plan(user=valid_user)

    assert canceled_plan is None


def test_return_user_plan_is_active_is_true(valid_user, valid_plan):
    plan_state = user_plan_is_active(valid_user)
    assert plan_state is True


def test_return_user_plan_is_active_is_false(valid_user, inactive_plan):
    plan_state = user_plan_is_active(valid_user)
    assert plan_state is False


def test_user_plan_is_active_when_no_plan(valid_user):
    plan_state = user_plan_is_active(valid_user)
    assert plan_state is False


def test_when_create_payment_OK(valid_user):
    payment: Payment = create_payment(valid_user, "123456", "mensal", Decimal(str(50.00)))

    assert payment.user == valid_user
    assert payment.payment_id == "123456"
    assert payment.payment_plan_name == "mensal"
    assert payment.payment_value == Decimal("50.00")


def test_when_create_payment_raise_integrityError(valid_user, temporary_user_with_payment):
    with pytest.raises(PaymentAlreadyUsed, match="This payment was already used"):
        create_payment(valid_user, "123456", "mensal", Decimal("50.00"))


def test_when_confirm_payment_already_has_plan_just_update(valid_user, inactive_plan, next_payment_data):
    plan: Plan = confirm_payment(valid_user, "123456", "mensal", Decimal("50.00"))

    assert plan.user == valid_user
    assert plan.kind_plan == "mensal"
    assert plan.expected_payment == next_payment_data(timezone.localdate())
    assert plan.is_active is True
    assert plan.is_valid is True


def test_confirm_payment_create_a_plan_when_do_not_have(valid_user, next_payment_data):
    assert Plan.objects.filter(user=valid_user).exists() is False

    plan: Plan = confirm_payment(valid_user, "123456", "mensal", Decimal("50.00"))

    assert Plan.objects.filter(user=valid_user).exists() is True
    assert plan.user == valid_user
    assert plan.kind_plan == "mensal"
    assert plan.expected_payment == next_payment_data(timezone.localdate())
    assert plan.is_valid is True
    assert plan.is_active is True


@patch("plans.services.get_sdk")
def test_get_payment_mercadopago_success(mock_mp_get):
    mock_mp_get.return_value.payment.return_value.get.return_value = {"status": 200, "response": {"id": 123456}}
    assert get_payment_mercadopago(123456) == {"id": 123456}
    mock_mp_get.return_value.payment.return_value.get.assert_called_once_with(payment_id=123456)


@patch("plans.services.get_sdk")
def test_get_payment_mercadopago_raises_RequestException(mock_mp_get):
    mock_mp_get.return_value.payment.return_value.get.side_effect = RequestException("Simulate Error")
    with pytest.raises(MPUnavailable) as e:
        get_payment_mercadopago(123456)

    assert isinstance(e.value.__cause__, RequestException)


@patch("plans.services.get_sdk")
def test_get_payment_mercadopago_raises_IdDoesNotExists(mock_mp_get):
    mock_mp_get.return_value.payment.return_value.get.return_value = {"status": 404, "response": {"id": 123456}}

    with pytest.raises(IdDoesNotExists):
        get_payment_mercadopago(999999)


@pytest.mark.parametrize(
    "mock_mp_return",
    [
        {"status": 401, "response": {"id": 123456}},
        {"status": 403, "response": {"id": 123456}},
    ],
)
@patch("plans.services.get_sdk")
def test_get_payment_mercadopago_raises_IncorrectToken(mock_mp_get, mock_mp_return):
    mock_mp_get.return_value.payment.return_value.get.return_value = mock_mp_return

    with pytest.raises(IncorrectToken):
        get_payment_mercadopago(123456)


@pytest.mark.parametrize("mp_status", [429, 500])
@patch("plans.services.get_sdk")
def test_get_payment_mercadopago_raises_MPUnavailable(mock_mp_get, mp_status):
    mock_mp_get.return_value.payment.return_value.get.return_value = {
        "status": mp_status,
        "response": {"id": 123456},
    }

    with pytest.raises(MPUnavailable) as e:
        get_payment_mercadopago(123456)

    assert str(mp_status) in str(e.value)


def test_payments_data_of_month_returns_body(create_5_payments):
    month = timezone.localdate().strftime("%Y-%m")

    result = payments_data_of_month()

    assert result == {
        "month": month,
        "total": "220.00",
        "payment_count": 3,
        "payment_without_value": 0,
    }


def test_payments_data_of_month_when_at_least_one_payment_value_is_none(
    create_5_payments_and_payment_value_from_one_is_none,
):
    month = timezone.localdate().strftime("%Y-%m")

    result = payments_data_of_month()

    assert result == {
        "month": month,
        "total": "170.00",
        "payment_count": 2,
        "payment_without_value": 1,
    }


def test_when_the_month_is_empty(db):
    month = timezone.localdate().strftime("%Y-%m")

    result = payments_data_of_month()

    assert result == {
        "month": month,
        "total": "0.00",
        "payment_count": 0,
        "payment_without_value": 0,
    }
