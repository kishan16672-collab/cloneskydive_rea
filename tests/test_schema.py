import unittest

from deskagent.schema import (
    ACTION_TYPES,
    AgentTurn,
    SchemaValidationError,
    parse_turn,
    tool_definition,
    tool_parameters,
)


class SchemaTests(unittest.TestCase):
    def test_valid_mixed_actions(self) -> None:
        turn = parse_turn(
            {
                "thinking": "Click then type",
                "actions": [
                    {"type": "click", "x": 250, "y": 500},
                    {"type": "double_click", "x": 100, "y": 100},
                    {"type": "right_click", "x": 10, "y": 20},
                    {"type": "type", "text": "hello", "clear_first": True},
                    {"type": "hotkey", "keys": ["ctrl", "s"]},
                    {"type": "scroll", "direction": "down", "amount": 3},
                    {"type": "drag", "from": {"x": 100, "y": 100}, "to": {"x": 500, "y": 500}},
                    {"type": "wait", "duration_ms": 200},
                    {"type": "draw_overlay", "shapes": [{"kind": "box", "x": 10, "y": 10, "width": 100, "height": 50}]},
                    {"type": "done", "summary": "done"},
                ],
            }
        )
        self.assertEqual(len(turn.actions), len(ACTION_TYPES))
        self.assertEqual(turn.actions[6].start.x, 100)
        self.assertEqual(turn.actions[6].end.y, 500)

    def test_unit_interval_alias(self) -> None:
        turn = parse_turn(
            '```json\n{"actions": [{"type": "click", "x": 0.5, "y": 0.25}]}\n```'
        )
        self.assertAlmostEqual(turn.actions[0].x, 500)
        self.assertAlmostEqual(turn.actions[0].y, 250)

    def test_rejects_unknown_action_and_extra_fields(self) -> None:
        with self.assertRaises(SchemaValidationError):
            parse_turn({"actions": [{"type": "keylog", "x": 1}]})
        with self.assertRaises(SchemaValidationError):
            parse_turn({"actions": [{"type": "click", "x": 10, "y": 10, "evil": True}]})

    def test_null_optional_fields_stripped(self) -> None:
        turn = parse_turn(
            {
                "thinking": None,
                "actions": [
                    {"type": "click", "x": 10, "y": 20, "button": None, "reason": None},
                    {"type": "drag", "from": {"x": 10, "y": 20}, "to": {"x": 90, "y": 80}},
                ],
            }
        )
        self.assertEqual(turn.actions[0].button, "left")
        self.assertEqual(turn.thinking, "")

    def test_tool_schema_structure(self) -> None:
        params = tool_parameters()
        self.assertEqual(params["required"], ["actions"])
        self.assertFalse(params["additionalProperties"])
        branches = params["properties"]["actions"]["items"]["anyOf"]
        self.assertEqual(len(branches), len(ACTION_TYPES))
        self.assertEqual({b["properties"]["type"]["const"] for b in branches}, set(ACTION_TYPES))
        self.assertEqual(tool_definition()["name"], "submit_actions")
        self.assertEqual(AgentTurn().actions, [])


if __name__ == "__main__":
    unittest.main()
