"""Offline tests of coach.agent: number reading and checking, dates, disclaimer,
and the loop itself with a scripted fake model (no model, no InfluxDB)."""
import datetime as dt
import json
import unittest

from coach import agent


class Numbers(unittest.TestCase):
    def test_spanish_and_english_numbers(self):
        self.assertEqual(agent.numbers("5,2 km y 10.795 pasos"), [5.2, 10795.0, 10.795])
        self.assertEqual(agent.numbers("1.234,5"), [1234.5])
        self.assertEqual(agent.numbers("ritmo 5:54"), [5.0, 54.0])

    def test_unsupported(self):
        src = [{"km": 168.8, "ratio": 0.93, "pace": "5:54", "pct": -6.2, "steps": 10795}]
        self.assertEqual(agent.unsupported_numbers("168,8 km, 93 %, 5:54, 6,2 % menos, 10.795 pasos", src), [])
        self.assertEqual(agent.unsupported_numbers("unos 170 km", src), [170.0])
        self.assertEqual(agent.unsupported_numbers("3 sesiones", src), [])      # small counts pass
        self.assertEqual(agent.unsupported_numbers("un 7 % menos", src), [7.0])  # small percentages do not

    def test_dated_question(self):
        q = agent.dated_question("¿km?", dt.date(2026, 3, 18))
        self.assertIn("miércoles 2026-03-18", q)
        self.assertIn("la semana pasada: 2026-03-09 a 2026-03-15", q)
        self.assertIn("el mes pasado: 2026-02-01 a 2026-02-28", q)
        self.assertTrue(q.endswith("Pregunta: ¿km?"))

    def test_disclaimer_added_by_code(self):
        self.assertIn(agent.DISCLAIMER, agent.finalize("Descansa.", [{"tool": "readiness"}]))
        self.assertEqual(agent.finalize("168 km", [{"tool": "list_activities"}]), "168 km")

    def test_prefix_name_changes_with_model(self):
        self.assertNotEqual(agent.prefix_cache_name("a.gguf"), agent.prefix_cache_name("b.gguf"))


class FakeLlama:
    """Replays scripted model turns and records what it was sent."""
    def __init__(self, turns):
        self.turns, self.sent = list(turns), []

    def chat(self, messages, tools=None, max_tokens=400, tool_choice="auto"):
        self.sent.append((json.loads(json.dumps(messages)), tool_choice))
        msg = self.turns.pop(0)
        return {"choices": [{"message": msg}], "timings": {"prompt_n": 10, "predicted_n": 5}}

    def restore(self, name):
        return True


class FakeTools:
    def today(self):
        return dt.date(2026, 3, 18)

    def list_activities(self, start, end, sport="any"):
        return {"totals_by_sport": {"running": {"distance_km": 168.8}}, "missing": []}


def call(name, args):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": "1", "function": {"name": name, "arguments": json.dumps(args)}}]}


class Loop(unittest.TestCase):
    def test_tool_then_answer_and_first_call_required(self):
        llama = FakeLlama([call("list_activities", {"start": "2026-03-01", "end": "2026-03-18"}),
                           {"role": "assistant", "content": "Llevas 168,8 km."}])
        r = agent.ask("¿km este mes?", FakeTools(), llama)
        self.assertEqual((r["answer"], r["unsupported_numbers"], r["retried"]), ("Llevas 168,8 km.", [], 0))
        self.assertEqual([c for _, c in llama.sent], ["required", "auto"])

    def test_retry_once_then_warn(self):
        llama = FakeLlama([call("list_activities", {"start": "2026-03-01", "end": "2026-03-18"}),
                           {"role": "assistant", "content": "Unos 170 km."},
                           {"role": "assistant", "content": "Unos 171 km."}])
        r = agent.ask("¿km?", FakeTools(), llama)
        self.assertEqual((r["retried"], r["unsupported_numbers"]), (1, [171.0]))
        self.assertEqual(llama.sent[-1][1], "none")
        self.assertIn("170", llama.sent[-1][0][-1]["content"])

    def test_unusable_retry_keeps_the_first_answer(self):
        llama = FakeLlama([call("list_activities", {"start": "2026-03-01", "end": "2026-03-18"}),
                           {"role": "assistant", "content": "Unos 170 km."},
                           {"role": "assistant", "content": "<tool_call>\n<function=readiness>"}])
        r = agent.ask("¿km?", FakeTools(), llama)
        self.assertEqual((r["answer"], r["unsupported_numbers"]), ("Unos 170 km.", [170.0]))

    def test_retry_fixes(self):
        llama = FakeLlama([call("list_activities", {"start": "2026-03-01", "end": "2026-03-18"}),
                           {"role": "assistant", "content": "Unos 170 km."},
                           {"role": "assistant", "content": "168,8 km."}])
        r = agent.ask("¿km?", FakeTools(), llama)
        self.assertEqual((r["answer"], r["unsupported_numbers"]), ("168,8 km.", []))

    def test_bad_tool_comes_back_as_error(self):
        llama = FakeLlama([call("drop_database", {}), {"role": "assistant", "content": "No puedo."}])
        r = agent.ask("x", FakeTools(), llama)
        self.assertIn("unknown tool", r["steps"][0]["error"])


if __name__ == "__main__":
    unittest.main()
