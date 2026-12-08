"""
Load the table of contents from tutor/data/curriculum.json into the database.

    python manage.py import_curriculum

Safe to run many times: existing rows are updated, never duplicated.
"""

import json
import re
from collections import defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from tutor.models import Chapter, Lesson, Semester, Unit
from tutor.page_ranges import overlap_errors

DEFAULT_FILE = Path(__file__).resolve().parents[2] / "data" / "curriculum.json"

# "الوحدة 1: دراسة المادة" → number 1, title "دراسة المادة"
UNIT_RE = re.compile(r"^الوحدة\s+(\d+)\s*:\s*(.+)$")
CHAPTER_RE = re.compile(r"^الفصل\s+(\d+)\s*:\s*(.+)$")
LESSON_RE = re.compile(r"^الدرس\s+(\d+)\s*:\s*(.+)$")
INTRO_PREFIX = "افتتاحية"
REVIEW_PREFIX = "استقصاء"


def split_name(pattern, name):
    """Split a numbered name into (number, title), or stop with a clear error."""
    match = pattern.match(name.strip())
    if not match:
        raise CommandError(f"Unexpected name format: {name!r}")
    return int(match.group(1)), match.group(2).strip()


def parse_lesson(name):
    """Return (kind, number, title) for a lesson, opening or review entry."""
    name = name.strip()
    if name.startswith("الدرس"):
        number, title = split_name(LESSON_RE, name)
        return Lesson.Kind.LESSON, number, title
    if name.startswith(INTRO_PREFIX):
        return Lesson.Kind.INTRO, None, name
    if name.startswith(REVIEW_PREFIX):
        return Lesson.Kind.REVIEW, None, name
    raise CommandError(f"Cannot tell the kind of lesson: {name!r}")


class Command(BaseCommand):
    help = "Import semesters, units, chapters and lessons from a JSON file."

    def add_arguments(self, parser):
        parser.add_argument("--file", type=Path, default=DEFAULT_FILE, help="Path to the curriculum JSON file")

    def handle(self, *args, **options):
        path = options["file"]
        if not path.exists():
            raise CommandError(f"File not found: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))

        counts = {"created": 0, "updated": 0}

        def save(model, lookup, defaults):
            obj, created = model.objects.update_or_create(**lookup, defaults=defaults)
            counts["created" if created else "updated"] += 1
            return obj

        # All or nothing: if any row fails, nothing is saved
        with transaction.atomic():
            for sem in data["semesters"]:
                semester = save(Semester, {"number": sem["number"]}, {"title": sem.get("title", "")})

                for unit_data in sem["units"]:
                    number, title = split_name(UNIT_RE, unit_data["name"])
                    unit = save(Unit, {"semester": semester, "number": number}, {"title": title})

                    for chapter_data in unit_data["chapters"]:
                        number, title = split_name(CHAPTER_RE, chapter_data["name"])
                        chapter = save(Chapter, {"unit": unit, "number": number}, {"title": title})

                        # position follows the order in the file: opening, lessons, review
                        for position, lesson_data in enumerate(chapter_data["lessons"], start=1):
                            kind, number, title = parse_lesson(lesson_data["name"])
                            save(
                                Lesson,
                                {"chapter": chapter, "position": position},
                                {
                                    "kind": kind,
                                    "number": number,
                                    "title": title,
                                    "start_page": lesson_data["start_page"],
                                    "end_page": lesson_data["end_page"],
                                },
                            )

            # Still inside the transaction: if pages overlap, raising here undoes the whole import
            lessons_by_semester = defaultdict(list)
            for lesson in Lesson.objects.select_related("chapter__unit__semester"):
                lessons_by_semester[lesson.chapter.unit.semester.number].append(lesson)
            errors = overlap_errors(lessons_by_semester)
            if errors:
                raise CommandError("Page ranges overlap, nothing was saved:\n  " + "\n  ".join(errors))

        self.stdout.write(self.style.SUCCESS(
            f"Done. Created {counts['created']}, updated {counts['updated']}. "
            f"Totals: {Semester.objects.count()} semesters, {Unit.objects.count()} units, "
            f"{Chapter.objects.count()} chapters, {Lesson.objects.count()} lessons."
        ))
