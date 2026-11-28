import tempfile
import unittest
from pathlib import Path

from signal_review import data, experiments as E, meta

TECH = "Ставлю заявку в приоритет: мастер придёт завтра с 10 до 12 и позвонит за час, а в 12:30 я сам проверю и перезвоню вам"
HYP = "Клиент легче соглашается на решение, если слышит точный срок и обещание перезвонить"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = E.STATE
        E.STATE = Path(self.tmp.name) / "state.json"
        E.reset()

    def tearDown(self):
        E.STATE = self.old
        self.tmp.cleanup()

    def new(self, **kw):
        body = {"role": "supervisor", "segments": ["tech_loyal"], "phrase": TECH, "hypothesis": HYP, "days": 6, "blockDays": 2} | kw
        return E.create(body)


class Design(Base):
    def test_only_supervisor_or_rop(self):
        with self.assertRaises(E.Forbidden):
            self.new(role="manager")
        e = self.new()
        with self.assertRaises(E.Forbidden):
            E.start(e["id"], {"role": "manager"})

    def test_phrase_checked_against_catalog(self):
        self.assertEqual(E.check_phrase("Будет 700 ₽ в месяц, экономия 600 ₽ за год"), [])
        self.assertTrue(E.check_phrase("Будет 690 рублей в месяц"))
        self.assertTrue(E.check_phrase("Скидка 20% на год"))
        self.assertTrue(E.check_phrase("За дни без связи начислю компенсацию"))
        with self.assertRaises(E.Invalid):
            self.new(phrase="Возьмите роутер в аренду за 99 рублей")

    def test_start_blocked_by_design_errors(self):
        e = self.new(hypothesis="коротко", days=2, blockDays=1, managers=["Ольга Т.", "Денис В."])
        chk = E.design_checks(e)
        self.assertEqual(len(chk["errors"]), 3)  # гипотеза, менеджеров меньше 4, объём
        with self.assertRaises(E.Invalid):
            E.start(e["id"], {"role": "rop", "day": "2026-11-23"})
        self.assertEqual(E.X["experiments"][0]["status"], "draft")

    def test_overlapping_tests_on_same_clients_blocked(self):
        a = self.new()
        E.start(a["id"], {"role": "rop", "day": "2026-11-23"})
        b = self.new(phrase="Сначала проверю платёж и аварии по вашему адресу, потом подскажу, что делать")
        with self.assertRaises(E.Invalid) as cm:
            E.start(b["id"], {"role": "rop", "day": "2026-11-25"})
        self.assertIn("пересекается", str(cm.exception))
        c = self.new(segments=["price"], phrase="Сразу назову полную стоимость: 325 рублей по акции, потом 750", days=8)
        E.start(c["id"], {"role": "rop", "day": "2026-11-25"})  # другой тип клиента — можно

    def test_passport_frozen_and_schedule_balanced(self):
        e = self.new()
        E.start(e["id"], {"role": "rop", "day": "2026-11-23", "author": "РОП"})
        p = E.X["experiments"][0]["passport"]
        self.assertIn("team.json", p["baseline"])
        self.assertIn("2026-11-23", p["dates"])
        first = [r["arms"][0] for r in E.schedule(e)["rows"]]
        self.assertEqual(first.count("A"), first.count("B"))
        self.assertTrue(all(r["arms"][:2] != r["arms"][2:4] for r in E.schedule(e)["rows"]))


class Analysis(Base):
    def test_stratified_math(self):
        r = E.stratified([(30, 100, 20, 100), (30, 100, 20, 100)])
        self.assertAlmostEqual(r["diff"], 0.1)
        self.assertLess(r["p"], 0.05)
        self.assertEqual(E.stratified([(5, 10, 0, 0)])["strata"], 0)

    def test_simulated_effect_recovered(self):
        e = self.new()
        E.start(e["id"], {"role": "rop", "day": "2026-11-23"})
        E.simulate(e, 100, true_effect=0.10)
        a = E.analyze(e)
        self.assertEqual(a["status"], "b_wins")
        self.assertAlmostEqual(a["phraseEffect"], 0.10, delta=0.05)
        E.simulate(e, 100, true_effect=0.0)
        self.assertIn(E.analyze(e)["status"], ("no_diff", "collecting"))

    def test_real_dialog_ingested_from_analysis(self):
        e = self.new(managers=["Ольга Т.", "Денис В.", "Алексей П.", "Карина М."])
        E.start(e["id"], {"role": "rop", "day": "2026-11-23"})
        d = next(x for x in data.dialogs() if x["id"] == "D-1051")
        ev = E.ingest(d, meta.analyze(d, "local"))
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["segment"], "tech_loyal")
        self.assertEqual(ev[0]["date"], "2026-11-27")
        self.assertEqual(E.ingest(d, meta.analyze(d, "local")), [])  # повторный разбор не дублирует


class Innovations(Base):
    def test_strong_manager_phrase_tested_on_others_and_credited(self):
        an = {d["id"]: meta.analyze(d, "local") for d in data.dialogs()}
        inn = E.innovations(an)
        self.assertTrue(inn)
        self.assertFalse(any(x["eligible"] for x in inn if x["manager"] == "Игорь С."))
        x = next(i for i in inn if i["eligible"] and i["segment"] == "tech_loyal" and not E.check_phrase(i["phrase"]))
        e = self.new(phrase=x["phrase"], originManager=x["manager"], days=6,
                     managers=["Ольга Т.", "Денис В.", "Алексей П.", "Карина М.", x["manager"]])
        self.assertNotIn(x["manager"], e["managers"])
        E.start(e["id"], {"role": "rop", "day": "2026-11-23"})
        E.simulate(e, 100, true_effect=0.12)
        E.finish(e["id"], {"role": "rop"})
        self.assertEqual(E.X["credits"][0]["manager"], x["manager"])
        self.assertEqual(E.X["standards"][0]["author"], x["manager"])


if __name__ == "__main__":
    unittest.main()
