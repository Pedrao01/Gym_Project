import jwt
import pytest

from plans.models import Plan


@pytest.fixture
def payload_valid_user():
    return {
        "username": "manel",
        "email": "manel@gmail.com",
        "phone_number": "74999458944",
        "password": "manel123",
    }


@pytest.fixture
def return_jwt_decoded():
    def _calc(access_token):
        return jwt.decode(access_token, options={"verify_signature": False})

    return _calc


@pytest.fixture
def create_five_plans(db, create_five_users):
    plans = []

    for i in range(5):
        plan = Plan.objects.create(user=create_five_users[i], kind_plan="mensal")

        plans.append(plan)

    return plans
