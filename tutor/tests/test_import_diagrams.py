import io
from datetime import datetime, timezone as dt_timezone
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from tutor.management.commands.import_diagrams import validate, write
from tutor.models import Chapter, Diagram, Lesson, Semester, Unit


BACK_PAGE = {"unit": "الوحدة العامة", "chapter": "الفصل العام", "lesson": "الدرس العام"}


def mysql_row(**changes):
    """A row shaped like MySQL's diagram_metadata. Default: page 15, lesson 1 of chapter 1."""
    row = {
        "id": 1,
        "semester": 1,
        "unit": "الوحدة 1: دراسة المادة",
        "chapter": "الفصل 1: طبيعة العلم",
        "lesson": "الدرس 1: أسلوب العلم",
        "description": "  A diagram  ",
        "image_filename": "diagram_page_15_diag_01.png",
        "image_path": "\\output_diagrams_sem1\\diagram_page_15_diag_01.png",
        "resolution": "100x100",
        "is_suitable_for_labeling": "NO",
        "is_useful_for_questions": "YES",
        "suitability_reason": None,
        "masked_labels_json": None,
        "created_at": datetime(2026, 1, 1, 12, 0),
    }
    row.update(changes)
    return row


def page_row(page, **changes):
    name = f"diagram_page_{page}_diag_01.png"
    return mysql_row(image_filename=name, image_path=f"output_diagrams_sem1/{name}", **changes)


class ImportDiagramsTests(TestCase):
    """
    Tests for import_diagrams without MySQL: validate() and write() get rows directly.
    Pages in the test curriculum (semester 1):
        8-13 opening | 14-21 lesson 1 | 22-25 review | 26-29 GAP | 30-35 chapter 2 lesson 1 | 36+ back pages
    """

    @classmethod
    def setUpTestData(cls):
        cls.semester = Semester.objects.create(number=1)
        unit = Unit.objects.create(semester=cls.semester, number=1, title="دراسة المادة")
        cls.chapter1 = Chapter.objects.create(unit=unit, number=1, title="طبيعة العلم")
        cls.chapter2 = Chapter.objects.create(unit=unit, number=2, title="المخاليط والمحاليل")
        Lesson.objects.create(chapter=cls.chapter1, kind="intro", title="افتتاحية الفصل والتهيئة للقراءة", position=1, start_page=8, end_page=13)
        cls.lesson1 = Lesson.objects.create(chapter=cls.chapter1, number=1, title="أسلوب العلم", position=2, start_page=14, end_page=21)
        Lesson.objects.create(chapter=cls.chapter1, kind="review", title="استقصاء ومراجعة الفصل", position=3, start_page=22, end_page=25)
        Lesson.objects.create(chapter=cls.chapter2, number=1, title="المحاليل والذائبية", position=1, start_page=30, end_page=35)

    def assertError(self, rows, text):
        planned, report = validate(rows)
        self.assertTrue(any(text in e for e in report.errors), f"no error containing {text!r} in {report.errors}")
        return planned, report

    # --- finding the lesson by page ---

    def test_page_inside_a_lesson(self):
        planned, report = validate([mysql_row()])
        self.assertEqual(report.errors, [])
        self.assertEqual(planned[0].values["lesson"], self.lesson1)
        self.assertEqual(planned[0].values["page_number"], 15)
        self.assertEqual(planned[0].group, "lesson")

    def test_page_inside_an_opening_section(self):
        planned, report = validate([page_row(10, lesson="افتتاحية الفصل والتهيئة للقراءة")])
        self.assertEqual(report.errors, [])
        self.assertEqual(planned[0].group, "intro")

    def test_page_after_last_lesson_is_back_page(self):
        planned, report = validate([page_row(40, **BACK_PAGE)])
        self.assertEqual(report.errors, [])
        self.assertIsNone(planned[0].values["lesson"])
        self.assertEqual(planned[0].values["semester"], self.semester)
        self.assertEqual(planned[0].group, "back page")

    def test_page_before_first_lesson_is_error(self):
        planned, _ = self.assertError([page_row(5, **BACK_PAGE)], "before the first lesson")
        self.assertEqual(planned, [])

    def test_page_in_gap_is_error(self):
        self.assertError([page_row(27, **BACK_PAGE)], "gap between lessons")

    def test_missing_page_number_is_error_not_back_page(self):
        planned, _ = self.assertError([mysql_row(image_filename="diagram_45.png")], "cannot read a page number")
        self.assertEqual(planned, [])
        self.assertError([mysql_row(image_filename="diagram_page_0_diag_01.png")], "cannot read a page number")

    def test_overlapping_lessons_make_page_ambiguous(self):
        Lesson.objects.create(chapter=self.chapter2, number=2, title="متداخل", position=2, start_page=33, end_page=38)
        self.assertError([page_row(34, chapter="الفصل 2: المخاليط والمحاليل", lesson="الدرس 1: المحاليل والذائبية")], "ambiguous")
        self.assertError([], "lessons overlap")

    def test_name_disagreeing_with_page_is_error(self):
        self.assertError([mysql_row(lesson="الدرس 2: حل المشكلات بطريقة علمية")], "but MySQL says")

    # --- invalid data ---

    def test_unknown_semester_is_error(self):
        self.assertError([mysql_row(semester=9)], "semester 9 does not exist")

    def test_unknown_flag_is_error(self):
        self.assertError([mysql_row(is_useful_for_questions="MAYBE")], "unknown value")

    def test_invalid_labels_are_error(self):
        self.assertError([mysql_row(masked_labels_json="{not json")], "not valid JSON")
        self.assertError([mysql_row(masked_labels_json='["القلب"]')], "must look like")

    # --- unique file name conflicts ---

    def test_duplicate_file_inside_mysql_is_error(self):
        self.assertError([mysql_row(id=1), mysql_row(id=2)], "same file as id 1")

    def test_file_already_used_by_other_id_in_postgres_is_error(self):
        write(validate([mysql_row(id=50)])[0])
        self.assertError([mysql_row(id=1)], "already diagram id 50")

    def test_id_used_for_other_file_in_postgres_is_error(self):
        write(validate([mysql_row(id=50)])[0])
        self.assertError([page_row(16, id=50)], "in PostgreSQL but")

    # --- warnings ---

    def test_missing_image_is_only_warning(self):
        planned, report = validate([mysql_row()])
        self.assertEqual(report.errors, [])
        self.assertTrue(any("image not found" in w for w in report.warnings))
        self.assertEqual(len(planned), 1)

    def test_diagram_no_longer_in_mysql_is_warning_and_kept(self):
        write(validate([mysql_row(id=50)])[0])
        _, report = validate([page_row(16, id=51)])
        self.assertTrue(any("id 50: in PostgreSQL but no longer in MySQL" in w for w in report.warnings))
        self.assertTrue(Diagram.objects.filter(id=50).exists())

    # --- conversion and writing ---

    def test_values_are_converted(self):
        planned, _ = validate([mysql_row(masked_labels_json='{"1": "القلب"}', is_suitable_for_labeling="YES")])
        values = planned[0].values
        self.assertEqual(values["masked_labels"], {"1": "القلب"})
        self.assertIs(values["is_useful_for_questions"], True)
        self.assertIs(values["is_suitable_for_labeling"], True)
        self.assertEqual(values["image_path"], "output_diagrams_sem1/diagram_page_15_diag_01.png")
        self.assertEqual(values["description"], "A diagram")
        self.assertEqual(values["suitability_reason"], "")
        self.assertEqual(values["created_at"], datetime(2026, 1, 1, 12, 0, tzinfo=dt_timezone.utc))

    def test_rerun_updates_instead_of_duplicating(self):
        write(validate([mysql_row(id=50)])[0])
        write(validate([mysql_row(id=50, description="New text")])[0])
        self.assertEqual(Diagram.objects.count(), 1)
        self.assertEqual(Diagram.objects.get(id=50).description, "New text")

    def test_id_counter_moves_past_imported_ids(self):
        write(validate([mysql_row(id=300)])[0])
        new = Diagram.objects.create(semester=self.semester, page_number=16, image_filename="new.png", image_path="x/new.png")
        self.assertGreater(new.id, 300)

    # --- the whole command ---

    def run_command(self, rows, **options):
        with patch("tutor.management.commands.import_diagrams.fetch_rows", return_value=rows):
            call_command("import_diagrams", stdout=io.StringIO(), **options)

    def test_command_with_any_error_writes_nothing(self):
        with self.assertRaisesMessage(CommandError, "Nothing was written"):
            self.run_command([mysql_row(id=1), page_row(27, id=2, **BACK_PAGE)])
        self.assertEqual(Diagram.objects.count(), 0)

    def test_dry_run_writes_nothing(self):
        self.run_command([mysql_row()], dry_run=True)
        self.assertEqual(Diagram.objects.count(), 0)

    def test_command_imports_valid_rows(self):
        self.run_command([mysql_row(id=1), page_row(40, id=2, **BACK_PAGE)])
        self.assertEqual(Diagram.objects.count(), 2)
        self.assertIsNone(Diagram.objects.get(id=2).lesson)
