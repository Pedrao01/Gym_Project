"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from plans.views import (
    ExpiredPlansView,
    ExpiringPlansView,
    MonthlyPaymentsSummaryView,
    PaymentConfirmView,
    PlanCancelView,
    PlanStatusView,
    PlanView,
    RecentPaymentsView,
    WebhookView,
)
from users.views import (
    CreateUserViews,
    ListUsersView,
    MyTokenObtainPairView,
    StatsView,
    UserView,
)

urlpatterns = [
    path("admin/", admin.site.urls),
    path("gym/create-user/", CreateUserViews.as_view(), name="user-create"),
    path("gym/user/", UserView.as_view(), name="user"),
    path("gym/login/", MyTokenObtainPairView.as_view(), name="login"),
    path("gym/refresh/", TokenRefreshView.as_view(), name="refresh"),
    path("gym/plan-payment/", PlanView.as_view(), name="plan-payment"),
    path("gym/payments/confirm/", PaymentConfirmView.as_view(), name="payment-confirm"),
    path("gym/payment/webhook/", WebhookView.as_view(), name="payment-webhook"),
    path("gym/payments/status/", PlanStatusView.as_view(), name="plan-status"),
    path("gym/plan/cancel/", PlanCancelView.as_view(), name="plan-cancel"),
    path("gym/admin/stats/", StatsView.as_view(), name="admin-stats"),
    path("gym/admin/users/", ListUsersView.as_view(), name="list-users"),
    path("gym/admin/expiring-plans/", ExpiringPlansView.as_view(), name="expiring-plans"),
    path("gym/admin/payments-of-month/", MonthlyPaymentsSummaryView.as_view(), name="payments-of-month"),
    path("gym/admin/recent-payments/", RecentPaymentsView.as_view(), name="recent-payments"),
    path("gym/admin/expired-plans/", ExpiredPlansView.as_view(), name="expired-plans"),
]
