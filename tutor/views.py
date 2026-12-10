from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from tutor import selectors
from tutor.serializers import CurriculumQuerySerializer, CurriculumSerializer


class HealthView(APIView):
    """Confirms that the Django server is running."""

    def get(self, request):
        return Response({"status": "ok"})


class CurriculumView(APIView):
    """
    GET /api/curriculum?semester=1
    The semester's units and real lessons, with diagram and labeling counts.
    """

    def get(self, request):
        # 1. Check the input; invalid input → 400 with the reason
        query = CurriculumQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        number = query.validated_data["semester"]

        # 2. Load the data; unknown semester → 404
        semester = selectors.get_semester(number)
        if semester is None:
            raise NotFound(f"Semester {number} not found.")
        curriculum = selectors.get_curriculum(semester)

        # 3. Shape it as JSON
        return Response(CurriculumSerializer(curriculum).data)
