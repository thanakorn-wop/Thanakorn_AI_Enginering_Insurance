import io
import json
import unittest
from unittest.mock import patch
from assistant_chat import answer
from triage import SAMPLES

class CaseChatTests(unittest.TestCase):
    def setUp(self):
        self.request = {"case": SAMPLES[2]["case"], "question": "ยังขาดเอกสารอะไร"}

    def test_missing_documents(self):
        reply = answer(self.request)
        self.assertIn("police report", reply["answer"])
        self.assertEqual(reply["source"], "กฎกรมธรรม์")

    def test_missing_model(self):
        with patch.dict("os.environ", {}, clear=True):
            reply = answer(dict(self.request, local_ai=True))
        self.assertIn("สำรอง", reply["source"])

    @patch.dict("os.environ", {"OLLAMA_MODEL": "test-model"})
    @patch("assistant_chat.urlopen")
    def test_local_model_protocol(self, post):
        post.return_value = io.BytesIO(json.dumps({"message":{"content":"ตรวจใบแจ้งความตามข้อ 3"}}).encode())
        reply = answer(dict(self.request,local_ai=True))
        self.assertIn("test-model",reply["source"])
        self.assertIn("ใบแจ้งความ",reply["answer"])
        self.assertIn("127.0.0.1",post.call_args.args[0].full_url)

