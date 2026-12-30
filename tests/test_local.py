import unittest
from unittest.mock import patch

from src.infrastructure.ai.local import inference


class LocalTests(unittest.TestCase):
    def test_invalid_size(self):
        with self.assertRaises(ValueError), inference("../other"):
            self.fail()

    @patch("src.infrastructure.ai.local.subprocess.Popen")
    @patch("src.infrastructure.ai.local.Path.is_file", return_value=False)
    def test_no_download_fallback(self, exists, popen):
        with self.assertRaises(FileNotFoundError), inference("3"):
            self.fail()
        popen.assert_not_called()

    @patch("src.infrastructure.ai.local.http.client.HTTPConnection")
    @patch("src.infrastructure.ai.local.subprocess.Popen")
    @patch.dict("os.environ", {"LLAMA_ARG_MODEL_URL": "disabled", "LLAMA_ARG_HF_REPO": "disabled",
                               "LLAMA_ARG_MCP_SERVERS_JSON": "disabled", "HF_TOKEN": "disabled"})
    @patch("src.infrastructure.ai.local.Path.is_file", return_value=True)
    @patch("src.infrastructure.ai.local.subprocess.CREATE_NO_WINDOW", 0, create=True)
    def test_offline_and_cleanup(self, exists, popen, connection):
        proc = popen.return_value
        proc.poll.return_value = None
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{}'
        with self.assertRaisesRegex(RuntimeError, "test failure"):
            with inference("3") as (ask, _):
                ask("hello")
                raise RuntimeError("test failure")
        args = popen.call_args.args[0]
        self.assertIn("--offline", args)
        self.assertNotIn("--batch-size", args)
        self.assertNotIn("--ubatch-size", args)
        self.assertIn("--no-agent", args)
        self.assertIn("--no-ui-mcp-proxy", args)
        self.assertEqual(args[args.index("--sleep-idle-seconds") + 1], "-1")
        env = popen.call_args.kwargs["env"]
        self.assertEqual(env["HF_HUB_OFFLINE"], "1")
        self.assertFalse(set(env).intersection({"LLAMA_ARG_MODEL_URL", "LLAMA_ARG_HF_REPO",
                                                "LLAMA_ARG_MCP_SERVERS_JSON", "HF_TOKEN"}))
        self.assertEqual(args[args.index("--host") + 1], "127.0.0.1")
        self.assertEqual(connection.call_count, 2)
        for call in connection.call_args_list:
            self.assertEqual(call.args[0], "127.0.0.1")
        proc.kill.assert_called_once()
        proc.wait.assert_called_once()
