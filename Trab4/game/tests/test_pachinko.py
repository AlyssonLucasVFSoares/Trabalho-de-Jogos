import unittest

import pygame

from main import (
    BALL_RADIUS,
    BASE_BIN_VALUES,
    BONUS_BASE_VALUE,
    BONUS_ZONES,
    Ball,
    Card,
    PachinkoGame,
    PHASE_MULTIPLIERS,
    adjust_balance,
    evaluate_guess,
    format_bin_value,
    scaled_bin_values,
)
from pachinko_physics import (
    circle_circle_contact,
    circle_polygon_contact,
    reflect_velocity,
)


class PachinkoPhysicsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.square = (
            pygame.Vector2(0, 0),
            pygame.Vector2(10, 0),
            pygame.Vector2(10, 10),
            pygame.Vector2(0, 10),
        )

    def test_circle_outside_polygon_does_not_collide(self) -> None:
        self.assertIsNone(circle_polygon_contact((-4, 5), 3, self.square))

    def test_circle_contact_returns_outward_normal_and_depth(self) -> None:
        normal, depth = circle_polygon_contact((-2, 5), 3, self.square)
        self.assertAlmostEqual(normal.x, -1)
        self.assertAlmostEqual(normal.y, 0)
        self.assertAlmostEqual(depth, 1)

    def test_circle_inside_polygon_uses_full_escape_distance(self) -> None:
        _, depth = circle_polygon_contact((5, 5), 2, self.square)
        self.assertAlmostEqual(depth, 7)

    def test_overlapping_balls_produce_contact_and_separated_balls_do_not(self) -> None:
        normal, depth = circle_circle_contact((0, 0), (15, 0), 8)
        self.assertEqual(normal, pygame.Vector2(1, 0))
        self.assertAlmostEqual(depth, 1)
        self.assertIsNone(circle_circle_contact((0, 0), (16, 0), 8))

    def test_reflection_changes_only_incoming_velocity(self) -> None:
        reflected = reflect_velocity((100, 0), (-1, 0), 1)
        moving_away = reflect_velocity((-100, 0), (-1, 0), 1)
        self.assertEqual(reflected, pygame.Vector2(-100, 0))
        self.assertEqual(moving_away, pygame.Vector2(-100, 0))

    def test_bonus_zone_awards_once_without_changing_trajectory(self) -> None:
        game = PachinkoGame()
        zone = BONUS_ZONES[0]
        center = sum(zone.points, pygame.Vector2()) / len(zone.points)
        velocity = pygame.Vector2(3, 4)
        ball = Ball(center, velocity.copy(), "white", 0)

        game._check_bonus_zones(ball)
        game._check_bonus_zones(ball)

        self.assertEqual(
            ball.bonus_amount,
            BONUS_BASE_VALUE * PHASE_MULTIPLIERS[1],
        )
        self.assertEqual(ball.velocity, velocity)

    def test_bonus_zone_value_scales_with_the_current_phase(self) -> None:
        game = PachinkoGame()
        game.action = "phase3_green"
        zone = BONUS_ZONES[1]
        center = sum(zone.points, pygame.Vector2()) / len(zone.points)
        ball = Ball(center, pygame.Vector2(), "green", 0)

        game._check_bonus_zones(ball)

        self.assertEqual(
            ball.bonus_amount,
            BONUS_BASE_VALUE * PHASE_MULTIPLIERS[3],
        )

    def test_red_ball_receives_zone_credit_after_its_penalty(self) -> None:
        game = PachinkoGame()
        game.balance = 500
        ball = Ball(
            pygame.Vector2(),
            pygame.Vector2(),
            "red",
            0,
            landed_bin=7,
            bonus_amount=BONUS_BASE_VALUE,
        )

        game._settle_ball(ball, "red")

        self.assertEqual(game.balance, BONUS_BASE_VALUE)

    def test_bin_values_scale_to_phase_caps_and_remain_symmetric(self) -> None:
        self.assertEqual(len(BASE_BIN_VALUES), 15)
        self.assertEqual(scaled_bin_values(1)[7], 25_000)
        self.assertEqual(scaled_bin_values(2)[7], 150_000)
        self.assertEqual(scaled_bin_values(3)[7], 250_000)
        self.assertEqual(scaled_bin_values(3), tuple(reversed(scaled_bin_values(3))))
        self.assertEqual(format_bin_value(1_500), "1.5k")

    def test_red_ball_cannot_reduce_balance_below_zero(self) -> None:
        self.assertEqual(adjust_balance(500, 700, "red"), 0)
        self.assertEqual(adjust_balance(500, 300, "red"), 200)

    def test_equal_card_is_not_higher_or_lower(self) -> None:
        previous = [Card(8, "copas")]
        self.assertFalse(
            evaluate_guess("higher_lower", "higher", Card(8, "paus"), previous)
        )
        self.assertFalse(
            evaluate_guess("higher_lower", "lower", Card(8, "paus"), previous)
        )

    def test_between_and_outside_predictions(self) -> None:
        previous = [Card(4, "copas"), Card(10, "espadas")]
        self.assertTrue(
            evaluate_guess("between_outside", "inside", Card(7, "ouros"), previous)
        )
        self.assertTrue(
            evaluate_guess("between_outside", "outside", Card(12, "paus"), previous)
        )

    def test_phase_three_guess_kind_is_available_after_phase_one(self) -> None:
        game = PachinkoGame()
        game.phase1_round = 4
        game.action = "phase2_green"
        self.assertIsNone(game.current_guess_kind)

    def test_deck_has_52_unique_cards(self) -> None:
        game = PachinkoGame()
        self.assertEqual(len(game.deck), 52)
        self.assertEqual(len(set(game.deck)), 52)

    def test_card_label_uses_full_suit_name(self) -> None:
        self.assertEqual(Card(1, "espadas").label(), "A de Espadas")

    def test_cashout_awards_half_and_finishes(self) -> None:
        game = PachinkoGame()
        game.balance = 9_001
        game._finish_cashout(True)
        self.assertEqual(game.final_prize, 4_500)
        self.assertEqual(game.action, "finished")

    def test_red_penalty_uses_the_saved_green_columns(self) -> None:
        game = PachinkoGame()
        game.action = "phase2_green"
        game.selected_slots = [1, 5]
        game.launch_selected()
        saved_slots = list(game.saved_green_slots)

        game.last_landed = [
            Ball(pygame.Vector2(), pygame.Vector2(), "green", 1, 7),
            Ball(pygame.Vector2(), pygame.Vector2(), "green", 5, 7),
        ]
        game.falling = False
        game._settle_free_batch()
        game.action = "phase2_red"
        game.selected_slots.clear()

        self.assertTrue(game._can_launch())
        game.launch_selected()
        self.assertEqual(
            [ball.slot_index for ball in game.active_balls],
            saved_slots,
        )
        self.assertTrue(all(ball.kind == "red" for ball in game.active_balls))

    def test_game_resolves_ball_to_ball_impact(self) -> None:
        game = PachinkoGame()
        first = Ball(
            pygame.Vector2(300, 300),
            pygame.Vector2(50, 0),
            "green",
            1,
        )
        second = Ball(
            pygame.Vector2(313, 300),
            pygame.Vector2(-50, 0),
            "green",
            2,
        )
        game.active_balls = [first, second]

        game._collide_balls()

        self.assertLess(first.velocity.x, 0)
        self.assertGreater(second.velocity.x, 0)
        self.assertGreaterEqual(
            first.position.distance_to(second.position),
            BALL_RADIUS * 2,
        )


if __name__ == "__main__":
    unittest.main()
