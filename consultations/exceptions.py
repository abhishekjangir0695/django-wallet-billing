from rest_framework.exceptions import APIException


class InvalidTransition(APIException):
    status_code = 400
    default_code = "invalid_transition"
    default_detail = "Invalid state transition."


class InsufficientBalance(APIException):
    status_code = 400
    default_code = "insufficient_balance"
    default_detail = "Insufficient wallet balance."


class ActiveSessionExists(APIException):
    status_code = 400
    default_code = "active_session_exists"
    default_detail = "You already have a session in progress."
