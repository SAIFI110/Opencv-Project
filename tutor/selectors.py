"""
Read-only database queries ("selectors").
They know nothing about HTTP or JSON, so views and commands can share them.
"""

from django.db.models import Count, Q

from tutor.models import Lesson, Semester

# A diagram counts for questions / labeling only under these conditions
USEFUL_DIAGRAM = Q(diagrams__is_useful_for_questions=True)
LABELING_DIAGRAM = Q(diagrams__is_suitable_for_labeling=True, diagrams__masked_labels__isnull=False)


def get_semester(number):
    """The semester with this number, or None."""
    return Semester.objects.filter(number=number).first()


def curriculum_lessons(semester):
    """
    The semester's real lessons (no opening or review sections), in textbook order,
    each with its chapter and unit loaded and two counts added by PostgreSQL:
    diagram_count and labeling_count.
    """
    return (
        Lesson.objects
        .filter(chapter__unit__semester=semester, kind=Lesson.Kind.LESSON)
        .select_related("chapter__unit")
        .annotate(
            diagram_count=Count("diagrams", filter=USEFUL_DIAGRAM),
            labeling_count=Count("diagrams", filter=LABELING_DIAGRAM),
        )
        .order_by("chapter__unit__number", "chapter__number", "position")
    )


def get_curriculum(semester):
    """
    The semester's lessons grouped by unit, plus totals.
    A unit without real lessons is left out, like in the old FastAPI app.
    """
    units = {}  # unit id -> group; dicts keep insertion order, so textbook order is kept
    for lesson in curriculum_lessons(semester):
        unit = lesson.chapter.unit
        if unit.id not in units:
            # The unit's chapter_name is its FIRST chapter (kept for compatibility);
            # each lesson also carries its own chapter_name
            units[unit.id] = {"unit": unit, "chapter_name": lesson.chapter.full_name, "lessons": []}
        units[unit.id]["lessons"].append(lesson)

    lessons = [lesson for group in units.values() for lesson in group["lessons"]]
    return {
        "semester": semester,
        "units": list(units.values()),
        "total_diagrams": sum(l.diagram_count for l in lessons),
        "total_labeling_diagrams": sum(l.labeling_count for l in lessons),
    }
