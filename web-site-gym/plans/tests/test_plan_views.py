import decimal
import hashlib
import hmac
import logging
from datetime import timedelta
from operator import attrgetter
from unittest.mock import patch

import pytest
from dateutil.relativedelta import relativedelta
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from core.exceptions import IdDoesNotExists, IncorrectToken, MPUnavailable
from plans.models import Payment, Plan
from plans.tasks import check_expired_plans


class TestPaymentPlan:

    url = reverse("plan-payment")

    def test_return_400_if_plan_is_active(self, authenticated_client, valid_user, valid_plan):
        response = authenticated_client.post(self.url, {}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "❌ Plano já está ativo."}

    @pytest.mark.parametrize(
        "plan_kind_invalid", [{"kind_plan": "plan_not_existing"}, {"plan": "mensal"}, {"kind_plan": ["mensal"]}]
    )
    @patch("plans.views.create_preference")
    def test_when_kind_plans_is_invalid(self, mock_preference, authenticated_client, valid_user, plan_kind_invalid):
        response = authenticated_client.post(self.url, plan_kind_invalid, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "invalid field kind_plan"}
        mock_preference.assert_not_called()

    @pytest.mark.parametrize("plan_kind", ["mensal", "trimestral"])
    @patch("plans.views.create_preference")
    def test_return_200_OK_and_preference_created(self, mock_preference, authenticated_client, valid_user, plan_kind):
        mock_preference.return_value = {"init_point": "https://mercadopago.com.br"}

        response = authenticated_client.post(self.url, {"kind_plan": plan_kind}, format="json")

        mock_preference.assert_called_once_with(plan_kind, valid_user)
        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"init_point": "https://mercadopago.com.br"}


class TestPaymentConfirm:

    url = reverse("payment-confirm")

    def test_return_400_when_no_payment_id(self, authenticated_client):
        response = authenticated_client.post(self.url, {}, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "PaymentId no provide"}

    @pytest.mark.parametrize("invalid_payment_id", ["-3", "abc"])
    def test_converts_payment_id_and_throws_ValueError_TypeError(self, invalid_payment_id, authenticated_client):
        response = authenticated_client.post(self.url, {"payment_id": invalid_payment_id}, format="json")

        assert response.data == {"error": "Invalid payment id"}
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @patch("plans.views.get_payment_mercadopago", side_effect=IdDoesNotExists)
    def test_get_payment_mercadopago_throws_IdDoesNotExists(self, mock_mp, authenticated_client, caplog):
        with caplog.at_level(logging.WARNING, logger="plans"):
            response = authenticated_client.post(self.url, {"payment_id": "1234"}, format="json")

        assert "Payment error: payment_id=1234 motive=id does not exists" in caplog.text
        assert response.data == {"error": "Payment ID not found", "code": "not_payment"}
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.parametrize("exc", [IncorrectToken("incorrect-token"), MPUnavailable("MP unavailable - status: 500")])
    def test_get_payment_mercadopago_throws_MercadoPagoError(self, exc, authenticated_client, valid_user, caplog):
        with (
            patch("plans.views.get_payment_mercadopago", side_effect=exc) as mock_mp,
            caplog.at_level(logging.WARNING, logger="plans"),
        ):
            response = authenticated_client.post(self.url, {"payment_id": "1234"}, format="json")

        assert f"Confirm Payment Error: user_id={valid_user.id} payment_id=1234 motive={str(exc)}" in caplog.text
        assert response.data == {"error": "MP Internal Error", "code": "internal_error"}
        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        mock_mp.assert_called_once_with(1234)

    @pytest.mark.parametrize(
        "invalid_data",
        [
            {"status": "approved", "additional_info": {"id": "123"}},
            {"status": "approved", "additional_info": {"items": ""}},
            {"status": "approved", "additional_info": "not_dict_TypeError"},
        ],
    )
    @patch("plans.views.get_payment_mercadopago")
    def test_try_access_payment_user_id_throws_KeyError_IndexError_TypeError(
        self, mock_mp, invalid_data, authenticated_client
    ):
        mock_mp.return_value = invalid_data

        response = authenticated_client.post(self.url, {"payment_id": "1234"}, format="json")

        assert response.data == {"error": "Not is from your app", "code": "not_my_app"}
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @patch("plans.views.get_payment_mercadopago")
    def test_return_400_when_payment_user_differs_from_authenticated_user(
        self, mock_mp, authenticated_client, valid_user, caplog
    ):
        mock_mp.return_value = {"additional_info": {"items": [{"id": "99999"}]}}

        with caplog.at_level(logging.WARNING, logger="plans"):
            response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert f"Payment of another user: payment_id=123456 user_id={valid_user.id}" in caplog.text
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "The payment ID is not the same as the user ID", "code": "not_your_payment"}

    @patch("plans.views.get_payment_mercadopago")
    def test_return_OK_and_plan_when_payment_approved_and_payment_exists(
        self, mock_mp, authenticated_client, payment_mock_valid, valid_payment, valid_plan
    ):
        mock_mp.return_value = payment_mock_valid

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.data == {
            "plan_name": valid_plan.kind_plan,
            "expires_at": valid_plan.expected_payment,
            "is_active": valid_plan.is_active,
        }
        assert response.status_code == status.HTTP_200_OK

    @patch("plans.views.get_payment_mercadopago")
    def test_returns_200_when_payment_already_processed_and_plan_expired(
        self, mock_mp, authenticated_client, valid_user, invalid_plan, valid_payment
    ):
        mock_mp.return_value = {
            "status": "approved",
            "additional_info": {"items": [{"id": str(valid_user.id), "category_id": invalid_plan.kind_plan}]},
        }

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["is_active"] is False

    @patch("plans.views.get_payment_mercadopago")
    def test_returns_202_when_payment_not_processed_even_if_plan_is_active(
        self, mock_mp, authenticated_client, valid_user, valid_plan, valid_payment, payment_mock_valid
    ):
        mock_mp.return_value = payment_mock_valid

        response = authenticated_client.post(self.url, {"payment_id": "999999"}, format="json")

        assert response.status_code == status.HTTP_202_ACCEPTED
        assert response.data["code"] == "payment_processing"
        mock_mp.assert_called_once_with(999999)

    @patch("plans.views.get_payment_mercadopago")
    def test_when_payment_status_is_pending(self, mock_mp, authenticated_client, valid_user):
        mock_mp.return_value = {
            "status": "pending",
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.status_code == status.HTTP_202_ACCEPTED
        assert response.data == {"status": "Payment pending", "code": "payment_pending"}

    @patch("plans.views.get_payment_mercadopago")
    def test_when_payment_is_approved_and_not_exist_payment(self, mock_mp, authenticated_client, valid_user):
        mock_mp.return_value = {
            "status": "approved",
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.data == {"status": "Processing payment", "code": "payment_processing"}
        assert response.status_code == status.HTTP_202_ACCEPTED

    @patch("plans.views.get_payment_mercadopago")
    def test_when_payment_status_is_in_process(self, mock_mp, authenticated_client, valid_user):
        mock_mp.return_value = {
            "status": "in_process",
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.data == {"status": "Payment in process", "code": "payment_pending"}
        assert response.status_code == status.HTTP_202_ACCEPTED

    @patch("plans.views.get_payment_mercadopago")
    def test_when_payment_status_is_rejected(self, mock_mp, authenticated_client, valid_user):
        mock_mp.return_value = {
            "status": "rejected",
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "Rejected payment", "code": "payment_rejected"}

    @patch("plans.views.get_payment_mercadopago")
    def test_when_payment_status_is_cancelled(self, mock_mp, authenticated_client, valid_user):
        mock_mp.return_value = {
            "status": "cancelled",
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.data == {"error": "Payment cancelled", "code": "payment_cancelled"}
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.parametrize("untreated_status", ["authorized", "in_mediation", "refunded", "charged_back"])
    @patch("plans.views.get_payment_mercadopago")
    def test_when_status_is_outside_the_scope_of_an_error(
        self, mock_mp, untreated_status, authenticated_client, valid_user, caplog
    ):
        mock_mp.return_value = {
            "status": untreated_status,
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }

        with caplog.at_level(logging.WARNING, logger="plans"):
            response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert f"Unexpected error: payment_id=123456 status={untreated_status} user_id={valid_user.id}" in caplog.text
        assert response.data == {"error": "Internal server error"}
        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR

    def test_return_401_with_unauthenticated_user(self, api_client):
        response = api_client.post(self.url, {}, format="json")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TestWebhook:
    url_base = reverse("payment-webhook")
    url = f"{url_base}?data.id=123456&type=payment"

    SECRET = "test-secret"

    @pytest.fixture
    def secret(self, monkeypatch):
        monkeypatch.setenv("MERCADOPAGO_WEBHOOK_SECRET", self.SECRET)

    @staticmethod
    def sign(data_id, request_id, ts="1700000000000", secret: str = SECRET):
        manifest = f"id:{data_id};request-id:{request_id};ts:{ts};"
        digest = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
        return f"ts={ts},v1={digest}"

    def test_when_type_is_not_payment(self, api_client):
        url = f"{self.url_base}?type=anytype"

        response = api_client.post(url, {"status": "approved"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "type is not payment"}

    @pytest.mark.parametrize(
        "invalid_payload",
        [
            {},
            {"value": "123"},
            "data:123",
            {"data": "123"},
            {"data": {}},
            {"data": {"id": ""}},
            {"data": {"id": True}},
        ],
    )
    def test_invalid_request_data(self, api_client, invalid_payload):
        response = api_client.post(self.url, invalid_payload, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"error": "Invalid request"}

    @pytest.mark.parametrize("test_ids", [url, f"{url_base}?type=payment"])
    @patch("plans.views.get_payment_mercadopago")
    def test_when_id_from_body_is_different_from_id_query_params(self, mock_mp, test_ids, api_client):

        response = api_client.post(test_ids, {"data": {"id": "9999999"}}, format="json")

        mock_mp.assert_not_called()
        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"error": "Invalid request - payments different"}

    @patch("plans.views.get_payment_mercadopago")
    def test_when_signature_is_valid(self, mock_mp, payload_webhook, api_client, secret):
        mock_mp.return_value = {
            "status": "pending",
        }

        response = api_client.post(
            self.url,
            payload_webhook,
            format="json",
            HTTP_X_SIGNATURE=self.sign("123456", "req-1"),
            HTTP_X_REQUEST_ID="req-1",
        )

        mock_mp.assert_called_once_with("123456")

        assert response.data == {"error": "payment not approved"}
        assert response.status_code == status.HTTP_200_OK

    @patch("plans.views.get_payment_mercadopago")
    def test_return_400_when_signature_is_invalid(self, mock_mp, payload_webhook, api_client, secret, caplog):
        with caplog.at_level(logging.WARNING, logger="plans"):
            response = api_client.post(
                self.url,
                payload_webhook,
                format="json",
                HTTP_X_SIGNATURE=self.sign("123456", "req-1", secret="other-secret"),
                HTTP_X_REQUEST_ID="req-1",
            )

        assert "webhook ignored: x-request-id=req-1 id=123456" in caplog.text
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "Invalid WebHook Signature"}
        mock_mp.assert_not_called()

    @patch("plans.views.get_payment_mercadopago", side_effect=IdDoesNotExists)
    @patch("plans.views.check_validation_webhook", return_value="")
    def test_webhook_view_raises_IdDoesNotExists(self, mock_check, mock_mp, api_client, payload_webhook, caplog):
        with caplog.at_level(logging.WARNING, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert "webhook ignored: payment_id=123456 motive=id does not exists" in caplog.text
        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert response.data == {"error": "payment not found"}

    @pytest.mark.parametrize("exc", [IncorrectToken("incorrect-token"), MPUnavailable("MP unavailable - status: 500")])
    @patch("plans.views.check_validation_webhook", return_value="")
    def test_webhook_view_rises_MercadopagoError(self, mock_check, api_client, payload_webhook, caplog, exc):
        with (
            patch("plans.views.get_payment_mercadopago", side_effect=exc) as mock_mp,
            caplog.at_level(logging.ERROR, logger="plans"),
        ):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert f"error: payment_id=123456 motive={str(exc)}" in caplog.text
        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert response.data == {}
        mock_mp.assert_called_once_with("123456")

    @pytest.mark.parametrize("payment_status", ["pending", "rejected", "cancelled"])
    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_when_payment_status_is_different_of_the_approved(
        self, mock_check, mock_mp, payment_status, api_client, valid_user, payload_webhook, caplog
    ):
        mock_check.return_value = ""
        mock_mp.return_value = {
            "status": payment_status,
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }
        with caplog.at_level(logging.INFO, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert f"webhook ignored: payment_id=123456 motive=payment_not_approved status={payment_status}" in caplog.text
        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"error": "payment not approved"}

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook", return_value="")
    @pytest.mark.parametrize(
        "invalid_data",
        [
            {"status": "approved", "additional_info": {"id": "123"}},
            {"status": "approved", "additional_info": {"items": ""}},
            {"status": "approved", "additional_info": "not_dict_TypeError"},
            {"status": "approved", "additional_info": {"items": []}},
            {"status": "approved", "additional_info": {"items": [{}]}},
        ],
    )
    def test_try_access_payment_id_or_plans_kind_raises_KeyError_IndexError_TypeError(
        self, mock_check, mock_mp, invalid_data, api_client, payload_webhook, caplog
    ):
        mock_mp.return_value = invalid_data
        with caplog.at_level(logging.WARNING, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert "webhook ignored: payment_id=123456 motive=not_from_app" in caplog.text
        assert response.data == {"error": "payment is not provide from app"}
        assert response.status_code == status.HTTP_200_OK

    @pytest.mark.parametrize("plan_kind", [("abc", 50.00), ("", "")])
    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook", return_value="")
    def test_when_plans_kind_from_MP_not_in_PLANS(
        self, mock_check, mock_mp, api_client, valid_user, payload_webhook, plan_kind, caplog
    ):
        mock_mp.return_value = {
            "status": "approved",
            "transaction_amount": plan_kind[1],
            "additional_info": {"items": [{"id": valid_user.id, "category_id": plan_kind[0]}]},
        }

        with caplog.at_level(logging.ERROR):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert Payment.objects.filter(payment_id="123456").count() == 0
        assert Plan.objects.filter(user=valid_user).count() == 0
        assert f"Error: payment_id=123456 user_id={valid_user.id} motive=invalid-kind-plan" in caplog.text

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook", return_value="")
    def test_when_MP_return_payment_value_is_an_invalid_value(
        self, mock_check, mock_mp, api_client, valid_user, payload_webhook, caplog
    ):
        mock_mp.return_value = {
            "status": "approved",
            "transaction_amount": "abc",
            "additional_info": {"items": [{"id": valid_user.id, "category_id": "mensal"}]},
        }

        with caplog.at_level(logging.WARNING, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert "MP Error: payment_id=123456 value=abc motive=Invalid-payment-amount-in-response-MP" in caplog.text
        assert response.status_code == status.HTTP_201_CREATED
        assert Payment.objects.get(payment_id="123456").payment_value is None

    @pytest.mark.parametrize("invalid_id_user", ["123721", "abc"])
    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook", return_value="")
    def test_webhook_search_by_user_rises_ObjectDoesNotExists_ValueError(
        self, mock_check, mock_mp, invalid_id_user, api_client, payload_webhook, caplog
    ):
        mock_mp.return_value = {
            "status": "approved",
            "transaction_amount": 50.00,
            "additional_info": {"items": [{"id": invalid_id_user, "category_id": "mensal"}]},
        }
        with caplog.at_level(logging.ERROR, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert "error: payment_id=123456 motive=user_not_found" in caplog.text
        assert response.status_code == status.HTTP_200_OK
        assert response.data == {"error": "User doesn't exists"}
        mock_mp.assert_called_once_with("123456")

    @pytest.mark.parametrize(
        "payment_values",
        [
            ("mensal", 50.00),
            ("trimestral", 120.00),
        ],
    )
    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook", return_value="")
    def test_when_payment_values_are_the_same_from_PLANS(
        self, mock_check, mock_mp, api_client, payload_webhook, valid_user, payment_mock_valid, payment_values, caplog
    ):
        mock_mp.return_value = {
            "status": "approved",
            "transaction_amount": payment_values[1],
            "additional_info": {"items": [{"id": valid_user.id, "category_id": payment_values[0]}]},
        }
        with caplog.at_level(logging.INFO, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert len(caplog.record_tuples) == 1
        assert Payment.objects.get(payment_id="123456").payment_value == decimal.Decimal(payment_values[1])
        assert (
            f"webhook success: payment_id=123456 user_id={valid_user.id} plan_status={valid_user.plan.is_active}"
            in caplog.text
        )
        assert response.status_code == status.HTTP_201_CREATED

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook", return_value="")
    def test_when_payment_value_is_negative(
        self, mock_check, mock_mp, api_client, payload_webhook, valid_user, payment_mock_valid, caplog
    ):
        mock_mp.return_value = {
            "status": "approved",
            "transaction_amount": -5,
            "additional_info": {"items": [{"id": valid_user.id, "category_id": "mensal"}]},
        }

        with caplog.at_level(logging.WARNING, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert "MP Error: payment_id=123456 value=-5 motive=Invalid-payment-amount-in-response-MP" in caplog.text
        assert response.status_code == status.HTTP_201_CREATED
        assert Payment.objects.get(payment_id="123456").payment_value is None

    @pytest.mark.parametrize("invalid_values", ["NaN", "Infinity"])
    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook", return_value="")
    def test_when_payment_value_is_NaN_or_Infinity(
        self,
        mock_check,
        mock_mp,
        api_client,
        payload_webhook,
        valid_user,
        payment_mock_valid,
        invalid_values,
        caplog,
    ):
        mock_mp.return_value = {
            "status": "approved",
            "transaction_amount": invalid_values,
            "additional_info": {"items": [{"id": valid_user.id, "category_id": "mensal"}]},
        }

        with caplog.at_level(logging.ERROR, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert (
            f"MP Error: payment_id=123456 value={invalid_values} motive=Invalid-payment-amount-in-response-MP"
            in caplog.text
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert Payment.objects.get(payment_id="123456").payment_value is None

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_return_201_and_plan_data_when_everything_ok(
        self, mock_check, mock_mp, api_client, payload_webhook, valid_user, payment_mock_valid
    ):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid

        response = api_client.post(self.url, payload_webhook, format="json")

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data == {"code": "plan_activated"}
        assert Payment.objects.filter(payment_id=payload_webhook["data"]["id"]).exists() is True
        assert Plan.objects.filter(user=valid_user, is_active=True)

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_if_payment_value_was_record(
        self, mock_check, mock_mp, api_client, payload_webhook, valid_user, payment_mock_valid
    ):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid

        response = api_client.post(self.url, payload_webhook, format="json")

        payment = Payment.objects.get(payment_id="123456")
        assert payment.payment_value == decimal.Decimal("50.00")
        assert response.status_code == status.HTTP_201_CREATED

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_when_payment_value_is_None(
        self, mock_check, mock_mp, api_client, payload_webhook, valid_user, payment_mock_valid, caplog
    ):
        mock_check.return_value = ""
        mock_mp.return_value = {
            "status": "approved",
            "transaction_amount": None,
            "additional_info": {"items": [{"id": valid_user.id, "category_id": "mensal"}]},
        }
        with caplog.at_level(logging.ERROR, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert Payment.objects.get(payment_id="123456").payment_value is None
        assert f"MP Error: payment_id=123456 value={None} motive=Payment-is-None" in caplog.text
        assert response.status_code == status.HTTP_201_CREATED

    @pytest.mark.parametrize("unexpected_values", [12.00, 49.00, 479.00])
    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook", return_value="")
    def test_when_payment_value_is_unexpected_value(
        self,
        mock_check,
        mock_mp,
        api_client,
        payload_webhook,
        valid_user,
        payment_mock_valid,
        unexpected_values,
        caplog,
    ):
        mock_mp.return_value = {
            "status": "approved",
            "transaction_amount": unexpected_values,
            "additional_info": {"items": [{"id": valid_user.id, "category_id": "mensal"}]},
        }

        with caplog.at_level(logging.ERROR, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert f"MP Error: payment_id=123456 value={unexpected_values} motive=unexpected-payment-value" in caplog.text
        assert response.status_code == status.HTTP_201_CREATED
        assert Plan.objects.filter(user=valid_user).exists()

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_when_confirm_payment_throw_PaymentAlreadyUsed(
        self, mock_check, mock_mp, api_client, payload_webhook, payment_mock_valid, caplog
    ):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid

        response = api_client.post(self.url, payload_webhook, format="json")
        assert response.status_code == status.HTTP_201_CREATED

        with caplog.at_level(logging.INFO, logger="plans"):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert "webhook ignored: payment_id=123456 motive=payment_already_used" in caplog.text
        assert response.status_code == status.HTTP_200_OK
        assert response.data == {
            "code": "payment_already_used",
            "error": "This payment already was used",
        }
        assert Payment.objects.filter(payment_id="123456").count() == 1

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_updates_plan_when_payment_id_is_new(
        self, mock_check, mock_mp, api_client, payload_webhook, valid_user, inactive_plan
    ):
        mock_check.return_value = ""
        mock_mp.return_value = {
            "status": "approved",
            "transaction_amount": 50.00,
            "additional_info": {"items": [{"id": str(valid_user.id), "category_id": inactive_plan.kind_plan}]},
        }

        response = api_client.post(self.url, payload_webhook, format="json")

        inactive_plan.refresh_from_db()

        assert response.status_code == status.HTTP_201_CREATED
        assert inactive_plan.is_active is True
        assert response.data == {"code": "plan_activated"}

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_old_payment_id_after_renewal_does_not_reactivate(
        self,
        mock_check,
        mock_mp,
        api_client,
        valid_user,
        payload_webhook,
        payment_mock_valid,
    ):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid
        url1 = f"{self.url_base}?data.id=123456&type=payment"
        url2 = f"{self.url_base}?data.id=999999&type=payment"

        response = api_client.post(url1, payload_webhook, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        Plan.objects.filter(user=valid_user).update(
            expected_payment=timezone.localdate() - timedelta(days=1),
        )
        check_expired_plans()

        response = api_client.post(url2, {"user_id": str(valid_user.id), "data": {"id": "999999"}}, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        Plan.objects.filter(user=valid_user).update(
            expected_payment=timezone.localdate() - timedelta(days=1),
        )
        check_expired_plans()

        response = api_client.post(url1, payload_webhook, format="json")

        assert response.data["code"] == "payment_already_used"
        assert response.status_code == status.HTTP_200_OK

        plan = Plan.objects.get(user=valid_user)

        assert plan.is_valid is False
        assert plan.is_active is False

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_same_payment_twice_is_idempotent(
        self, mock_check, mock_mp, api_client, payload_webhook, valid_user, payment_mock_valid
    ):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid

        api_client.post(self.url, payload_webhook, format="json")
        plan_request0 = Plan.objects.get(user=valid_user)

        api_client.post(self.url, payload_webhook, format="json")
        plan_request1 = Plan.objects.get(user=valid_user)

        assert plan_request0.expected_payment == plan_request1.expected_payment
        assert plan_request1.is_active is True

        payments = Payment.objects.count()
        assert payments == 1

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_payment_is_rollback_when_plan_creations_fails(
        self,
        mock_check,
        mock_mp,
        api_client,
        payload_webhook,
        payment_mock_valid,
    ):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid

        with patch("plans.services.update_plan", side_effect=Exception("simulated fails")):
            response = api_client.post(self.url, payload_webhook, format="json")

        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert Payment.objects.count() == 0

        response = api_client.post(self.url, payload_webhook, format="json")

        assert response.status_code == status.HTTP_201_CREATED
        assert Payment.objects.count() == 1


class TestPlanStatus:
    url = reverse("plan-status")

    def test_return_401_when_without_authentication(self, client):

        response = client.get(self.url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_return_200_when_user_plan_is_valid(self, authenticated_client, valid_user, valid_plan):

        response = authenticated_client.get(self.url, {}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.data == {
            "plan_name": valid_plan.kind_plan,
            "expires_at": valid_plan.expected_payment,
            "is_active": valid_plan.is_active,
        }

    def test_return_400_when_user_does_not_has_plan(self, authenticated_client):

        response = authenticated_client.get(self.url)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"msg": "User does not have plan"}

    def test_return_400_when_user_plan_is_invalid(self, authenticated_client, valid_user, invalid_plan):

        response = authenticated_client.get(self.url, {}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST


class TestCancelPlan:
    url = reverse("plan-cancel")

    def test_return_500_when_cancel_plan_function_return_none(self, authenticated_client, valid_user, valid_plan):
        valid_plan.expected_payment = None

        response = authenticated_client.post(self.url, {}, format="json")

        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert response.data == {"error": "Internal server error"}

    def test_return_200_when_successful_in_plan_cancel(self, authenticated_client, valid_user, valid_plan):

        response = authenticated_client.post(self.url, {}, format="json")

        assert response.status_code == status.HTTP_200_OK
        valid_plan.refresh_from_db()
        assert valid_plan.is_active is False
        assert response.data == {
            "plan_name": valid_plan.kind_plan,
            "expires_at": valid_plan.expected_payment,
            "is_active": valid_plan.is_active,
        }


class TestExpiringPlans:
    url_base = reverse("expiring-plans")
    url = f"{url_base}?days=10"

    def test_return_401_unauthorized(self, api_client):
        response = api_client.get(self.url_base)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_return_403_forbidden(self, authenticated_client):
        response = authenticated_client.get(self.url_base)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_return_400_when_days_query_params_is_invalid(self, authenticated_admin):
        url = f"{self.url_base}?days=abc"

        response = authenticated_admin.get(url)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "A valid integer is required." in response.data["days"]

    def test_return_list_of_users_in_order_by_expected_payment(self, authenticated_admin, three_invalid_plans):
        today = timezone.localdate()

        response = authenticated_admin.get(self.url)

        returned = [item["expected_payment"] for item in response.data]

        assert returned == [
            str(today + timedelta(days=1)),
            str(today + timedelta(days=5)),
            str(today + timedelta(days=9)),
        ]
        for item in response.data:
            assert "kind_plan" in item
            assert "is_active" in item
            assert "username" in item["user"]
            assert "phone_number" in item["user"]
            assert "email" in item["user"]

    def test_return_list_of_users_in_order_by_expected_payment_and_id(
        self, authenticated_admin, three_expired_plans_in_the_same_day
    ):
        plans = three_expired_plans_in_the_same_day(5, True)
        response = authenticated_admin.get(self.url)

        id_users = [item.user.id for item in plans]
        resulted = [item["user"]["id"] for item in response.data]

        assert resulted == sorted(id_users)
        for item in response.data:
            assert "kind_plan" in item
            assert "is_active" in item
            assert "username" in item["user"]
            assert "phone_number" in item["user"]
            assert "email" in item["user"]

    @pytest.mark.parametrize("days", [-5, 13, 999999, 0, 11])
    def test_when_days_query_params_is_outside_the_range(self, authenticated_admin, days):
        url = f"{self.url_base}?days={days}"
        response = authenticated_admin.get(url)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "days outside the range" in response.data["days"]

    @pytest.mark.parametrize("days", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    def test_when_days_query_params_is_inside_of_range(self, authenticated_admin, create_five_users, days):
        url = f"{self.url_base}?days={days}"
        Plan.objects.create(
            user=create_five_users[0],
            kind_plan="mensal",
            expected_payment=timezone.localdate() + timedelta(days=days),
        )

        response = authenticated_admin.get(url)
        item_0 = response.data[0]

        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert set(item_0.keys()) == {"id", "kind_plan", "is_active", "expected_payment", "user"}
        assert set(item_0["user"].keys()) == {"id", "username", "phone_number", "email"}

    def test_default_value_of_days_query_params(
        self, authenticated_admin, plan_expiring_7_days_and_plan_expiring_8_days
    ):
        response = authenticated_admin.get(self.url_base)
        resulted = [item["id"] for item in response.data]
        expected_ids = [
            plan.id
            for plan in plan_expiring_7_days_and_plan_expiring_8_days
            if plan.expected_payment == timezone.localdate() + timedelta(days=7)
        ]

        assert resulted == expected_ids
        for item in response.data:
            assert "kind_plan" in item
            assert "is_active" in item
            assert "username" in item["user"]
            assert "phone_number" in item["user"]
            assert "email" in item["user"]

    def test_return_just_plans_valid(self, authenticated_admin, two_valid_plans_and_two_invalid_plans):
        response = authenticated_admin.get(self.url)
        plans = Plan.objects.filter(is_valid=True)

        resulted = {item["id"] for item in response.data}

        assert resulted == {plan.id for plan in plans}
        for item in response.data:
            assert "kind_plan" in item
            assert "is_active" in item
            assert "username" in item["user"]
            assert "phone_number" in item["user"]
            assert "email" in item["user"]

    @pytest.mark.parametrize(
        "offset, expected_in_list",
        [(-1, False), (0, True), (10, True), (11, False), (None, False)],
    )
    def test_expiring_window_boundaries(self, authenticated_admin, create_five_users, offset, expected_in_list):
        expected_payment = None if offset is None else timezone.localdate() + timedelta(days=offset)
        plan = Plan.objects.create(user=create_five_users[0], kind_plan="mensal", expected_payment=expected_payment)

        response = authenticated_admin.get(f"{self.url_base}?days=10")

        ids = [item["id"] for item in response.data]
        assert (plan.id in ids) is expected_in_list


class TestPaymentsOfMonth:

    url = reverse("payments-of-month")

    def test_return_401_unauthorized(self, api_client):
        response = api_client.get(self.url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_return_403_forbidden(self, authenticated_client):
        response = authenticated_client.get(self.url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_return_payments(self, authenticated_admin, create_5_payments):
        month = timezone.localdate().strftime("%Y-%m")

        response = authenticated_admin.get(self.url)

        assert response.status_code == status.HTTP_200_OK
        assert response.data["month"] == month
        assert response.data["total"] == "220.00"
        assert response.data["payment_count"] == 3
        assert response.data["payment_without_value"] == 0


class TestRecentPayments:

    url = reverse("recent-payments")

    def test_return_401_unauthorized(self, api_client):
        response = api_client.get(self.url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_return_403_forbidden(self, authenticated_client):
        response = authenticated_client.get(self.url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_return_payments_paginated(self, authenticated_admin, create_5_payments):
        response = authenticated_admin.get(self.url)

        item = response.data["results"][0]
        assert set(item.keys()) == {"id", "payment_date", "payment_id", "payment_plan_name", "payment_value", "user"}
        assert set(item["user"].keys()) == {"id", "username"}
        assert response.status_code == status.HTTP_200_OK

    @pytest.mark.parametrize("payment_value", ["50.00", None])
    def test_data_of_pagination(self, authenticated_admin, create_payment, payment_value):
        payment = create_payment(payment_value)

        response = authenticated_admin.get(self.url)

        data = response.data["results"]

        assert data[0] == {
            "id": payment.id,
            "payment_id": payment.payment_id,
            "payment_plan_name": payment.payment_plan_name,
            "payment_value": payment_value,
            "payment_date": str(payment.payment_date),
            "user": {"id": payment.user.id, "username": payment.user.username},
        }

    def test_if_data_is_ordered_by_payment_data(self, authenticated_admin, create_3_payments):
        create_3_payments([3, 5, 2])
        start = timezone.localdate().replace(day=1)
        dates = [
            str(start + relativedelta(days=5)),
            str(start + relativedelta(days=3)),
            str(start + relativedelta(days=2)),
        ]

        response = authenticated_admin.get(self.url)

        results = response.data["results"]
        results_dates = [item["payment_date"] for item in results]

        assert results_dates == dates

    def test_if_data_order_by_id_when_data_is_the_same(self, authenticated_admin, create_3_payments):
        payments = create_3_payments([2, 8, 2])
        payments_in_order = sorted(payments, key=attrgetter("payment_date", "id"), reverse=True)
        start = timezone.localdate().replace(day=1)
        dates = [
            str(start + relativedelta(days=8)),
            str(start + relativedelta(days=2)),
            str(start + relativedelta(days=2)),
        ]

        response = authenticated_admin.get(self.url)
        payments_id = [payment.id for payment in payments_in_order]
        results = [item["id"] for item in response.data["results"]]
        results_dates = [item["payment_date"] for item in response.data["results"]]

        assert results_dates == dates
        assert payments_id == results

    def test_without_n_plus_1(self, authenticated_admin, create_5_payments, django_assert_max_num_queries):
        with django_assert_max_num_queries(4):
            authenticated_admin.get(self.url)

    def test_pagination_of_view(self, authenticated_admin, create_12_payments):
        response = authenticated_admin.get(self.url)

        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 12
        assert response.data["next"] is not None
        assert response.data["previous"] is None
        assert len(response.data["results"]) == 10

        response_page_2 = authenticated_admin.get(response.data["next"])

        assert response_page_2.status_code == status.HTTP_200_OK
        assert response_page_2.data["next"] is None
        assert response_page_2.data["previous"] is not None
        assert len(response_page_2.data["results"]) == 2

        payments_id = [p.id for p in sorted(create_12_payments, key=attrgetter("id"), reverse=True)]
        ids = [item["id"] for item in response.data["results"]] + [
            item["id"] for item in response_page_2.data["results"]
        ]

        assert ids == payments_id


class TestExpiredPlansView:

    url = reverse("expired-plans")

    def test_return_401_unauthorized(self, api_client):
        response = api_client.get(self.url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_return_403_forbidden(self, authenticated_client):
        response = authenticated_client.get(self.url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_return_expired_plans_data(self, authenticated_admin, expired_plans):
        expired_plans([1, 7, 2, 4, 3])
        response = authenticated_admin.get(self.url)

        items = response.data[0]
        user_items = items["user"]

        assert response.status_code == status.HTTP_200_OK
        assert set(items.keys()) == {"id", "kind_plan", "expected_payment", "user"}
        assert set(user_items.keys()) == {"id", "username", "phone_number", "email"}

    def test_return_data_in_descending_order_by_expected_payment(self, authenticated_admin, expired_plans):
        expired_plans = expired_plans([2, 6, 3, 1, 7])

        response = authenticated_admin.get(self.url)

        expected_payment = [item["expected_payment"] for item in response.data]
        dates = [
            str(item.expected_payment)
            for item in sorted(expired_plans, key=attrgetter("expected_payment"), reverse=True)
        ]

        assert response.status_code == status.HTTP_200_OK
        assert expected_payment == dates

    def test_return_data_in_descending_order_by_id_when_expected_payment_is_the_same(
        self, authenticated_admin, expired_plans
    ):
        plans = expired_plans([7, 2, 2, 5, 1])
        plans_in_order = sorted(plans, key=attrgetter("expected_payment", "user.id"), reverse=True)

        response = authenticated_admin.get(self.url)
        data = response.data
        response_ids = [item["user"]["id"] for item in data]

        ids = [item.user.id for item in plans_in_order]

        assert response.status_code == status.HTTP_200_OK
        assert response_ids == ids

    @pytest.mark.parametrize("days", [-5, 13, 999999, 0, 11])
    def test_when_days_query_params_is_outside_the_range(self, authenticated_admin, days):
        response = authenticated_admin.get(self.url, {"days": days})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "days outside the range" in response.data["days"]

    @pytest.mark.parametrize("days", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    @pytest.mark.django_db
    def test_when_days_query_params_is_inside_of_range(self, authenticated_admin, create_five_users, days):
        Plan.objects.create(
            user=create_five_users[0],
            kind_plan="mensal",
            is_valid=False,
            expected_payment=timezone.localdate() - timedelta(days=days),
        )

        response = authenticated_admin.get(self.url, {"days": days})
        item_0 = response.data[0]

        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert set(item_0.keys()) == {"id", "kind_plan", "expected_payment", "user"}
        assert set(item_0["user"].keys()) == {"id", "username", "phone_number", "email"}

    @pytest.mark.django_db
    def test_default_value_of_days_query_params(self, authenticated_admin, create_five_users):
        plan_7_days = Plan.objects.create(
            user=create_five_users[0],
            kind_plan="mensal",
            is_valid=False,
            expected_payment=timezone.localdate() - timedelta(days=7),
        )
        plan_8_days = Plan.objects.create(
            user=create_five_users[1],
            kind_plan="mensal",
            is_valid=False,
            expected_payment=timezone.localdate() - timedelta(8),
        )

        response = authenticated_admin.get(self.url)

        ids = [item["id"] for item in response.data]

        assert plan_7_days.id in ids
        assert plan_8_days.id not in ids

    @pytest.mark.parametrize(
        "offset, is_valid, expected_in_list",
        [
            (10, False, True),
            (11, False, False),
            (0, False, True),
            (-1, False, False),
            (2, True, False),
            (None, True, False),
            (None, False, False)
        ]
    )
    def test_expiring_window_boundaries(
            self, authenticated_admin, offset, is_valid, expected_in_list, create_five_users
    ):
        expected_payment = None if offset is None else timezone.localdate() - timedelta(days=offset)
        plan = Plan.objects.create(
            kind_plan="mensal",
            is_valid=is_valid,
            expected_payment=expected_payment,
            user=create_five_users[0],
        )

        response = authenticated_admin.get(self.url, {"days": 10})

        ids = [item["id"] for item in response.data]

        assert (plan.id in ids) is expected_in_list
