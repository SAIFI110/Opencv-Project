from rest_framework.test import APITestCase

from tutor.models import Chapter, Diagram, Lesson, Semester, Unit

URL = "/api/curriculum"
FASTAPI_LESSON_KEYS = {
    "lesson_name", "start_page", "end_page", "has_diagrams", "diagram_count", "has_labeling", "labeling_count",
}


class CurriculumApiTests(APITestCase):
    """
    Test data, semester 1:
      Unit 1 → Chapter 1: opening, lesson 1, lesson 2, review
             → Chapter 2: lesson 1
      Unit 2 → Chapter 3: opening only (so unit 2 must not appear)
    """

    @classmethod
    def setUpTestData(cls):
        cls.sem1 = Semester.objects.create(number=1, title="Semester one")
        Semester.objects.create(number=2, title="Semester two")
        unit1 = Unit.objects.create(semester=cls.sem1, number=1, title="دراسة المادة")
        unit2 = Unit.objects.create(semester=cls.sem1, number=2, title="المادة والطاقة")
        ch1 = Chapter.objects.create(unit=unit1, number=1, title="طبيعة العلم")
        ch2 = Chapter.objects.create(unit=unit1, number=2, title="المخاليط والمحاليل")
        ch3 = Chapter.objects.create(unit=unit2, number=3, title="حالات المادة")

        cls.intro = Lesson.objects.create(chapter=ch1, kind="intro", title="افتتاحية", position=1, start_page=8, end_page=13)
        # Created out of order on purpose: the API must still return textbook order
        cls.lesson2 = Lesson.objects.create(chapter=ch1, number=2, title="حل المشكلات", position=3, start_page=22, end_page=27)
        cls.lesson1 = Lesson.objects.create(chapter=ch1, number=1, title="أسلوب العلم", position=2, start_page=14, end_page=21)
        Lesson.objects.create(chapter=ch1, kind="review", title="استقصاء", position=4, start_page=28, end_page=33)
        cls.ch2_lesson = Lesson.objects.create(chapter=ch2, number=1, title="المحاليل", position=1, start_page=38, end_page=47)
        Lesson.objects.create(chapter=ch3, kind="intro", title="افتتاحية", position=1, start_page=66, end_page=69)

        def diagram(n, lesson, useful=True, labeling=False, labels=None):
            Diagram.objects.create(
                semester=cls.sem1, lesson=lesson, page_number=n, image_filename=f"d{n}.png", image_path=f"x/d{n}.png",
                is_useful_for_questions=useful, is_suitable_for_labeling=labeling, masked_labels=labels,
            )

        diagram(1, cls.lesson1, labeling=True, labels={"1": "القلب"})  # counts for both
        diagram(2, cls.lesson1)                                        # counts for diagrams only
        diagram(3, cls.lesson1, useful=False)                          # not useful: no count
        diagram(4, cls.lesson1, labeling=True, labels=None)            # labeling but no pins: no labeling count
        diagram(5, cls.intro, labeling=True, labels={"1": "x"})        # opening section: never counted
        diagram(6, None, labeling=True, labels={"1": "x"})             # back page: never counted

    def get(self, params=""):
        return self.client.get(URL + params)

    def test_keys_match_fastapi_plus_two_new_lesson_keys(self):
        data = self.get("?semester=1").json()
        self.assertEqual(set(data), {"semester", "title", "units", "total_diagrams", "total_labeling_diagrams"})
        self.assertEqual(set(data["units"][0]), {"unit_name", "chapter_name", "lessons"})
        self.assertEqual(set(data["units"][0]["lessons"][0]), FASTAPI_LESSON_KEYS | {"id", "chapter_name"})

    def test_only_real_lessons_in_textbook_order(self):
        data = self.get("?semester=1").json()
        self.assertEqual(data["semester"], 1)
        self.assertEqual(data["title"], "Semester one")
        self.assertEqual([u["unit_name"] for u in data["units"]], ["الوحدة 1: دراسة المادة"])  # unit 2 has no real lessons
        names = [l["lesson_name"] for l in data["units"][0]["lessons"]]
        self.assertEqual(names, ["الدرس 1: أسلوب العلم", "الدرس 2: حل المشكلات", "الدرس 1: المحاليل"])

    def test_chapter_names(self):
        unit = self.get("?semester=1").json()["units"][0]
        self.assertEqual(unit["chapter_name"], "الفصل 1: طبيعة العلم")  # first chapter, as in FastAPI
        self.assertEqual(unit["lessons"][2]["chapter_name"], "الفصل 2: المخاليط والمحاليل")  # its own chapter
        self.assertEqual(unit["lessons"][2]["id"], self.ch2_lesson.id)

    def test_counts_ignore_unused_diagrams(self):
        data = self.get("?semester=1").json()
        first, second, _ = data["units"][0]["lessons"]
        self.assertEqual((first["diagram_count"], first["has_diagrams"]), (3, True))
        self.assertEqual((first["labeling_count"], first["has_labeling"]), (1, True))
        self.assertEqual((second["diagram_count"], second["has_diagrams"]), (0, False))
        self.assertEqual((first["start_page"], first["end_page"]), (14, 21))
        # Totals count real lessons only: diagrams 5 and 6 are left out
        self.assertEqual(data["total_diagrams"], 3)
        self.assertEqual(data["total_labeling_diagrams"], 1)

    def test_semester_defaults_to_1(self):
        self.assertEqual(self.get().json()["semester"], 1)
        # DRF treats an empty query value like a missing one
        self.assertEqual(self.get("?semester=").json()["semester"], 1)

    def test_semester_without_lessons_is_empty_not_an_error(self):
        response = self.get("?semester=2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["units"], [])

    def test_invalid_semester_returns_400(self):
        for value in ("abc", "0", "-1", "1.5"):
            with self.subTest(value=value):
                response = self.get(f"?semester={value}")
                self.assertEqual(response.status_code, 400)
                self.assertIn("semester", response.json())

    def test_unknown_semester_returns_404(self):
        response = self.get("?semester=9")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Semester 9 not found."})

    def test_uses_two_queries(self):
        with self.assertNumQueries(2):  # the semester, then all lessons with counts
            self.get("?semester=1")
