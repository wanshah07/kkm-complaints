"""
The AI reviewers of the dashboard's Admin panel: several keys, each with a model and a reasoning level, asked in order
(Wan, 2 Jan 2027). Nothing here reaches a network.
"""
import io, json, logging, types, unittest
from unittest import mock
from tests import _paths  # noqa: F401
import evaluator, model_fallback, public_log, reviewers

GOOD = json.dumps({"verdict": "Risky", "violation_type": "Other", "violation_reason": "x", "confidence": 0.8})
KEY1, KEY2 = "sk-first-0123456789", "sk-second-0123456789"


class Err(Exception):
    def __init__(self, msg="", status=None):
        super().__init__(msg)
        self.status_code = status


def rows(*over):
    base = [{"id": "a", "name": "Main", "kind": "openai", "baseUrl": "https://one.test/v1", "model": "m1", "reasoning": "high", "key": KEY1},
            {"id": "b", "name": "Backup", "kind": "openai", "baseUrl": "https://two.test/v1", "model": "m2", "reasoning": "default", "key": KEY2}]
    for i, o in enumerate(over):
        base[i].update(o)
    return base


class Gateway:
    """Fakes openai.OpenAI. `answers` maps a model to a body, an exception, or a function of the request."""
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, api_key=None, base_url=None, **kw):
        me = self

        def create(**k):
            me.calls.append({"key": api_key, "base": base_url, **k})
            out = me.answers[k["model"]]
            out = out(k) if callable(out) and not isinstance(out, type) else out
            if isinstance(out, Exception):
                raise out
            msg = types.SimpleNamespace(content=out)
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg, finish_reason="stop")], usage=None)
        return types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create)))

    def models(self):
        return [c["model"] for c in self.calls]


class Base(unittest.TestCase):
    def setUp(self):
        evaluator._DROPPED.clear(); evaluator._CLAUDE_PLAN.clear()
        evaluator._KEYS = model_fallback.Board(); model_fallback.BOARD.off_until.clear()
        self.env = mock.patch.dict("os.environ", {}, clear=True); self.env.start(); self.addCleanup(self.env.stop)
        self.addCleanup(reviewers.configure, [])
        self.addCleanup(public_log._secrets.clear)

    def review(self, gw, text="menghilangkan parut dalam 3 hari", **kw):
        with mock.patch("openai.OpenAI", gw):
            return evaluator.review(evaluator.ReviewInput(brand="b", platform="Instagram", url="https://x/" + text[:4], text=text, picture_missing=True), **kw)


class Chain(Base):
    def test_first_one_answers_with_its_reasoning(self):
        reviewers.configure(rows()); gw = Gateway({"m1": GOOD, "m2": GOOD})
        v = self.review(gw)
        self.assertEqual((v["verdict"], v["reviewer"]), ("Risky", "Main:m1"))
        self.assertEqual(gw.models(), ["m1"])
        self.assertEqual((gw.calls[0]["reasoning_effort"], gw.calls[0]["key"], gw.calls[0]["base"]), ("high", KEY1, "https://one.test/v1"))

    def test_default_reasoning_sends_nothing(self):
        reviewers.configure(rows()[1:]); gw = Gateway({"m2": GOOD})
        self.review(gw)
        self.assertNotIn("reasoning_effort", gw.calls[0]); self.assertNotIn("extra_body", gw.calls[0])

    def test_refused_key_is_asked_once_in_the_whole_run(self):
        reviewers.configure(rows()); gw = Gateway({"m1": Err("Invalid token", 401), "m2": GOOD})
        for i in range(4):
            self.assertEqual(self.review(gw, f"{i} menghilangkan parut")["reviewer"], "Backup:m2")
        self.assertEqual(gw.models(), ["m1", "m2", "m2", "m2", "m2"])

    def test_each_kind_of_failure_hands_over(self):
        for e, why in ((Err("insufficient_user_quota", 403), "out of credit"), (Err("You exceeded your current quota", 429), "out of credit"),
                       (Err("Payment Required", 402), "out of credit"), (Err("slow down", 429), "rate limited"), (Err("boom", 502), "provider error"),
                       (Err("model not found", 404), "model not available"), (TimeoutError("timed out"), None)):
            with self.subTest(str(e)):
                reviewers.configure(rows()); gw = Gateway({"m1": e, "m2": GOOD})
                self.assertEqual(self.review(gw)["reviewer"], "Backup:m2")
                if why:
                    self.assertEqual(reviewers._state["a"]["why"], why)
                self.assertTrue(reviewers._state["b"]["ok"])

    def test_unusable_answer_hands_over_and_only_rests_after_three(self):
        reviewers.configure(rows()); gw = Gateway({"m1": "I cannot help with that.", "m2": GOOD})
        for i in range(3):
            self.assertEqual(self.review(gw, f"{i} menghilangkan parut")["reviewer"], "Backup:m2")
        n = gw.models().count("m1")
        self.review(gw, "3 menghilangkan parut")
        self.assertEqual(gw.models().count("m1"), n)

    def test_a_busy_reviewer_comes_back(self):
        reviewers.configure(rows()); t = [0.0]; reviewers._board = model_fallback.Board(clock=lambda: t[0])
        state = {"m1": Err("slow down", 429), "m2": GOOD}; gw = Gateway(state)
        self.assertEqual(self.review(gw)["reviewer"], "Backup:m2")
        state["m1"] = GOOD; t[0] = 301
        self.assertEqual(self.review(gw)["reviewer"], "Main:m1")

    def test_all_down_uses_the_github_key(self):
        reviewers.configure(rows())
        with mock.patch.dict("os.environ", {"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "gh", "OPENAI_MODEL": "m3"}):
            v = self.review(Gateway({"m1": Err("x", 401), "m2": Err("x", 401), "m3": GOOD}))
        self.assertEqual(v["reviewer"], "openai:m3")

    def test_all_down_and_no_github_key_is_a_failed_review_not_a_verdict(self):
        reviewers.configure(rows())
        v = self.review(Gateway({"m1": Err("x", 401), "m2": Err("x", 401)}))
        self.assertTrue(v["llm_failed"])

    def test_empty_list_is_exactly_the_old_path(self):
        reviewers.configure([])
        with mock.patch.dict("os.environ", {"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "gh", "OPENAI_MODEL": "m3"}):
            self.assertEqual(self.review(Gateway({"m3": GOOD}))["reviewer"], "openai:m3")

    def test_an_explicit_provider_ignores_the_list(self):
        reviewers.configure(rows())
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "gh", "OPENAI_MODEL": "m3"}):
            self.assertEqual(self.review(Gateway({"m3": GOOD}), provider="openai")["reviewer"], "openai:m3")

    def test_refused_github_keys_cost_two_requests_not_twelve_a_post(self):
        reviewers.configure([])
        env = {"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "gh", "OPENAI_MODEL": "m1", "OPENAI_ALT_BASE_URL": "https://alt", "OPENAI_ALT_API_KEY": "k2", "OPENAI_ALT_MODEL": "m2"}
        gw = Gateway({"m1": Err("Invalid token", 401), "m2": Err("Invalid token", 401)})
        with mock.patch.dict("os.environ", env):
            for i in range(5):
                self.assertTrue(self.review(gw, f"{i} menghilangkan parut")["llm_failed"])
        self.assertEqual(len(gw.calls), 2)


class RateLimit(Base):
    """2 Jan 2027: the free model allowed 16 reviews a minute, the second one timed out, and 139 opened posts were given up."""
    def setUp(self):
        super().setUp()
        self.t, self.slept = [1000.0], []
        reviewers.set_wait(30); self.addCleanup(reviewers.set_wait, reviewers.WAIT_MINUTES)
        p = mock.patch.object(reviewers, "_sleep", self.sleep); p.start(); self.addCleanup(p.stop)

    def sleep(self, secs):
        self.slept.append(secs); self.t[0] += secs

    def start(self, r):
        reviewers.configure(r); reviewers._board = model_fallback.Board(clock=lambda: self.t[0])

    def limited(self, per_minute=16):
        seen = []

        def m1(_k):
            self.t[0] += 1
            seen[:] = [x for x in seen if x > self.t[0] - 60]
            if len(seen) >= per_minute:
                return Err("Too Many Requests", 429)
            seen.append(self.t[0])
            return GOOD
        return m1

    def test_a_burst_over_the_limit_is_reviewed_in_full(self):
        self.start(rows())
        env = {"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "gh", "OPENAI_MODEL": "m3"}
        gw = Gateway({"m1": self.limited(), "m2": Err("timeout", 524), "m3": Err("Invalid token", 401)})
        with mock.patch.dict("os.environ", env):
            got = [self.review(gw, f"{i} menghilangkan parut") for i in range(139)]
        self.assertEqual({v["reviewer"] for v in got}, {"Main:m1"})
        self.assertLess(sum(self.slept), 30 * 60)
        self.assertEqual(gw.models().count("m3"), 1)

    def test_somebody_else_answers_without_waiting(self):
        self.start(rows()); gw = Gateway({"m1": Err("slow down", 429), "m2": GOOD})
        self.review(gw); self.review(gw, "1 parut")
        self.assertEqual((self.slept, gw.models()), ([], ["m1", "m2", "m2"]))
        self.start(rows()[:1])
        with mock.patch.dict("os.environ", {"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "gh", "OPENAI_MODEL": "m2"}):
            self.assertEqual(self.review(gw)["reviewer"], "openai:m2")
        self.assertEqual(self.slept, [])

    def test_only_a_rate_limit_is_worth_waiting_for(self):
        for e in (Err("Invalid token", 401), Err("insufficient_user_quota", 429), Err("boom", 502), "not json"):
            with self.subTest(str(e)):
                self.start(rows()[:1]); gw = Gateway({"m1": e})
                for i in range(4):
                    self.assertTrue(self.review(gw, f"{i} menghilangkan parut")["llm_failed"])
                self.assertEqual(self.slept, [])

    def test_a_limit_that_never_ends_stops_at_the_run_limit(self):
        self.start(rows()[:1]); gw = Gateway({"m1": Err("slow down", 429)})
        for i in range(20):
            v = self.review(gw, f"{i} menghilangkan parut")
            self.assertTrue(v["llm_failed"])
        self.assertIn("rate limited", v["notes"])
        self.assertLessEqual(sum(self.slept), 30 * 60 + 10)
        self.assertEqual([round(s) for s in self.slept[:5]], [60, 120, 240, 300, 300])

    def test_zero_turns_waiting_off(self):
        self.start(rows()[:1]); reviewers.set_wait(0)
        self.assertTrue(self.review(Gateway({"m1": Err("slow down", 429)}))["llm_failed"])
        self.assertEqual(self.slept, [])

    def test_the_services_own_time_is_used(self):
        self.start(rows()[:1]); e = Err("slow down", 429)
        e.response = types.SimpleNamespace(status_code=429, headers={"retry-after": "7"})
        answers = [e, GOOD]
        self.assertEqual(self.review(Gateway({"m1": lambda k: answers.pop(0)}))["reviewer"], "Main:m1")
        self.assertEqual([round(s) for s in self.slept], [7])

    def test_reports_side_by_side_count_once_and_so_does_the_wait(self):
        self.start(rows()[:1]); r = reviewers.active()[0]; e = Err("slow down", 429)
        for _ in range(3):
            reviewers._rest(r, e, "transient", "rate limited")
        self.assertEqual(reviewers._board.off_until["a"], 1060)
        with mock.patch.object(reviewers, "_sleep", lambda s: None):      # three threads waiting for the same moment
            self.assertTrue(all(reviewers.wait_for_one() for _ in range(3)))
        self.assertEqual(reviewers._waited, 60)


class Reasoning(Base):
    def test_refused_setting_is_dropped_and_remembered(self):
        def m1(k):
            return Err("Unsupported parameter: reasoning_effort", 400) if "reasoning_effort" in k else GOOD
        reviewers.configure(rows()); gw = Gateway({"m1": m1, "m2": GOOD})
        self.assertEqual(self.review(gw)["reviewer"], "Main:m1")
        self.assertEqual(self.review(gw, "lagi parut hilang")["reviewer"], "Main:m1")
        self.assertEqual(["reasoning_effort" in c for c in gw.calls], [True, False, False])

    def test_refused_temperature_is_dropped(self):
        reviewers.configure(rows())
        gw = Gateway({"m1": lambda k: Err("'temperature' does not support 0 with this model", 400) if "temperature" in k else GOOD, "m2": GOOD})
        self.assertEqual(self.review(gw)["reviewer"], "Main:m1")

    def test_a_vague_refusal_still_ends_without_the_setting(self):
        reviewers.configure(rows())
        gw = Gateway({"m1": lambda k: Err("bad request", 400) if "reasoning_effort" in k else GOOD, "m2": GOOD})
        self.assertEqual(self.review(gw)["reviewer"], "Main:m1")

    def test_off(self):
        self.assertEqual(reviewers.openai_extras("off", "gpt-x"), {"reasoning_effort": "none"})
        self.assertEqual(reviewers.openai_extras("off", "deepseek-v4-pro"), {"extra_body": {"thinking": {"type": "disabled"}}})

    def test_claude_steps_down(self):
        import anthropic
        calls = []

        class Bad(anthropic.BadRequestError):
            def __init__(self, m):
                Exception.__init__(self, m); self.message = m; self.status_code = 400

        def create(**k):
            calls.append((k["output_config"].get("effort"), k.get("thinking")))
            if k.get("thinking") or k["output_config"].get("effort"):
                raise Bad("effort / thinking is not supported on this model")
            return types.SimpleNamespace(stop_reason="end_turn", model=k["model"], usage=None, content=[types.SimpleNamespace(type="text", text=GOOD)])
        made = []

        def Client(**kw):
            made.append(kw)
            m = types.SimpleNamespace(create=create)
            return types.SimpleNamespace(messages=m, beta=types.SimpleNamespace(messages=m))
        reviewers.configure([{"id": "c", "name": "Claude", "kind": "anthropic", "baseUrl": "", "model": "claude-haiku-4-5", "reasoning": "high", "key": KEY1}])
        with mock.patch.object(anthropic, "Anthropic", Client):
            v = evaluator.review(evaluator.ReviewInput(brand="b", platform="Instagram", url="u", text="hilang parut", picture_missing=True))
            self.assertEqual(v["reviewer"], "Claude:claude-haiku-4-5")
            self.assertEqual(calls, [("high", {"type": "adaptive"}), ("high", None), (None, None)])
            evaluator.review(evaluator.ReviewInput(brand="b", platform="Instagram", url="u2", text="hilang jerawat", picture_missing=True))
        self.assertEqual(len(calls), 4)                      # the plan that worked is remembered
        self.assertEqual(made[0]["api_key"], KEY1)


class Backend(Base):
    def client(self, answer):
        c = types.SimpleNamespace(sent=[])

        def post(payload, retries=6):
            c.sent.append(payload)
            if isinstance(answer, Exception):
                raise answer
            return answer
        c._post = post
        return c

    def test_load_and_report_carry_no_key_back(self):
        c = self.client({"ok": True, "reviewers": rows()})
        self.assertEqual(reviewers.load(c), 2)
        self.review(Gateway({"m1": Err("Incorrect API key provided: " + KEY1, 401), "m2": GOOD}))
        reviewers.report(c)
        sent = json.dumps(c.sent[-1])
        self.assertEqual({s["id"]: s["ok"] for s in c.sent[-1]["states"]}, {"a": False, "b": True})
        self.assertNotIn(KEY1, sent); self.assertNotIn(KEY2, sent)

    def test_an_older_backend_is_not_a_failed_run(self):
        self.assertEqual(reviewers.load(self.client(RuntimeError("Unknown action: reviewer_keys"))), 0)
        self.assertEqual(reviewers.active(), [])

    def test_incomplete_entries_are_left_out(self):
        self.assertEqual(reviewers.configure(rows({"key": ""}, {"kind": "other"})), 0)

    def test_a_key_never_reaches_a_log_line(self):
        reviewers.configure(rows())
        self.assertEqual(public_log.redact("x " + KEY1 + " y"), "x *** y")
        self.assertNotIn(KEY1, repr(reviewers.active()[0]))
        buf = io.StringIO(); h = logging.StreamHandler(buf); logging.getLogger().addHandler(h)
        try:
            v = self.review(Gateway({"m1": Err("bad key " + KEY1, 401), "m2": Err("bad key " + KEY2, 401)}))
        finally:
            logging.getLogger().removeHandler(h)
        for k in (KEY1, KEY2):
            self.assertNotIn(k, buf.getvalue()); self.assertNotIn(k, json.dumps(v))


if __name__ == "__main__":
    unittest.main()
