"""
Curriculum structure, stored in the same order as the textbook:

    Semester → Unit (الوحدة) → Chapter (الفصل) → Lesson (الدرس) → Diagram
"""

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Semester(models.Model):
    number = models.PositiveSmallIntegerField(unique=True)
    title = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["number"]

    def __str__(self):
        return f"Semester {self.number}"


class Unit(models.Model):
    """الوحدة, e.g. "الوحدة 1: دراسة المادة"."""

    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name="units")
    number = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=255)

    class Meta:
        ordering = ["semester__number", "number"]
        constraints = [
            models.UniqueConstraint(fields=["semester", "number"], name="unique_unit_per_semester"),
        ]

    @property
    def full_name(self):
        return f"الوحدة {self.number}: {self.title}"

    def __str__(self):
        return self.full_name


class Chapter(models.Model):
    """الفصل, e.g. "الفصل 1: طبيعة العلم"."""

    unit = models.ForeignKey(Unit, on_delete=models.CASCADE, related_name="chapters")
    number = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=255)

    class Meta:
        ordering = ["unit__semester__number", "number"]
        constraints = [
            models.UniqueConstraint(fields=["unit", "number"], name="unique_chapter_per_unit"),
        ]

    @property
    def full_name(self):
        return f"الفصل {self.number}: {self.title}"

    def __str__(self):
        return self.full_name


class Lesson(models.Model):
    """
    الدرس, e.g. "الدرس 1: أسلوب العلم".
    A chapter's opening and review sections are stored here too (kind INTRO / REVIEW),
    because some diagrams belong to them.
    """

    class Kind(models.TextChoices):
        INTRO = "intro", "Chapter opening"
        LESSON = "lesson", "Lesson"
        REVIEW = "review", "Chapter review"

    chapter = models.ForeignKey(Chapter, on_delete=models.CASCADE, related_name="lessons")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.LESSON)
    # Only real lessons have a number; opening and review sections do not
    number = models.PositiveSmallIntegerField(null=True, blank=True)
    title = models.CharField(max_length=255)
    # Position inside the chapter: opening first, lessons, then review
    position = models.PositiveSmallIntegerField()
    # Page range in the textbook PDF, used to extract the lesson text
    start_page = models.PositiveSmallIntegerField()
    end_page = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["chapter__unit__semester__number", "chapter__number", "position"]
        constraints = [
            models.UniqueConstraint(fields=["chapter", "position"], name="unique_lesson_position"),
            models.CheckConstraint(condition=Q(end_page__gte=F("start_page")), name="lesson_pages_in_order"),
            # A real lesson must have a number; other sections must not
            models.CheckConstraint(
                condition=Q(kind="lesson", number__isnull=False) | (~Q(kind="lesson") & Q(number__isnull=True)),
                name="lesson_number_matches_kind",
            ),
        ]

    @property
    def full_name(self):
        """The name as written in the textbook, which the frontend also uses."""
        if self.kind == self.Kind.LESSON:
            return f"الدرس {self.number}: {self.title}"
        return self.title

    def __str__(self):
        return self.full_name


class Diagram(models.Model):
    """
    A diagram image extracted from the textbook.
    Diagrams from the reference pages after the last lesson have no lesson.
    """

    semester = models.ForeignKey(Semester, on_delete=models.PROTECT, related_name="diagrams")
    # PROTECT: a lesson that still has diagrams cannot be deleted by accident
    lesson = models.ForeignKey(
        Lesson, on_delete=models.PROTECT, related_name="diagrams", null=True, blank=True
    )
    # PDF page the diagram was cropped from (also in the file name)
    page_number = models.PositiveSmallIntegerField()
    description = models.TextField(blank=True)
    image_filename = models.CharField(max_length=255)
    # Relative web path, e.g. "output_diagrams_sem1/diagram_page_45_diag_01.png"
    image_path = models.CharField(max_length=500)
    resolution = models.CharField(max_length=50, blank=True)
    is_useful_for_questions = models.BooleanField(default=True)
    is_suitable_for_labeling = models.BooleanField(default=False)
    suitability_reason = models.TextField(blank=True)
    # Pin number → correct label, e.g. {"1": "القلب", "2": "الرئة"}
    masked_labels = models.JSONField(null=True, blank=True)
    # Not auto_now_add, so imported rows can keep their original dates
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["semester", "image_filename"], name="unique_diagram_file_per_semester"),
        ]

    def clean(self):
        """Runs in the admin and in full_clean(): the lesson must be in the same semester."""
        if self.lesson_id and self.semester_id and self.lesson.chapter.unit.semester_id != self.semester_id:
            raise ValidationError({"lesson": "This lesson belongs to a different semester."})

    def __str__(self):
        return self.image_filename
