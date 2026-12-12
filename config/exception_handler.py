from rest_framework.views import exception_handler as drf_exception_handler


def exception_handler(exc, context):
    """Standard DRF handling, plus a machine-readable `code` next to the human `detail`."""
    response = drf_exception_handler(exc, context)
    if response is not None and isinstance(response.data, dict) and "detail" in response.data:
        response.data["code"] = getattr(response.data["detail"], "code", None)
    return response
