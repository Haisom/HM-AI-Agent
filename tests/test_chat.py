import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from src.application.chat import Conversation, SYSTEM
from src.infrastructure.ai.local import LocalModel
from src.interfaces.cli.chat import chat


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.model = Mock()
        # One token per character and a single system token for these tests.
        self.model.count.side_effect = lambda msgs: 1 + sum(len(m["content"]) for m in msgs[1:])
        self.model.reply.return_value = ("ok", "stop")
        self.session = Conversation(self.model, context=13, limit=2)

    def send(self, text):
        return self.session.send(text, lambda _: None)

    def test_order_and_reset(self):
        self.send("oi")
        self.send("e?")
        self.assertEqual(self.model.reply.call_args.args[0], [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "oi"},
            {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "e?"},
        ])
        self.session.reset()
        self.assertEqual(self.session.turns, 0)
        self.send("new")
        self.assertEqual(len(self.model.reply.call_args.args[0]), 2)

    def test_budget_boundary_and_eviction(self):
        for text in ("a", "b", "c", "d"):
            self.assertEqual(self.send(text).dropped, 0)
        turn = self.send("four")
        self.assertEqual((turn.dropped, turn.prompt_tokens), (2, 11))
        messages, limit, _ = self.model.reply.call_args.args
        self.assertEqual(limit, 2)
        self.assertEqual([m["content"] for m in messages[1:]], ["c", "ok", "d", "ok", "four"])
        self.assertEqual(self.send("1234567890").dropped, 3)
        self.assertEqual(self.session.turns, 1)

    def test_rejected_and_failed_turns_do_not_evict(self):
        self.send("keep")
        for text in ("  ", "12345678901"):
            with self.assertRaises(ValueError):
                self.send(text)
        self.model.reply.assert_called_once()
        self.model.reply.side_effect = TimeoutError("timeout")
        with self.assertRaises(TimeoutError):
            self.send("1234567890")
        self.assertEqual(self.session.turns, 1)
        self.model.reply.side_effect = None
        self.model.reply.return_value = ("ab", "length")
        self.assertTrue(self.send("next").truncated)
        self.assertEqual(self.model.reply.call_args.args[0][1]["content"], "keep")


class StreamingTests(unittest.TestCase):
    @patch("src.infrastructure.ai.local.http.client.HTTPConnection")
    def test_stream_unicode_and_stop(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.__iter__.return_value = [
            b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n',
            'data: {"choices":[{"delta":{"content":"Olá"}}]}\n'.encode(),
            b'\n', b'data: {"choices":[{"delta":{"content":"!"},"finish_reason":"stop"}]}\n',
            b'data: [DONE]\n',
        ]
        chunks = []
        result = LocalModel(1234, "test").reply([], 3, chunks.append)
        self.assertEqual(chunks, ["Olá", "!"])
        self.assertEqual(result, ("Olá!", "stop"))
        connection.return_value.close.assert_called_once()

    @patch("src.infrastructure.ai.local.http.client.HTTPConnection")
    def test_broken_stream_never_returns_partial_answer(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.__iter__.return_value = [b'data: {"choices":[{"delta":{"content":"abc"}}]}\n']
        with self.assertRaisesRegex(RuntimeError, "Incomplete"):
            LocalModel(1234, "test").reply([], 3, lambda _: None)
        connection.return_value.close.assert_called_once()


class TerminalTests(unittest.TestCase):
    @patch("src.interfaces.cli.chat.inference")
    def test_commands_and_one_model(self, inference):
        model, proc = Mock(), Mock(pid=789)
        proc.poll.return_value = None
        model.count.return_value = 15
        model.reply.return_value = ("ok", "stop")
        inference.return_value.__enter__.return_value = model, proc
        lines = ["", "hello", "/status", "/time", "/reset", "/paste", "x", "  y", "/end", "/exit"]
        with patch("builtins.input", side_effect=lines), redirect_stdout(io.StringIO()) as output:
            chat("3")
        inference.assert_called_once_with("3")
        inference.return_value.__exit__.assert_called_once()
        self.assertIn("PID 789 | retained turns 1", output.getvalue())
        self.assertEqual(model.reply.call_count, 2)
        messages = model.reply.call_args.args[0]
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1]["content"], "x\n  y")
