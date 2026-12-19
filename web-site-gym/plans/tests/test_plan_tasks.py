from plans.tasks import check_expired_plans


def test_check_expired_plans_search_for_invalid_dates_and_render_the_plan_invalid(
    inactive_plan,
):
    expected_payment_before = inactive_plan.expected_payment

    check_expired_plans()

    inactive_plan.refresh_from_db()

    assert inactive_plan.is_valid is False
    assert inactive_plan.is_active is False
    assert inactive_plan.expected_payment == expected_payment_before


def test_check_expired_plans_when_the_plan_is_valid(valid_plan):
    expected_payment_before = valid_plan.expected_payment

    check_expired_plans()

    valid_plan.refresh_from_db()

    assert valid_plan.is_valid is True
    assert valid_plan.is_active is True
    assert valid_plan.expected_payment == expected_payment_before


def test_check_expired_plans_ignore_plan_invalid(invalid_plan):
    total = check_expired_plans()

    invalid_plan.refresh_from_db()

    assert invalid_plan.is_valid is False
    assert invalid_plan.is_active is False
    assert invalid_plan.expected_payment is not None
    assert total == 0


def test_return_check_expired_plans_total(five_plans_with_invalid_date):
    total = check_expired_plans()

    assert total == len(five_plans_with_invalid_date)


def test_idempotence_of_check_expired_plans(inactive_plan):
    total_1 = check_expired_plans()

    total_2 = check_expired_plans()

    assert total_1 == 1
    assert total_2 == 0


def test_limit_of_expected_payment(plan_expiring_today_and_tomorrow):
    total = check_expired_plans()

    plan_expiring_today_and_tomorrow[0].refresh_from_db()
    plan_expiring_today_and_tomorrow[1].refresh_from_db()

    assert total == 1
    assert not plan_expiring_today_and_tomorrow[0].is_valid
    assert plan_expiring_today_and_tomorrow[1].is_valid
