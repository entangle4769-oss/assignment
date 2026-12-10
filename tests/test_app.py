"""키와 네트워크 없이 돌아가는 테스트. 실행: uv run python -m unittest"""

import io
import json
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from google.genai import errors

import ai_recommend
import main
from ai_recommend import AiError, recommend_by_ai
from games_data import GAMES
from main import filter_games

NO_FILTER = {"players": None, "category": None, "no_item_only": False}


class FakeClient:
    """generate_content 호출을 흉내 내는 가짜 클라이언트."""

    def __init__(self, text=None, error=None):
        self.models = self
        self.text = text
        self.error = error
        self.kwargs = None

    def generate_content(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return SimpleNamespace(text=self.text)


def answer(game_id, reason="이유"):
    return FakeClient(json.dumps({"game_id": game_id, "reason": reason}))


class FilterTest(unittest.TestCase):
    def test_no_filter_returns_all(self):
        self.assertEqual(len(filter_games(GAMES, NO_FILTER)), len(GAMES))

    def test_all_conditions(self):
        filters = {"players": 4, "category": "말빨", "no_item_only": True}
        result = filter_games(GAMES, filters)
        self.assertTrue(result)
        for g in result:
            self.assertEqual(g["category"], "말빨")
            self.assertEqual(g["item"], "없음")
            self.assertTrue(g["min_players"] <= 4 <= g["max_players"])


class AiRecommendTest(unittest.TestCase):
    def test_valid_answer(self):
        game, reason = recommend_by_ai("5명, 어색함", GAMES, answer(19, "친해지기 좋다"))
        self.assertEqual(game["id"], 19)
        self.assertEqual(reason, "친해지기 좋다")

    def test_request_uses_json_schema_and_only_candidates(self):
        candidates = filter_games(GAMES, {**NO_FILTER, "category": "운"})
        client = answer(candidates[0]["id"])
        recommend_by_ai("상황", candidates, client)
        config = client.kwargs["config"]
        self.assertEqual(config.response_mime_type, "application/json")
        self.assertEqual(config.response_json_schema, ai_recommend.RESPONSE_SCHEMA)
        self.assertNotIn("369 게임", client.kwargs["contents"])

    def test_game_outside_candidates_is_rejected(self):
        candidates = filter_games(GAMES, {**NO_FILTER, "category": "운"})
        with self.assertRaisesRegex(AiError, "목록에 없는"):
            recommend_by_ai("상황", candidates, answer(1))

    def test_broken_answers_are_rejected(self):
        for text in ["", None, "not json", "[1]", '{"reason": "a"}']:
            with self.subTest(text=text), self.assertRaises(AiError):
                recommend_by_ai("상황", GAMES, FakeClient(text))

    def test_api_errors_become_friendly_messages(self):
        cases = [
            (429, "RESOURCE_EXHAUSTED", "quota", "한도"),
            (400, "INVALID_ARGUMENT", "API key not valid.", "API 키"),
            (404, "NOT_FOUND", "model not found", "모델"),
            (503, "UNAVAILABLE", "overloaded", "서버"),
        ]
        for code, status, message, expected in cases:
            error = errors.APIError(code, {"error": {"code": code, "status": status, "message": message}})
            with self.subTest(code=code), self.assertRaisesRegex(AiError, expected):
                recommend_by_ai("상황", GAMES, FakeClient(error=error))

    def test_network_error(self):
        with self.assertRaisesRegex(AiError, "연결"):
            recommend_by_ai("상황", GAMES, FakeClient(error=OSError("offline")))

    @patch.dict("os.environ", {}, clear=True)
    @patch("ai_recommend.load_dotenv")
    def test_missing_key(self, _load_dotenv):
        with self.assertRaisesRegex(AiError, "GEMINI_API_KEY"):
            recommend_by_ai("상황", GAMES)


class MenuTest(unittest.TestCase):
    def run_menu(self, inputs):
        out = io.StringIO()
        with patch("builtins.input", side_effect=inputs), redirect_stdout(out):
            main.main()
        return out.getvalue()

    def test_quit_menu(self):
        self.assertIn("종료합니다", self.run_menu(["8"]))

    def test_eof_inside_search_exits_cleanly(self):
        self.assertIn("종료합니다", self.run_menu(["2", EOFError()]))

    def test_ctrl_c_inside_filter_setup_exits_cleanly(self):
        self.assertIn("종료합니다", self.run_menu(["3", "4", KeyboardInterrupt()]))

    def test_ai_menu_shows_error_and_returns_to_menu(self):
        with patch("main.recommend_by_ai", side_effect=AiError("테스트 오류")):
            output = self.run_menu(["7", "5명", "8"])
        self.assertIn("테스트 오류", output)
        self.assertIn("종료합니다", output)


if __name__ == "__main__":
    unittest.main()
