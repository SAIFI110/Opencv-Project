import io
import json
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from tutor.models import Chapter, Lesson, Semester, Unit


class ImportCurriculumTests(TestCase):
    """Tests for `python manage.py import_curriculum` using the real curriculum.json."""

    def run_import(self, **options):
        # Hide the command's success message so the test output stays clean
        call_command("import_curriculum", stdout=io.StringIO(), **options)

    def run_with_data(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            self.run_import(file=path)

    def test_imports_whole_table_of_contents(self):
        self.run_import()
        self.assertEqual(Semester.objects.count(), 3)
        self.assertEqual(Unit.objects.count(), 6)
        self.assertEqual(Chapter.objects.count(), 12)
        self.assertEqual(Lesson.objects.count(), 51)
        # The introduction unit (المقدمة والتمهيد) is skipped on purpose
        self.assertFalse(Unit.objects.filter(title__contains="المقدمة").exists())

    def test_running_twice_does_not_duplicate(self):
        self.run_import()
        self.run_import()
        self.assertEqual(Lesson.objects.count(), 51)

    def test_names_are_split_and_ordered(self):
        self.run_import()
        chapter = Chapter.objects.get(unit__semester__number=1, number=1)
        self.assertEqual(chapter.title, "طبيعة العلم")
        lessons = list(chapter.lessons.all())
        self.assertEqual([l.kind for l in lessons], ["intro", "lesson", "lesson", "review"])
        self.assertEqual(lessons[1].number, 1)
        self.assertEqual(lessons[1].title, "أسلوب العلم")
        self.assertEqual(lessons[1].full_name, "الدرس 1: أسلوب العلم")
        self.assertEqual((lessons[1].start_page, lessons[1].end_page), (14, 21))

    def test_bad_name_stops_and_saves_nothing(self):
        bad = {"semesters": [{"number": 1, "units": [
            {"name": "الوحدة 1: دراسة المادة", "chapters": [
                {"name": "Chapter without Arabic prefix", "lessons": []},
            ]},
        ]}]}
        with self.assertRaises(CommandError):
            self.run_with_data(bad)
        # The transaction rolled back, so even the valid semester and unit were not saved
        self.assertEqual(Semester.objects.count(), 0)
        self.assertEqual(Unit.objects.count(), 0)

    def test_overlapping_pages_stop_and_save_nothing(self):
        overlapping = {"semesters": [{"number": 1, "units": [
            {"name": "الوحدة 1: دراسة المادة", "chapters": [
                {"name": "الفصل 1: طبيعة العلم", "lessons": [
                    {"name": "الدرس 1: أسلوب العلم", "start_page": 14, "end_page": 21},
                    {"name": "الدرس 2: حل المشكلات بطريقة علمية", "start_page": 20, "end_page": 27},
                ]},
            ]},
        ]}]}
        with self.assertRaisesMessage(CommandError, "overlap"):
            self.run_with_data(overlapping)
        self.assertEqual(Lesson.objects.count(), 0)
