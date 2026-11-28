import importlib
import os
import runpy
import sys
import types
import unittest
from unittest import mock

import notify


SCRIPT_PATH = "nodeseek_sign.py"
NOTIFY_PATH = "notify.py"


class FailureExitTests(unittest.TestCase):
    def run_script(self, response_factory, ns_cookie=""):
        sent_messages = []

        curl_cffi = types.ModuleType("curl_cffi")
        curl_cffi.requests = types.SimpleNamespace(request=response_factory)

        yescaptcha = types.ModuleType("yescaptcha")
        yescaptcha.YesCaptchaSolver = object
        yescaptcha.YesCaptchaSolverError = Exception

        turnstile_solver = types.ModuleType("turnstile_solver")
        turnstile_solver.TurnstileSolver = object
        turnstile_solver.TurnstileSolverError = Exception

        notify = types.ModuleType("notify")
        notify.send = lambda title, message: sent_messages.append((title, message))

        modules = {
            "curl_cffi": curl_cffi,
            "yescaptcha": yescaptcha,
            "turnstile_solver": turnstile_solver,
            "notify": notify,
        }
        environment = {"NS_COOKIE": ns_cookie}

        with mock.patch.dict(os.environ, environment, clear=True), mock.patch.dict(sys.modules, modules):
            with self.assertRaises(SystemExit) as exit_context:
                runpy.run_path(SCRIPT_PATH, run_name="__main__")

        return exit_context.exception.code, sent_messages

    def test_cloudflare_challenge_exits_nonzero_and_notifies(self):
        response = types.SimpleNamespace(
            status_code=403,
            text="Just a moment... Cloudflare",
            json=lambda: {},
        )

        exit_code, sent_messages = self.run_script(lambda *args, **kwargs: response, "session=test")

        self.assertEqual(exit_code, 1)
        self.assertEqual(sent_messages[0][0], "NodeSeek 签到失败")
        self.assertIn("forbidden", sent_messages[0][1])

    def test_successful_signin_exits_zero(self):
        def request(_method, url, **_kwargs):
            if "/api/attendance" in url:
                return types.SimpleNamespace(
                    status_code=200,
                    text="",
                    json=lambda: {"success": True, "message": "签到收益5个鸡腿"},
                )
            return types.SimpleNamespace(
                status_code=200,
                text="",
                json=lambda: {"success": False, "data": []},
            )

        exit_code, _ = self.run_script(request, "session=test")

        self.assertEqual(exit_code, 0)

    def test_missing_configuration_exits_nonzero(self):
        exit_code, sent_messages = self.run_script(lambda *args, **kwargs: None)

        self.assertEqual(exit_code, 1)
        self.assertEqual(sent_messages[0][0], "NodeSeek 签到失败")
        self.assertIn("未配置账号或Cookie", sent_messages[0][1])


class NotifyTelegramTests(unittest.TestCase):
    def test_skip_push_title_suppresses_success_notification(self):
        env = {
            "SKIP_PUSH_TITLE": "NodeSeek 签到",
            "HITOKOTO": "false",
            "TG_BOT_TOKEN": "dummy",
            "TG_USER_ID": "-100123",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            notify_ns = runpy.run_path(NOTIFY_PATH)
            with mock.patch.object(notify_ns["requests"], "post") as mock_post:
                notify_ns["send"]("NodeSeek 签到", "成功")

        mock_post.assert_not_called()

    def test_failure_notification_skips_hitokoto_and_empty_thread_id(self):
        env = {
            "SKIP_PUSH_TITLE": "NodeSeek 签到",
            "HITOKOTO": "false",
            "TG_BOT_TOKEN": "dummy",
            "TG_USER_ID": "-100123",
            "TG_THREAD_ID": "",
        }
        mock_response = mock.Mock()
        mock_response.json.return_value = {"ok": True}

        with mock.patch.dict(os.environ, env, clear=True):
            notify_ns = runpy.run_path(NOTIFY_PATH)
            send_fn = notify_ns["send"]
            with (
                mock.patch.dict(send_fn.__globals__, {"one": mock.Mock()}) as patched_globals,
                mock.patch.object(notify_ns["requests"], "post", return_value=mock_response) as mock_post,
            ):
                send_fn("NodeSeek 签到失败", "账号1 失败")
                mock_one = patched_globals["one"]

        mock_one.assert_not_called()
        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args.kwargs
        self.assertEqual(call_kwargs["params"]["chat_id"], "-100123")
        self.assertNotIn("message_thread_id", call_kwargs["params"])

    def test_reload_notify_does_not_deadlock(self):
        env = {
            "SKIP_PUSH_TITLE": "NodeSeek 签到",
            "HITOKOTO": "false",
            "TG_BOT_TOKEN": "dummy",
            "TG_USER_ID": "-100123",
        }
        mock_response = mock.Mock()
        mock_response.json.return_value = {"ok": True}

        with mock.patch.dict(os.environ, env, clear=True):
            importlib.reload(notify)
            reloaded = importlib.reload(notify)
            with mock.patch.object(reloaded.requests, "post", return_value=mock_response) as mock_post:
                reloaded.send("NodeSeek 签到失败", "重载测试")

        mock_post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
