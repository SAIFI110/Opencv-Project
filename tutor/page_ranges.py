"""Helpers for the textbook page ranges stored on lessons."""


def describe(lesson):
    """A readable name that is unique: opening/review titles repeat in every chapter."""
    return f"{lesson.chapter.full_name} / {lesson.full_name} ({lesson.start_page}-{lesson.end_page})"


def find_overlaps(lessons):
    """
    Return pairs of lessons whose page ranges overlap.
    All lessons must be from the same semester (each semester has its own PDF).
    """
    overlaps = []
    furthest = None  # the lesson that reaches the highest page so far
    for lesson in sorted(lessons, key=lambda l: (l.start_page, l.end_page)):
        if furthest is not None and lesson.start_page <= furthest.end_page:
            overlaps.append((furthest, lesson))
        if furthest is None or lesson.end_page > furthest.end_page:
            furthest = lesson
    return overlaps


def overlap_errors(lessons_by_semester):
    """Turn overlaps into error messages. Input: {semester_number: [lessons]}."""
    return [
        f"Semester {number}: lessons overlap: {describe(a)} and {describe(b)}"
        for number, lessons in sorted(lessons_by_semester.items())
        for a, b in find_overlaps(lessons)
    ]
