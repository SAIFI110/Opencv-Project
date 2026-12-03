from rest_framework.response import Response
from rest_framework.views import APIView


class HealthView(APIView):
    """Confirms that the Django server is running."""

    def get(self, request):
        return Response({"status": "ok"})
