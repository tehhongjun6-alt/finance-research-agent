"""Offline coverage for answer language and clarification handling."""  # 离线验证答案语言和反问处理
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evals"))

import agent
import report
import run_eval
from answer import AnswerLanguageError, check_answer


def answer(reply, conclusion):
    return {"reply": reply, "answer": conclusion, "data": [], "explanation": [], "limitations": []}


ENGLISH = answer("Let’s talk about interest rates.", "This is an overview of interest rates.")
CHINESE = answer("我们来聊聊利率。", "这里解释利率的含义。")


def model_output(obj):
    return {"choices": [{"message": {"role": "assistant", "content": json.dumps(obj, ensure_ascii=False)}}]}


class LanguageTests(unittest.TestCase):
    def test_language_validation(self):
        self.assertEqual(check_answer(ENGLISH, lang="en"), [])
        self.assertEqual(check_answer(CHINESE), [])
        errors = check_answer(CHINESE, lang="en")
        self.assertEqual(len(errors), 2)
        self.assertTrue(all(isinstance(error, AnswerLanguageError) for error in errors))
        self.assertIn("reply must be in English. Rewrite the complete JSON in English.", errors)
        numeric = dict(ENGLISH, reply="2.75%", data=[
            {"item": "Policy rate", "value": "2.75%", "date": "July", "source": "BNM", "url": ""},
        ])
        self.assertEqual(check_answer(numeric, lang="en"), [])

    def test_language_retry_and_fallback(self):
        with patch.object(agent, "make_plan", return_value=None):
            with patch.object(agent, "call_model", side_effect=[model_output(CHINESE), model_output(ENGLISH)]) as model:
                _, stored, _ = agent.run_agent("解释利率", lang="en")
                self.assertEqual(stored, ENGLISH)
                self.assertEqual(model.call_count, 2)
            with patch.object(agent, "call_model", return_value=model_output(CHINESE)) as model:
                shown, stored, _ = agent.run_agent("解释利率", lang="en")
                self.assertEqual(shown, CHINESE["reply"])
                self.assertIsNone(stored)
                self.assertEqual(model.call_count, agent.MAX_ANSWER_RETRIES + 1)

    def test_english_clarification(self):
        clarification = "Need more information: Which interest rate do you mean?"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "conversation.jsonl"
            rows = [{"question": "What is the rate?", "answer": clarification},
                    {"question": "Malaysia’s policy rate?", "answer": ENGLISH}]
            path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
            self.assertEqual(report.load_log(path), rows[1:])
        with patch.object(run_eval, "run_agent", return_value=(clarification, clarification, [])) as fake:
            result = run_eval.run_case({"id": "language_test", "question": "What is the rate?", "lang": "en"})
        self.assertEqual(fake.call_args.kwargs["lang"], "en")
        self.assertTrue(result["clarification"])
        self.assertIsNone(result["error"])


if __name__ == "__main__":
    unittest.main()
