from django.urls import path

from .views import RechargeCallbackView, RechargeView, WalletView

urlpatterns = [
    path("", WalletView.as_view()),
    path("recharge/", RechargeView.as_view()),
    path("recharge/callback/", RechargeCallbackView.as_view()),
]
