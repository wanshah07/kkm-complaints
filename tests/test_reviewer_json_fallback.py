"""
6 Dec 2026: KiosAPI + deepseek-v4.1-flash ACCEPTS response_format=json_schema (HTTP 200) and answers with an empty
body. The reviewer only fell back to json_object / a plain request when a request was REJECTED, so the verdict stayed
empty and the sheet would have filled with rules-only verdicts that read like reviewed ones. A reply with no usable
verdict now counts as that request shape not working.
"""
import json, os, tempfile, unittest
from tests import _paths  # noqa: F401
import evaluator

GOOD = json.dumps({"verdict": "Risky", "violation_type": "Other", "violation_reason": "x", "confidence": 0.8})


class Msg:
    def __init__(self, content):
        self.content = content


class Choice:
    def __init__(self, content):
        self.message = Msg(content)
        self.finish_reason = "stop"


class Resp:
    def __init__(self, content):
        self.choices = [Choice(content)]
        self.usage = None


class Rejected(Exception):
    status_code = 400


class FakeClient:
    """script: shape name ('json_schema' / 'json_object' / 'plain') -> body string, or an Exception to raise."""

    def __init__(self, script, remind=GOOD):
        self.script, self.remind, self.calls = script, remind, []
        self.chat = self
        self.completions = self

    def create(self, **kw):
        rf = kw.get("response_format")
        shape = (rf or {}).get("type", "plain")
        parts = kw["messages"][1]["content"]
        with_image = any(p.get("type") == "image_url" for p in parts)
        reminder = len(kw["messages"]) > 2
        self.calls.append((shape, with_image, reminder))
        if reminder:
            return Resp(self.remind)
        out = self.script.get(shape, "")
        if isinstance(out, Exception):
            raise out
        return Resp(out)


def shot():
    f = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
    f.write(b"\xff\xd8\xff" + b"0" * 4000)
    f.close()
    return f.name


def review(client, screenshot=True):
    inp = evaluator.ReviewInput(brand="b", platform="Instagram", url="https://x/y", text="hello",
                                screenshot_path=shot() if screenshot else None)
    return evaluator._openai_call(client, inp, False, "https://gw/v1", "m")


class JsonModeFallback(unittest.TestCase):
    def test_first_shape_usable_is_one_call(self):
        c = FakeClient({"json_schema": GOOD})
        out = review(c)
        self.assertEqual(out["verdict"], "Risky")
        self.assertEqual([x[0] for x in c.calls], ["json_schema"])

    def test_accepted_but_empty_json_schema_falls_to_json_object(self):
        # the KiosAPI shape: HTTP 200, empty body
        c = FakeClient({"json_schema": "", "json_object": GOOD})
        out = review(c)
        self.assertEqual(out["verdict"], "Risky")
        self.assertEqual(out["reviewer"], "openai:m")
        self.assertEqual([x[0] for x in c.calls], ["json_schema", "json_object"])

    def test_empty_in_two_shapes_reaches_the_plain_request(self):
        c = FakeClient({"json_schema": "", "json_object": "{}", "plain": GOOD})
        out = review(c)
        self.assertEqual(out["verdict"], "Risky")
        self.assertEqual([x[0] for x in c.calls], ["json_schema", "json_object", "plain"])

    def test_prose_is_not_usable_either(self):
        c = FakeClient({"json_schema": "Sorry, here is my analysis in words.", "json_object": GOOD})
        self.assertEqual(review(c)["verdict"], "Risky")

    def test_object_without_a_verdict_is_not_usable(self):
        c = FakeClient({"json_schema": '{"violation_type":"Other"}', "json_object": GOOD})
        self.assertEqual(review(c)["verdict"], "Risky")

    def test_rejected_request_still_falls_back(self):
        c = FakeClient({"json_schema": Rejected("response_format unsupported"), "json_object": GOOD})
        out = review(c)
        self.assertEqual(out["verdict"], "Risky")
        self.assertEqual([x[0] for x in c.calls], ["json_schema", "json_object"])

    def test_unusable_everywhere_keeps_the_screenshot_and_asks_once(self):
        # nothing usable in any shape: the old one-reminder path runs, and the picture is NOT dropped on the way
        c = FakeClient({"json_schema": "", "json_object": "", "plain": ""}, remind=GOOD)
        out = review(c)
        self.assertEqual(out["verdict"], "Risky")           # the reminder answered
        self.assertTrue(all(x[1] for x in c.calls), c.calls)  # every call carried the image
        self.assertEqual(sum(1 for x in c.calls if x[2]), 1)  # exactly one reminder (verdict retry)

    def test_unusable_everywhere_and_no_reminder_answer_does_not_raise_here(self):
        c = FakeClient({"json_schema": "", "json_object": "", "plain": ""}, remind="")
        out = review(c)
        self.assertNotIn("verdict", out)                     # review() decides what to do with an empty verdict
        self.assertTrue(all(x[1] for x in c.calls))

    def test_image_is_dropped_only_when_the_gateway_rejects_it(self):
        class ImageShy(FakeClient):
            def create(self, **kw):
                parts = kw["messages"][1]["content"]
                if any(p.get("type") == "image_url" for p in parts):
                    self.calls.append(("rejected", True, False))
                    raise Rejected("image input not supported")
                return super().create(**kw)
        c = ImageShy({"json_schema": GOOD})
        out = review(c)
        self.assertEqual(out["verdict"], "Risky")
        self.assertFalse(c.calls[-1][1])                     # last (answering) call was text only


if __name__ == "__main__":
    unittest.main()
