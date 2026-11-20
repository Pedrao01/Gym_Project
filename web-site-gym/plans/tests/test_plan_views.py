from datetime import timedelta
from unittest.mock import patch, MagicMock

from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from mercadopago.webhook import InvalidWebhookSignatureError

from plans.models import Payment, Plan
from plans.tasks import check_expired_plans


class TestPaymentPlan:

    url = reverse("plan-payment")

    def test_return_400_if_plan_is_active(self, authenticated_client, valid_user, valid_plan):
        response = authenticated_client.post(self.url, {}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "❌ Plano já está ativo."}


class TestPaymentConfirm:

    url = reverse("payment-confirm")

    def test_return_400_when_no_payment_id(self, authenticated_client):
        response = authenticated_client.post(self.url, {}, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "PaymentId no provide"}

    @patch("plans.views.get_payment_mercadopago")
    def test_return_400_when_payment_user_differs_from_authenticated_user(self, mock_mp, authenticated_client):
        mock_mp.return_value = {"additional_info": {"items": [{"id": "99999"}]}}

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "The payment ID is not the same as the user ID"}

    @patch("plans.views.get_payment_mercadopago")
    def test_return_400_when_payment_status_is_failure(self, mock_mp, authenticated_client, valid_user):
        mock_mp.return_value = {
            "status": "failure",
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @patch("plans.views.get_payment_mercadopago")
    def test_return_202_when_payment_status_is_pending(self, mock_mp, authenticated_client, valid_user):
        mock_mp.return_value = {
            "status": "pending",
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.status_code == status.HTTP_202_ACCEPTED

    @patch("plans.views.get_payment_mercadopago")
    def test_return_200_when_payment_status_is_approved(self, mock_mp, authenticated_client, valid_user, valid_plan):
        mock_mp.return_value = {
            "status": "approved",
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }

        response = authenticated_client.post(self.url, {"payment_id": "123456"}, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert response.data == {
            "plan_name": valid_plan.kind_plan,
            "expires_at": valid_plan.expected_payment,
            "is_active": valid_plan.is_active,
        }


class TestWebhook:
    url_base = reverse("payment-webhook")
    url = f"{url_base}?data.id=123456&type=payment"

    def test_when_type_is_not_payment(self, authenticated_client):
        url = f"{self.url}&type=anytype"

        response = authenticated_client.post(url, {"status": "approved"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "type is not payment"}

    @patch(
        "plans.views.check_validation_webhook",
        side_effect=InvalidWebhookSignatureError(MagicMock(value="simulate error"))
    )
    def test_return_400_when_signature_is_invalid(self, mock_check, authenticated_client):

        response = authenticated_client.post(
            self.url, {}, format="json", HTTP_X_SIGNATURE="false_signature_123"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "Invalid WebHook Signature"}

    @patch("plans.views.check_validation_webhook")
    def test_when_payment_id_is_not_sent(self, mock_check, authenticated_client):
        url = f"{self.url_base}?type=payment"

        mock_check.return_value = ""

        response = authenticated_client.post(url, {"status": "approved"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error", "PaymentId not provide"}

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_when_payment_id_sent_is_not_found(
            self, mock_check, mock_mp, authenticated_client
    ):
        mock_check.return_value = ""
        mock_mp.return_value = None

        response = authenticated_client.post(self.url, {}, format="json")

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_when_payment_user_is_different_from_request_data_user(
            self, mock_check, mock_mp, authenticated_client
    ):
        mock_check.return_value = ""
        mock_mp.return_value = {
            "status": "approved",
            "additional_info": {"items": [{"id": "456"}]},
        }

        response = authenticated_client.post(self.url, {"user_id": "123"}, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "The payment_id  is not teh same as the user id"}

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_when_payment_status_is_different_of_the_approved(
            self, mock_check, mock_mp, authenticated_client, valid_user
    ):
        mock_check.return_value = ""
        mock_mp.return_value = {
            "status": "failure",
            "additional_info": {"items": [{"id": str(valid_user.id)}]},
        }

        response = authenticated_client.post(
            self.url, {"user_id": str(valid_user.id)}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {"error": "Payment not approved"}

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_when_user_does_not_exists(
            self, mock_check, mock_mp, authenticated_client
    ):
        mock_check.return_value = ""
        mock_mp.return_value = mock_mp.return_value = {
            "status": "approved",
            "additional_info": {"items": [{"id": "123"}]},
        }

        response = authenticated_client.post(
            self.url, {"status": "approved", "user_id": "123"}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_return_200_and_plan_data_when_everything_ok(
            self, mock_check, mock_mp, authenticated_client, valid_user, payment_mock_valid
    ):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid

        response = authenticated_client.post(
            self.url, {"user_id": str(valid_user.id)}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        assert "plan_name" in response.data
        assert "expires_at" in response.data
        assert "is_active" in response.data

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_when_confirm_payment_throw_PaymentAlreadyUsed(
            self, mock_check, mock_mp, authenticated_client, valid_user, payment_mock_valid
    ):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid

        response = authenticated_client.post(
            self.url, {"user_id": str(valid_user.id)}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK

        response = authenticated_client.post(
            self.url, {"user_id": str(valid_user.id)}, format="json"
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        fields = ["code", "plan_name", "expires_at", "is_active"]
        for field in fields:
            assert field in response.data

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_when_user_ty_use_payment_id_already_used_and_does_not_has_plan(
            self, mock_check, mock_mp, authenticated_client, valid_user, temporary_user_with_payment
    ):
        mock_check.return_value = ""
        mock_mp.return_value = {
            "status": "approved",
            "additional_info": {"items": [{"id": str(valid_user.id), "category_id": "mensal"}]},
        }

        response = authenticated_client.post(
            self.url, {"user_id": str(valid_user.id)}, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data == {
                    "code": "payment_already_used",
                    "error": "This payment already was used",
        }

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_updates_plan_when_payment_id_is_new(
            self, mock_check, mock_mp, authenticated_client, valid_user, inactive_plan
    ):
        mock_check.return_value = ""
        mock_mp.return_value = {
            "status": "approved",
            "additional_info": {"items": [{"id": str(valid_user.id), "category_id": inactive_plan.kind_plan}]},
        }

        response = authenticated_client.post(self.url, {"user_id": str(valid_user.id)}, format="json")

        inactive_plan.refresh_from_db()

        assert response.status_code == status.HTTP_200_OK
        assert inactive_plan.is_active is True
        assert response.data == {
            "plan_name": inactive_plan.kind_plan,
            "expires_at": inactive_plan.expected_payment,
            "is_active": inactive_plan.is_valid,
        }

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_old_payment_id_after_renewal_does_not_reactivate(
        self,
        mock_check,
        mock_mp,
        authenticated_client,
        valid_user,
        payment_mock_valid,
    ):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid
        url1 = f"{self.url_base}?data.id=123456&type=payment"
        url2 = f"{self.url_base}?data.id=999999&type=payment"

        response = authenticated_client.post(url1, {"user_id": str(valid_user.id)}, format="json")
        assert response.status_code == status.HTTP_200_OK
        Plan.objects.filter(user=valid_user).update(
            expected_payment=timezone.localdate() - timedelta(days=1),
        )
        check_expired_plans()

        response = authenticated_client.post(url2, {"user_id": str(valid_user.id)}, format="json")
        assert response.data["is_active"] is True
        Plan.objects.filter(user=valid_user).update(
            expected_payment=timezone.localdate() - timedelta(days=1),
        )
        check_expired_plans()

        response = authenticated_client.post(url1, {"user_id": str(valid_user.id)}, format="json")

        assert response.data["code"] == "payment_already_used"
        assert response.status_code == status.HTTP_400_BAD_REQUEST

        plan = Plan.objects.get(user=valid_user)

        assert plan.is_valid is False
        assert plan.is_active is False

    @patch("plans.views.get_payment_mercadopago")
    @patch("plans.views.check_validation_webhook")
    def test_same_payment_twice_is_idempotent(self, mock_check, mock_mp, authenticated_client, valid_user, payment_mock_valid):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid

        authenticated_client.post(self.url, {"user_id": str(valid_user.id)}, format="json")
        plan_request0 = Plan.objects.get(user=valid_user)

        authenticated_client.post(self.url, {"user_id": str(valid_user.id)}, format="json")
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
        authenticated_client,
        valid_user,
        payment_mock_valid,
    ):
        mock_check.return_value = ""
        mock_mp.return_value = payment_mock_valid

        with patch("plans.services.update_plan", side_effect=Exception("simulated fails")):
            response = authenticated_client.post(self.url, {"user_id": str(valid_user.id)}, format="json")

        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        assert Payment.objects.count() == 0

        response = authenticated_client.post(self.url, {"user_id": str(valid_user.id)}, format="json")

        assert response.status_code == status.HTTP_200_OK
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
