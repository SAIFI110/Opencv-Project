from django.contrib import admin
from django.utils.html import format_html

from .models import Chapter, Diagram, Lesson, Semester, Unit


@admin.register(Semester)
class SemesterAdmin(admin.ModelAdmin):
    list_display = ["number", "title"]


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    list_display = ["full_name", "semester"]
    list_filter = ["semester"]


@admin.register(Chapter)
class ChapterAdmin(admin.ModelAdmin):
    list_display = ["full_name", "unit"]
    list_filter = ["unit__semester"]


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ["full_name", "kind", "chapter", "start_page", "end_page"]
    list_filter = ["kind", "chapter__unit__semester"]
    search_fields = ["title"]


@admin.register(Diagram)
class DiagramAdmin(admin.ModelAdmin):
    list_display = [
        "id", "thumbnail", "image_filename", "semester", "page_number", "lesson",
        "is_useful_for_questions", "is_suitable_for_labeling",
    ]
    list_filter = [
        "semester",
        "lesson__kind",
        ("lesson", admin.EmptyFieldListFilter),  # "Empty" = back-page diagrams with no lesson
        "is_useful_for_questions",
        "is_suitable_for_labeling",
    ]
    search_fields = ["image_filename", "description"]
    # A dropdown of every lesson is slow; this shows a search box instead
    raw_id_fields = ["lesson"]

    @admin.display(description="Preview")
    def thumbnail(self, obj):
        return format_html('<img src="/{}" style="height:48px">', obj.image_path)
