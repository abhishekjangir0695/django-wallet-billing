from django.db.models import Q
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from . import services
from .models import Session
from .serializers import AssignSessionSerializer, CreateSessionSerializer, SessionSerializer


class SessionViewSet(viewsets.GenericViewSet):
    serializer_class = SessionSerializer

    def get_queryset(self):
        u = self.request.user
        return Session.objects.filter(Q(user=u) | Q(provider=u)).order_by("-id")

    def list(self, request):
        return Response(SessionSerializer(self.get_queryset(), many=True).data)

    def retrieve(self, request, pk=None):
        return Response(SessionSerializer(self.get_object()).data)

    def create(self, request):
        import pdb; pdb.set_trace()
        data = CreateSessionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        session = services.create_session(request.user, data.validated_data.get("provider_id"))
        return Response(SessionSerializer(session).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        data = AssignSessionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        session = services.assign_session(pk, request.user, data.validated_data["provider_id"])
        return Response(SessionSerializer(session).data)

    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        return Response(SessionSerializer(services.accept_session(pk, request.user)).data)

    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        return Response(SessionSerializer(services.start_session(pk, request.user)).data)

    @action(detail=True, methods=["post"])
    def end(self, request, pk=None):
        return Response(SessionSerializer(services.end_session(pk, request.user)).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return Response(SessionSerializer(services.cancel_session(pk, request.user)).data)

    @action(detail=True, methods=["post"])
    def bill(self, request, pk=None):
        return Response(SessionSerializer(services.bill_session(pk, request.user)).data)
