"""
Serializers check incoming data and turn Python objects into JSON-ready data.
Field names match the old FastAPI responses, so static/app.js keeps working.
"""

from rest_framework import serializers


# ---------- GET /api/curriculum ----------

class CurriculumQuerySerializer(serializers.Serializer):
    """Input: ?semester=1 (optional, defaults to 1)."""

    semester = serializers.IntegerField(min_value=1, default=1)


class CurriculumLessonSerializer(serializers.Serializer):
    # Same keys and order as FastAPI...
    lesson_name = serializers.CharField(source="full_name")
    start_page = serializers.IntegerField()
    end_page = serializers.IntegerField()
    has_diagrams = serializers.SerializerMethodField()
    diagram_count = serializers.IntegerField()  # added by the selector's annotate()
    has_labeling = serializers.SerializerMethodField()
    labeling_count = serializers.IntegerField()
    # ...plus two new keys
    id = serializers.IntegerField()
    chapter_name = serializers.CharField(source="chapter.full_name")

    def get_has_diagrams(self, lesson):
        return lesson.diagram_count > 0

    def get_has_labeling(self, lesson):
        return lesson.labeling_count > 0


class CurriculumUnitSerializer(serializers.Serializer):
    unit_name = serializers.CharField(source="unit.full_name")
    chapter_name = serializers.CharField()
    lessons = CurriculumLessonSerializer(many=True)


class CurriculumSerializer(serializers.Serializer):
    semester = serializers.IntegerField(source="semester.number")
    title = serializers.CharField(source="semester.title")
    units = CurriculumUnitSerializer(many=True)
    total_diagrams = serializers.IntegerField()
    total_labeling_diagrams = serializers.IntegerField()
