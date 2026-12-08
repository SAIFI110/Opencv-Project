"""
Copy diagrams from the old MySQL table `diagram_metadata` into PostgreSQL.

    python manage.py import_diagrams            # validate, then import
    python manage.py import_diagrams --dry-run  # validate only, write nothing

Phase 1 (validate) reads everything and collects ALL problems.
Phase 2 (write) runs only when there are no errors, inside one transaction.
Temporary: this command is deleted together with MySQL at the end of the migration.
"""

import json
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timezone as dt_timezone

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.management.color import no_style
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from tutor.models import Diagram, Lesson, Semester
from tutor.page_ranges import describe, overlap_errors

FILENAME_RE = re.compile(r"^diagram_page_(\d+)_diag_(\d+)\.png$")
# Names extract_diagrams.py gave to diagrams outside every TOC range
BACK_PAGE_NAMES = ("الوحدة العامة", "الفصل العام", "الدرس العام")
FLAGS = {"YES": True, "NO": False, None: False, "": False}

COLUMNS = (
    "id, semester, unit, chapter, lesson, description, image_filename, image_path, resolution, "
    "is_suitable_for_labeling, is_useful_for_questions, suitability_reason, masked_labels_json, created_at"
)


@dataclass
class Report:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


@dataclass
class Planned:
    """One MySQL row that passed validation, converted and ready to save."""

    id: int
    group: str  # "lesson", "intro", "review" or "back page"
    values: dict


def fetch_rows():
    """Read all rows from MySQL (settings from the DB_* lines in .env)."""
    import pymysql  # imported here so the rest of the project never needs it

    conn = pymysql.connect(
        host=os.environ.get("DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        database=os.environ["DB_NAME"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT {COLUMNS} FROM diagram_metadata ORDER BY id")
            return cur.fetchall()
    finally:
        conn.close()


def clean_text(value):
    return (value or "").strip()


def parse_flag(row, column, report):
    value = row.get(column)
    value = value.strip() if isinstance(value, str) else value
    if value not in FLAGS:
        report.errors.append(f"id {row['id']}: {column} has unknown value {value!r} (expected YES, NO or empty)")
        return None
    return FLAGS[value]


def parse_labels(row, report):
    raw = row.get("masked_labels_json")
    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            report.errors.append(f"id {row['id']}: masked_labels_json is not valid JSON ({exc})")
            return None
    if not isinstance(raw, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in raw.items()):
        report.errors.append(f"id {row['id']}: masked_labels_json must look like {{\"1\": \"label\"}}, got {raw!r}")
        return None
    if not raw:
        report.warnings.append(f"id {row['id']}: masked_labels_json is empty, stored as no labels")
        return None
    return raw


def find_lesson(row, page, lessons, report):
    """
    Return (ok, lesson). lesson is None for a back-page diagram.
    ok is False when the row has an error (already added to the report).
    """
    rid, name = row["id"], row["image_filename"]
    matches = [l for l in lessons if l.start_page <= page <= l.end_page]

    if len(matches) > 1:
        options = "; ".join(describe(l) for l in matches)
        report.errors.append(f"id {rid}: page {page} of {name} is ambiguous, it fits {len(matches)} lessons: {options}")
        return False, None

    if not matches:
        first = min(l.start_page for l in lessons)
        last = max(l.end_page for l in lessons)
        if page < first:
            report.errors.append(f"id {rid}: page {page} of {name} is before the first lesson (page {first})")
            return False, None
        if page <= last:
            report.errors.append(f"id {rid}: page {page} of {name} is in a gap between lessons")
            return False, None
        lesson = None  # after the last lesson: a back-page diagram
    else:
        lesson = matches[0]

    # Cross-check with the names MySQL stored at extraction time
    stored = (clean_text(row.get("unit")), clean_text(row.get("chapter")), clean_text(row.get("lesson")))
    expected = BACK_PAGE_NAMES if lesson is None else (
        lesson.chapter.unit.full_name, lesson.chapter.full_name, lesson.full_name
    )
    if stored != expected:
        report.errors.append(
            f"id {rid}: page {page} belongs to {' / '.join(expected)}, but MySQL says {' / '.join(stored)}"
        )
        return False, None
    return True, lesson


def validate(rows):
    """Phase 1: check every row, write nothing. Returns (planned rows, report)."""
    report = Report()
    semesters = {s.number: s for s in Semester.objects.all()}

    lessons_by_semester = defaultdict(list)
    for lesson in Lesson.objects.select_related("chapter__unit__semester"):
        lessons_by_semester[lesson.chapter.unit.semester.number].append(lesson)
    # Overlapping lessons make every page lookup unreliable, so check them first
    report.errors.extend(overlap_errors(lessons_by_semester))

    existing_by_file = {(d.semester.number, d.image_filename): d.id for d in Diagram.objects.select_related("semester")}
    existing_by_id = {d_id: key for key, d_id in existing_by_file.items()}
    seen_files = {}
    planned = []

    for row in rows:
        rid = row["id"]
        errors_before = len(report.errors)
        filename = clean_text(row.get("image_filename"))
        sem_number = row.get("semester")

        semester = semesters.get(sem_number)
        if semester is None:
            report.errors.append(f"id {rid}: semester {sem_number!r} does not exist (run import_curriculum first)")
        elif not lessons_by_semester.get(sem_number):
            report.errors.append(f"id {rid}: semester {sem_number} has no lessons (run import_curriculum first)")

        match = FILENAME_RE.match(filename)
        page = int(match.group(1)) if match else 0
        if page < 1:
            report.errors.append(f"id {rid}: cannot read a page number from {filename!r}")

        # Duplicates inside MySQL
        key = (sem_number, filename)
        if key in seen_files:
            report.errors.append(f"id {rid}: same file as id {seen_files[key]} ({filename}, semester {sem_number})")
        seen_files.setdefault(key, rid)

        # Conflicts with diagrams already in PostgreSQL
        owner = existing_by_file.get(key)
        if owner is not None and owner != rid:
            report.errors.append(f"id {rid}: {filename} (semester {sem_number}) is already diagram id {owner} in PostgreSQL")
        old_key = existing_by_id.get(rid)
        if old_key is not None and old_key != key:
            report.errors.append(f"id {rid}: is {old_key[1]} (semester {old_key[0]}) in PostgreSQL but {filename} in MySQL")

        useful = parse_flag(row, "is_useful_for_questions", report)
        labeling = parse_flag(row, "is_suitable_for_labeling", report)
        labels = parse_labels(row, report)

        lesson = None
        if len(report.errors) == errors_before:  # only look up the lesson for an otherwise valid row
            _, lesson = find_lesson(row, page, lessons_by_semester[sem_number], report)
        if len(report.errors) > errors_before:
            continue

        image_path = clean_text(row.get("image_path")).replace("\\", "/").lstrip("/")
        if not (settings.BASE_DIR / image_path).is_file():
            report.warnings.append(f"id {rid}: image not found on disk: {image_path}")
        if labels and not (settings.BASE_DIR / f"labeling_sem{sem_number}" / filename).is_file():
            report.warnings.append(f"id {rid}: labeling image not found: labeling_sem{sem_number}/{filename}")

        created_at = row.get("created_at") or timezone.now()
        if timezone.is_naive(created_at):
            created_at = timezone.make_aware(created_at, dt_timezone.utc)  # MySQL stored UTC without a zone

        planned.append(Planned(
            id=rid,
            group="back page" if lesson is None else lesson.kind,
            values={
                "semester": semester,
                "lesson": lesson,
                "page_number": page,
                "description": clean_text(row.get("description")),
                "image_filename": filename,
                "image_path": image_path,
                "resolution": clean_text(row.get("resolution")),
                "is_useful_for_questions": useful,
                "is_suitable_for_labeling": labeling,
                "suitability_reason": clean_text(row.get("suitability_reason")),
                "masked_labels": labels,
                "created_at": created_at,
            },
        ))

    stale = sorted(set(existing_by_id) - {row["id"] for row in rows})
    for d_id in stale:
        report.warnings.append(f"id {d_id}: in PostgreSQL but no longer in MySQL (kept, not deleted)")
    return planned, report


def write(planned):
    """Phase 2: save everything in one transaction, then move the ID counter."""
    with transaction.atomic():
        for item in planned:
            try:
                with transaction.atomic():  # savepoint, so the error message can name the row
                    Diagram.objects.update_or_create(id=item.id, defaults=item.values)
            except IntegrityError as exc:
                raise CommandError(f"Database rejected diagram id {item.id}, nothing was saved: {exc}") from exc

    # Last step on purpose: a rollback cannot undo a sequence change in PostgreSQL
    with connection.cursor() as cursor:
        for sql in connection.ops.sequence_reset_sql(no_style(), [Diagram]):
            cursor.execute(sql)


class Command(BaseCommand):
    help = "Import diagrams from the old MySQL diagram_metadata table."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Validate and report only, write nothing")

    def handle(self, *args, **options):
        rows = fetch_rows()
        self.stdout.write(f"Validating {len(rows)} diagrams from MySQL...")
        planned, report = validate(rows)

        self.stdout.write(f"\nWARNINGS ({len(report.warnings)})")
        for message in report.warnings:
            self.stdout.write(self.style.WARNING(f"  {message}"))
        self.stdout.write(f"\nERRORS ({len(report.errors)})")
        for message in report.errors:
            self.stdout.write(self.style.ERROR(f"  {message}"))

        if report.errors:
            raise CommandError(f"{len(report.errors)} errors found. Nothing was written.")

        groups = Counter(item.group for item in planned)
        self.stdout.write("\nSummary:")
        for name in ("lesson", "intro", "review", "back page"):
            self.stdout.write(f"  {name:<10} {groups[name]}")
        self.stdout.write(f"  {'total':<10} {len(planned)}")

        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS("\nDry run: nothing was written."))
            return

        write(planned)
        highest = max((item.id for item in planned), default=0)
        self.stdout.write(self.style.SUCCESS(f"\nSaved {len(planned)} diagrams. ID counter set after {highest}."))
