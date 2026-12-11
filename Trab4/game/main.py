import random
from dataclasses import dataclass, field

import pygame

from pachinko_physics import (
    circle_circle_contact,
    circle_polygon_contact,
    reflect_velocity,
)


WIDTH = 1120
HEIGHT = 790
FPS = 60
PHYSICS_STEP = 1 / 240

BOARD_LEFT = 28
BOARD_RIGHT = 728
BOARD_TOP = 60
BIN_TOP = 645
BOARD_BOTTOM = 755
BOARD_WIDTH = BOARD_RIGHT - BOARD_LEFT

BALL_RADIUS = 8
GRAVITY = 900
MAX_BALL_SPEED = 820
PEG_RADIUS = 7
BONUS_BASE_VALUE = 1_000

BACKGROUND = (17, 22, 34)
BOARD_COLOR = (29, 42, 57)
RAIL_COLOR = (121, 160, 177)
TEXT_COLOR = (235, 239, 238)
GREEN = (83, 205, 132)
RED = (228, 87, 94)
WHITE = (244, 241, 220)
BLUE = (87, 151, 210)
BONUS_ZONE_COLOR = (87, 104, 183)

SUITS = ("copas", "ouros", "paus", "espadas")
RED_SUITS = {"copas", "ouros"}
RANK_LABELS = {
    1: "A",
    11: "J",
    12: "Q",
    13: "K",
}

BASE_BIN_VALUES = (
    100,
    250,
    500,
    1_000,
    2_500,
    5_000,
    10_000,
    25_000,
    10_000,
    5_000,
    2_500,
    1_000,
    500,
    250,
    100,
)
PHASE_MULTIPLIERS = {1: 1, 2: 6, 3: 10}
DROP_POSITIONS = tuple(
    BOARD_LEFT + BOARD_WIDTH * (index + 0.5) / 7
    for index in range(7)
)
SLOT_WIDTH = BOARD_WIDTH / 15


@dataclass(frozen=True)
class Card:
    rank: int
    suit: str

    @property
    def is_red(self) -> bool:
        return self.suit in RED_SUITS

    def label(self) -> str:
        rank = RANK_LABELS.get(self.rank, str(self.rank))
        return f"{rank} de {self.suit.capitalize()}"


@dataclass
class Ball:
    position: pygame.Vector2
    velocity: pygame.Vector2
    kind: str
    slot_index: int
    landed_bin: int | None = None
    triggered_zones: set[str] = field(default_factory=set)
    bonus_amount: int = 0


@dataclass(frozen=True)
class BonusZone:
    name: str
    points: tuple[pygame.Vector2, ...]


@dataclass
class Button:
    rect: pygame.Rect
    label: str
    action: str
    enabled: bool = True


def make_regular_polygon(
    center: tuple[float, float],
    radius: float,
    sides: int = 6,
) -> tuple[pygame.Vector2, ...]:
    if sides < 3:
        raise ValueError("a polygon needs at least three sides")

    cx, cy = center
    return tuple(
        pygame.Vector2(
            cx + radius * pygame.math.Vector2(1, 0).rotate(index * 360 / sides).x,
            cy + radius * pygame.math.Vector2(1, 0).rotate(index * 360 / sides).y,
        )
        for index in range(sides)
    )


BONUS_ZONES = (
    BonusZone(
        "bonus_left",
        tuple(
            pygame.Vector2(point)
            for point in ((48, 448), (95, 432), (122, 467), (91, 500), (48, 490))
        ),
    ),
    BonusZone(
        "bonus_right",
        tuple(
            pygame.Vector2(point)
            for point in ((708, 448), (661, 432), (634, 467), (665, 500), (708, 490))
        ),
    ),
)


def scaled_bin_values(phase: int) -> tuple[int, ...]:
    try:
        multiplier = PHASE_MULTIPLIERS[phase]
    except KeyError as error:
        raise ValueError("phase must be 1, 2, or 3") from error
    return tuple(value * multiplier for value in BASE_BIN_VALUES)


def adjust_balance(balance: int, amount: int, kind: str) -> int:
    if kind == "green":
        return balance + amount
    if kind == "red":
        return max(0, balance - amount)
    raise ValueError("kind must be 'green' or 'red'")


def evaluate_guess(
    kind: str,
    guess: str,
    card: Card,
    previous_cards: list[Card],
) -> bool:
    if kind == "color":
        return guess == ("red" if card.is_red else "black")

    if kind == "higher_lower":
        previous_rank = previous_cards[-1].rank
        if card.rank == previous_rank:
            return False
        return guess == ("higher" if card.rank > previous_rank else "lower")

    if kind == "between_outside":
        first, second = previous_cards[-2:]
        inside = min(first.rank, second.rank) < card.rank < max(
            first.rank,
            second.rank,
        )
        return guess == ("inside" if inside else "outside")

    if kind == "suit":
        return guess == card.suit

    raise ValueError(f"unknown guess type: {kind}")


def format_money(amount: int) -> str:
    return f"R$ {amount:,}".replace(",", ".")


def format_bin_value(amount: int) -> str:
    if amount >= 1_000_000:
        return f"{amount // 1_000_000}M"
    if amount >= 1_000:
        return f"{amount / 1_000:g}k"
    return str(amount)


def slot_index_at(x: float) -> int:
    index = int((x - BOARD_LEFT) / SLOT_WIDTH)
    return min(14, max(0, index))


class PachinkoGame:
    def __init__(self) -> None:
        self.rng = random.Random()
        self.reset()

    def reset(self) -> None:
        self.balance = 0
        self.final_prize: int | None = None
        self.phase = 1
        self.phase1_round = 0
        self.risk_cards: list[Card] = []
        self.phase1_cards: list[Card] = []
        self.deck = [
            Card(rank, suit)
            for suit in SUITS
            for rank in range(1, 14)
        ]
        self.rng.shuffle(self.deck)

        self.action = "phase1_bet"
        self.selected_guess: str | None = None
        self.selected_slots: list[int] = []
        self.saved_green_slots: list[int] = []
        self.falling = False
        self.active_balls: list[Ball] = []
        self.last_landed: list[Ball] = []
        self.last_card: Card | None = None
        self.result_message = "Escolha o palpite e as 3 posições de queda."
        self.buttons: list[Button] = []

        self.pegs = self._make_pegs()
        self.dividers = self._make_bin_dividers()

    @staticmethod
    def _make_pegs() -> tuple[tuple[pygame.Vector2, ...], ...]:
        pegs: list[tuple[pygame.Vector2, ...]] = []
        columns = 14
        spacing = 46
        row_count = 11
        first_x = BOARD_LEFT + (BOARD_WIDTH - (columns - 1) * spacing) / 2

        for row in range(row_count):
            y = 145 + row * 43
            offset = spacing / 2 if row % 2 else 0
            for column in range(columns):
                x = first_x + column * spacing + offset
                pegs.append(make_regular_polygon((x, y), PEG_RADIUS, 6))

        return tuple(pegs)

    @staticmethod
    def _make_bin_dividers() -> tuple[tuple[pygame.Vector2, ...], ...]:
        dividers = []
        for index in range(1, 15):
            x = BOARD_LEFT + SLOT_WIDTH * index
            dividers.append(
                (
                    pygame.Vector2(x - 2, BIN_TOP),
                    pygame.Vector2(x + 2, BIN_TOP),
                    pygame.Vector2(x + 2, BOARD_BOTTOM),
                    pygame.Vector2(x - 2, BOARD_BOTTOM),
                )
            )
        return tuple(dividers)

    @property
    def required_balls(self) -> int:
        return {
            "phase1_bet": 3,
            "phase2_green": 2,
            "phase2_bet1": 1,
            "phase2_bet2": 1,
            "phase2_red": 2,
            "phase3_green": 4,
            "phase3_bet3": 1,
            "phase3_bet4": 1,
            "phase3_red": 4,
        }.get(self.action, 0)

    @property
    def current_guess_kind(self) -> str | None:
        if self.action == "phase1_bet":
            return ("color", "higher_lower", "between_outside", "suit")[
                self.phase1_round
            ]

        return {
            "phase2_bet1": "color",
            "phase2_bet2": "higher_lower",
            "phase3_bet3": "between_outside",
            "phase3_bet4": "suit",
        }.get(self.action)

    @property
    def current_phase(self) -> int:
        if self.action.startswith("phase1"):
            return 1
        if self.action.startswith("phase2") or self.action == "cashout":
            return 2
        return 3

    @property
    def current_values(self) -> tuple[int, ...]:
        return scaled_bin_values(self.current_phase)

    @property
    def previous_cards(self) -> list[Card]:
        if self.action.startswith("phase1"):
            return self.phase1_cards
        return self.risk_cards

    def _guess_options(self) -> tuple[tuple[str, str], ...]:
        options = {
            "color": (("red", "Vermelho"), ("black", "Preto")),
            "higher_lower": (("higher", "Maior"), ("lower", "Menor")),
            "between_outside": (("inside", "Entre"), ("outside", "Fora")),
            "suit": tuple((suit, suit.capitalize()) for suit in SUITS),
        }
        guess_kind = self.current_guess_kind
        return options.get(guess_kind, ()) if guess_kind else ()

    def _can_launch(self) -> bool:
        if self.falling or self.required_balls == 0:
            return False
        if self.action in ("phase2_red", "phase3_red"):
            return len(self.saved_green_slots) == self.required_balls
        if len(self.selected_slots) != self.required_balls:
            return False
        if self.current_guess_kind and self.selected_guess is None:
            return False
        return True

    def _start_batch(self, slots: list[int], kind: str) -> None:
        if len(slots) != self.required_balls:
            raise ValueError("the number of launch positions is incorrect")

        self.last_landed.clear()
        self.active_balls = []
        duplicate_counts: dict[int, int] = {}
        for slot in slots:
            duplicate_index = duplicate_counts.get(slot, 0)
            duplicate_counts[slot] = duplicate_index + 1
            x = DROP_POSITIONS[slot] + (duplicate_index - (slots.count(slot) - 1) / 2) * 11
            self.active_balls.append(
                Ball(
                    pygame.Vector2(x, BOARD_TOP + 33),
                    pygame.Vector2(self.rng.uniform(-10, 10), 0),
                    kind,
                    slot,
                )
            )

        self.falling = True
        self.selected_slots.clear()

    def launch_selected(self) -> None:
        if not self._can_launch():
            return

        action = self.action
        slots = (
            list(self.saved_green_slots)
            if action in ("phase2_red", "phase3_red")
            else list(self.selected_slots)
        )
        if action in ("phase2_green", "phase3_green"):
            self.saved_green_slots = slots
            self._start_batch(slots, "green")
        elif action in ("phase2_red", "phase3_red"):
            self._start_batch(list(self.saved_green_slots), "red")
        else:
            self._start_batch(slots, "white")

    def _draw_card(self) -> Card:
        if not self.deck:
            raise RuntimeError("the deck is empty")
        card = self.deck.pop()
        self.last_card = card
        return card

    def _settle_ball(self, ball: Ball, kind: str) -> int:
        if ball.landed_bin is None:
            raise RuntimeError("cannot settle a ball before it lands")

        value = self.current_values[ball.landed_bin]
        previous_balance = self.balance
        self.balance = adjust_balance(self.balance, value, kind)
        self.balance += ball.bonus_amount
        ball.kind = kind
        return self.balance - previous_balance

    def _settle_free_batch(self) -> None:
        is_green = self.action in ("phase2_green", "phase3_green")
        change = 0

        for ball in self.last_landed:
            kind = "green" if is_green else "red"
            change += self._settle_ball(ball, kind)

        color_name = "verdes" if is_green else "vermelhas"
        sign = "+" if change >= 0 else "-"
        bonus_total = sum(ball.bonus_amount for ball in self.last_landed)
        self.result_message = (
            f"{len(self.last_landed)} bolas {color_name}: "
            f"{sign}{format_money(abs(change))}."
        )
        if bonus_total:
            self.result_message += f" BONUS: +{format_money(bonus_total)}."
        self._advance_after_free_batch()

    def _settle_white_batch(self) -> None:
        card = self._draw_card()
        guess_kind = self.current_guess_kind
        if guess_kind is None or self.selected_guess is None:
            raise RuntimeError("a white-ball bet is missing its guess")

        correct = evaluate_guess(
            guess_kind,
            self.selected_guess,
            card,
            self.previous_cards,
        )
        self.previous_cards.append(card)
        ball_kind = "green" if correct else "red"
        total_change = 0

        for ball in self.last_landed:
            total_change += self._settle_ball(ball, ball_kind)

        result = "acerto" if correct else "erro"
        sign = "+" if total_change >= 0 else "-"
        bonus_total = sum(ball.bonus_amount for ball in self.last_landed)
        self.result_message = (
            f"{card.label()} - {result}: bola {ball_kind}. "
            f"{sign}{format_money(abs(total_change))}."
        )
        if bonus_total:
            self.result_message += f" BONUS: +{format_money(bonus_total)}."
        self.selected_guess = None
        self._advance_after_white_batch()

    def _advance_after_free_batch(self) -> None:
        transitions = {
            "phase2_green": "phase2_bet1",
            "phase2_red": "cashout",
            "phase3_green": "phase3_bet3",
            "phase3_red": "finished",
        }
        next_action = transitions[self.action]
        if next_action == "finished":
            self.final_prize = self.balance
        self.action = next_action

    def _advance_after_white_batch(self) -> None:
        transitions = {
            "phase2_bet1": "phase2_bet2",
            "phase2_bet2": "phase2_red",
            "phase3_bet3": "phase3_bet4",
            "phase3_bet4": "phase3_red",
        }
        if self.action == "phase1_bet":
            self.phase1_round += 1
            if self.phase1_round >= 4:
                self.phase = 2
                self.action = "phase2_green"
                self.result_message += " Banca inicial garantida."
            else:
                self.action = "phase1_bet"
        else:
            self.action = transitions[self.action]

    def _resolve_landed_batch(self) -> None:
        if self.action in ("phase2_green", "phase2_red", "phase3_green", "phase3_red"):
            self._settle_free_batch()
        elif self.action == "phase1_bet":
            card = self._draw_card()
            guess_kind = self.current_guess_kind
            if guess_kind is None or self.selected_guess is None:
                raise RuntimeError("a phase-one bet is missing its guess")

            correct = evaluate_guess(
                guess_kind,
                self.selected_guess,
                card,
                self.phase1_cards,
            )
            self.phase1_cards.append(card)
            ball_kind = "green" if correct else "red"
            total_change = 0
            for ball in self.last_landed:
                total_change += self._settle_ball(ball, ball_kind)

            result = "acerto" if correct else "erro"
            sign = "+" if total_change >= 0 else "-"
            bonus_total = sum(ball.bonus_amount for ball in self.last_landed)
            self.result_message = (
                f"Carta {self.phase1_round + 1}: {card.label()} - {result}. "
                f"{sign}{format_money(abs(total_change))}."
            )
            if bonus_total:
                self.result_message += (
                    f" Inclui BONUS +{format_money(bonus_total)}."
                )
            self.selected_guess = None
            self._advance_after_white_batch()
        else:
            self._settle_white_batch()

    def _finish_cashout(self, accept: bool) -> None:
        if accept:
            self.final_prize = self.balance // 2
            self.result_message = (
                f"Acordo aceito: prêmio garantido de "
                f"{format_money(self.final_prize)}."
            )
            self.action = "finished"
        else:
            self.phase = 3
            self.action = "phase3_green"
            self.result_message = "Acordo recusado. Fase 3: tudo ou nada."

    def _collide_ball(self, ball: Ball, dt: float) -> None:
        ball.velocity.y += GRAVITY * dt
        ball.position += ball.velocity * dt

        if ball.position.x - BALL_RADIUS < BOARD_LEFT:
            ball.position.x = BOARD_LEFT + BALL_RADIUS
            ball.velocity = reflect_velocity(ball.velocity, (1, 0), 0.78)
        elif ball.position.x + BALL_RADIUS > BOARD_RIGHT:
            ball.position.x = BOARD_RIGHT - BALL_RADIUS
            ball.velocity = reflect_velocity(ball.velocity, (-1, 0), 0.78)

        if ball.position.y - BALL_RADIUS < BOARD_TOP:
            ball.position.y = BOARD_TOP + BALL_RADIUS
            ball.velocity = reflect_velocity(ball.velocity, (0, 1), 0.72)

        for peg in self.pegs:
            contact = circle_polygon_contact(ball.position, BALL_RADIUS, peg)
            if contact is None:
                continue

            normal, penetration = contact
            ball.position += normal * (penetration + 0.02)
            if ball.velocity.dot(normal) < 0:
                ball.velocity = reflect_velocity(ball.velocity, normal, 0.68)
                ball.velocity.x += self.rng.uniform(-13, 13)

        self._check_bonus_zones(ball)

        if ball.position.y + BALL_RADIUS >= BIN_TOP:
            for divider in self.dividers:
                contact = circle_polygon_contact(
                    ball.position,
                    BALL_RADIUS,
                    divider,
                )
                if contact is None:
                    continue
                normal, penetration = contact
                ball.position += normal * (penetration + 0.02)
                if ball.velocity.dot(normal) < 0:
                    ball.velocity = reflect_velocity(ball.velocity, normal, 0.35)

        speed = ball.velocity.length()
        if speed > MAX_BALL_SPEED:
            ball.velocity.scale_to_length(MAX_BALL_SPEED)

    def _check_bonus_zones(self, ball: Ball) -> None:
        phase_multiplier = PHASE_MULTIPLIERS[self.current_phase]
        for zone in BONUS_ZONES:
            if (
                zone.name not in ball.triggered_zones
                and circle_polygon_contact(ball.position, BALL_RADIUS, zone.points)
                is not None
            ):
                ball.triggered_zones.add(zone.name)
                ball.bonus_amount += BONUS_BASE_VALUE * phase_multiplier

    def _collide_balls(self) -> None:
        for index, first in enumerate(self.active_balls):
            for second in self.active_balls[index + 1 :]:
                contact = circle_circle_contact(
                    first.position,
                    second.position,
                    BALL_RADIUS,
                )
                if contact is None:
                    continue

                normal, penetration = contact
                correction = normal * ((penetration + 0.01) / 2)
                first.position -= correction
                second.position += correction

                relative_velocity = second.velocity - first.velocity
                normal_speed = relative_velocity.dot(normal)
                if normal_speed < 0:
                    impulse = -(1 + 0.9) * normal_speed / 2
                    first.velocity -= impulse * normal
                    second.velocity += impulse * normal

    def update(self, dt: float) -> None:
        if not self.falling:
            return

        for ball in self.active_balls:
            self._collide_ball(ball, dt)
        self._collide_balls()

        remaining: list[Ball] = []
        for ball in self.active_balls:
            if ball.position.y + BALL_RADIUS >= BOARD_BOTTOM:
                ball.position.y = BOARD_BOTTOM - BALL_RADIUS
                ball.landed_bin = slot_index_at(ball.position.x)
                ball.velocity.update(0, 0)

            if ball.landed_bin is None:
                remaining.append(ball)
            else:
                self.last_landed.append(ball)

        self.active_balls = remaining
        if not self.active_balls:
            self.falling = False
            self._resolve_landed_batch()

    def _select_guess(self, guess: str) -> None:
        valid_guesses = {value for value, _ in self._guess_options()}
        if guess in valid_guesses and not self.falling:
            self.selected_guess = guess

    def _select_slot(self, slot: int) -> None:
        if (
            not self.falling
            and self.action not in ("phase2_red", "phase3_red")
            and self.required_balls > 0
            and len(self.selected_slots) < self.required_balls
        ):
            self.selected_slots.append(slot)

    def handle_key(self, key: int) -> None:
        if key == pygame.K_r:
            self.reset()
        elif key == pygame.K_BACKSPACE and not self.falling:
            if self.selected_slots:
                self.selected_slots.pop()
            elif self.selected_guess is not None:
                self.selected_guess = None
        elif pygame.K_1 <= key <= pygame.K_7:
            self._select_slot(key - pygame.K_1)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            if self.action == "cashout":
                self._finish_cashout(False)
            else:
                self.launch_selected()

    def handle_click(self, position: tuple[int, int]) -> None:
        if (
            not self.falling
            and self.action not in ("phase2_red", "phase3_red")
            and self.required_balls > 0
        ):
            for index, x in enumerate(DROP_POSITIONS):
                launch_area = pygame.Rect(round(x - 24), 81, 48, 48)
                if launch_area.collidepoint(position):
                    self._select_slot(index)
                    return

        for button in self.buttons:
            if not button.enabled or not button.rect.collidepoint(position):
                continue
            if button.action.startswith("guess:"):
                self._select_guess(button.action.split(":", 1)[1])
            elif button.action == "launch":
                self.launch_selected()
            elif button.action == "cashout_yes":
                self._finish_cashout(True)
            elif button.action == "cashout_no":
                self._finish_cashout(False)
            elif button.action == "restart":
                self.reset()
            return

    def _button(
        self,
        screen: pygame.Surface,
        font: pygame.font.Font,
        rect: pygame.Rect,
        label: str,
        action: str,
        enabled: bool = True,
        selected: bool = False,
    ) -> None:
        color = (72, 113, 143) if selected else (49, 66, 83)
        if not enabled:
            color = (38, 47, 58)
        pygame.draw.rect(screen, color, rect, border_radius=6)
        border = (161, 206, 225) if selected else (92, 120, 139)
        pygame.draw.rect(screen, border, rect, width=2, border_radius=6)
        text_color = TEXT_COLOR if enabled else (134, 143, 148)
        label_surface = font.render(label, True, text_color)
        screen.blit(label_surface, label_surface.get_rect(center=rect.center))
        self.buttons.append(Button(rect, label, action, enabled))

    def _action_description(self) -> str:
        descriptions = {
            "phase1_bet": f"Fase 1 - palpite {self.phase1_round + 1}/4",
            "phase2_green": "Fase 2 - escolha 2 bolas verdes",
            "phase2_bet1": "Fase 2 - vermelho ou preto",
            "phase2_bet2": "Fase 2 - maior ou menor",
            "phase2_red": "Fase 2 - cobranca de 2 bolas",
            "cashout": "Acordo de saida",
            "phase3_green": "Fase 3 - escolha 4 bolas verdes",
            "phase3_bet3": "Fase 3 - entre ou fora",
            "phase3_bet4": "Fase 3 - escolha o naipe",
            "phase3_red": "Fase 3 - cobranca de 4 bolas",
            "finished": "Partida encerrada",
        }
        return descriptions[self.action]

    def _draw_card_history(
        self,
        screen: pygame.Surface,
        font: pygame.font.Font,
        x: int,
        y: int,
        title: str,
        cards: list[Card],
    ) -> int:
        screen.blit(font.render(title, True, TEXT_COLOR), (x, y))
        y += 24
        if not cards:
            screen.blit(font.render("Ainda sem cartas", True, (155, 169, 178)), (x, y))
            return y + 24

        max_width = WIDTH - x - 20
        rows: list[str] = []
        current_row = ""
        for card in cards:
            candidate = f"{current_row}   {card.label()}".strip()
            if current_row and font.size(candidate)[0] > max_width:
                rows.append(current_row)
                current_row = card.label()
            else:
                current_row = candidate
        if current_row:
            rows.append(current_row)

        for row in rows:
            screen.blit(font.render(row, True, TEXT_COLOR), (x, y))
            y += 22
        return y + 3

    def draw(self, screen: pygame.Surface, font: pygame.font.Font, small_font: pygame.font.Font) -> None:
        screen.fill(BACKGROUND)
        self.buttons = []

        board_rect = pygame.Rect(
            BOARD_LEFT,
            BOARD_TOP,
            BOARD_WIDTH,
            BOARD_BOTTOM - BOARD_TOP,
        )
        pygame.draw.rect(screen, BOARD_COLOR, board_rect, border_radius=10)
        pygame.draw.rect(screen, RAIL_COLOR, board_rect, width=3, border_radius=10)

        for index, x in enumerate(DROP_POSITIONS):
            selected_count = self.selected_slots.count(index)
            marker_color = BLUE if selected_count else (148, 166, 178)
            pygame.draw.polygon(
                screen,
                marker_color,
                ((round(x), 67), (round(x - 10), 81), (round(x + 10), 81)),
            )
            label = small_font.render(
                f"{index + 1}" + (f" x{selected_count}" if selected_count else ""),
                True,
                TEXT_COLOR,
            )
            screen.blit(label, label.get_rect(center=(round(x), 100)))

        for zone in BONUS_ZONES:
            points = [(round(point.x), round(point.y)) for point in zone.points]
            pygame.draw.polygon(screen, BONUS_ZONE_COLOR, points)
            pygame.draw.polygon(screen, (164, 174, 241), points, width=2)

        for peg in self.pegs:
            points = [(round(point.x), round(point.y)) for point in peg]
            pygame.draw.polygon(screen, (175, 192, 197), points)
            pygame.draw.polygon(screen, (73, 100, 115), points, width=1)

        for zone in BONUS_ZONES:
            label = small_font.render("BONUS", True, TEXT_COLOR)
            center = (
                round(sum(point.x for point in zone.points) / len(zone.points)),
                round(sum(point.y for point in zone.points) / len(zone.points)),
            )
            screen.blit(label, label.get_rect(center=center))

        values = self.current_values
        for index in range(15):
            x = BOARD_LEFT + SLOT_WIDTH * index
            rect = pygame.Rect(round(x), BIN_TOP, round(SLOT_WIDTH) + 1, BOARD_BOTTOM - BIN_TOP)
            color = (43, 61, 76) if index % 2 == 0 else (37, 54, 68)
            pygame.draw.rect(screen, color, rect)
            value_label = small_font.render(
                format_bin_value(values[index]),
                True,
                (246, 202, 117),
            )
            screen.blit(
                value_label,
                value_label.get_rect(
                    center=(round(x + SLOT_WIDTH / 2), BIN_TOP + 28)
                ),
            )
        for divider in self.dividers:
            points = [(round(point.x), round(point.y)) for point in divider]
            pygame.draw.polygon(screen, RAIL_COLOR, points)

        for ball in self.last_landed:
            if ball.landed_bin is None:
                continue
            x = BOARD_LEFT + SLOT_WIDTH * (ball.landed_bin + 0.5)
            color = {"green": GREEN, "red": RED, "white": WHITE}[ball.kind]
            pygame.draw.circle(screen, color, (round(x), BOARD_BOTTOM - 12), BALL_RADIUS)

        for ball in self.active_balls:
            color = {"green": GREEN, "red": RED, "white": WHITE}[ball.kind]
            center = (round(ball.position.x), round(ball.position.y))
            pygame.draw.circle(screen, color, center, BALL_RADIUS)
            pygame.draw.circle(screen, (255, 255, 255), center, BALL_RADIUS, width=1)

        panel_x = 755
        panel_width = WIDTH - panel_x - 20
        title = font.render("PACHINKO: RIDE THE BUS", True, TEXT_COLOR)
        screen.blit(title, (panel_x, 28))
        pygame.draw.line(
            screen,
            (74, 98, 116),
            (panel_x, 61),
            (panel_x + panel_width, 61),
            width=2,
        )

        phase_label = small_font.render(self._action_description(), True, BLUE)
        screen.blit(phase_label, (panel_x, 77))
        balance_label = font.render(
            f"Saldo: {format_money(self.balance)}",
            True,
            (246, 202, 117),
        )
        screen.blit(balance_label, (panel_x, 105))
        phase_max = {1: 25_000, 2: 150_000, 3: 250_000}[self.current_phase]
        screen.blit(
            small_font.render(f"Teto por bola: {format_money(phase_max)}", True, TEXT_COLOR),
            (panel_x, 137),
        )
        bonus_value = BONUS_BASE_VALUE * PHASE_MULTIPLIERS[self.current_phase]
        screen.blit(
            small_font.render(
                f"Zona BONUS: +{format_money(bonus_value)} por bola",
                True,
                TEXT_COLOR,
            ),
            (panel_x, 157),
        )

        history_y = 190
        history_y = self._draw_card_history(
            screen,
            small_font,
            panel_x,
            history_y,
            "Cartas da banca inicial:",
            self.phase1_cards,
        )
        history_y = self._draw_card_history(
            screen,
            small_font,
            panel_x,
            history_y,
            "Sequencia de risco (Fases 2-3):",
            self.risk_cards,
        )
        if self.last_card is not None:
            last_color = RED if self.last_card.is_red else TEXT_COLOR
            screen.blit(
                small_font.render(f"Ultima carta: {self.last_card.label()}", True, last_color),
                (panel_x, history_y),
            )
            history_y += 27

        result_lines = wrap_text(
            self.result_message,
            small_font,
            panel_width,
        )
        for line in result_lines[:2]:
            screen.blit(small_font.render(line, True, TEXT_COLOR), (panel_x, history_y))
            history_y += 20

        controls_y = max(375, history_y + 12)
        if self.action == "cashout":
            offer = self.balance // 2
            screen.blit(
                small_font.render(
                    f"Aceitar leva {format_money(offer)}. Recusar arrisca tudo.",
                    True,
                    TEXT_COLOR,
                ),
                (panel_x, controls_y),
            )
            controls_y += 36
            self._button(
                screen,
                small_font,
                pygame.Rect(panel_x, controls_y, 145, 38),
                "Aceitar acordo",
                "cashout_yes",
            )
            self._button(
                screen,
                small_font,
                pygame.Rect(panel_x + 155, controls_y, 145, 38),
                "Continuar",
                "cashout_no",
            )
        elif self.action == "finished":
            prize = self.final_prize if self.final_prize is not None else self.balance
            screen.blit(
                small_font.render(f"Premio final: {format_money(prize)}", True, GREEN),
                (panel_x, controls_y),
            )
            self._button(
                screen,
                small_font,
                pygame.Rect(panel_x, controls_y + 36, 145, 38),
                "Jogar novamente",
                "restart",
            )
        else:
            guess_kind = self.current_guess_kind
            if guess_kind:
                screen.blit(
                    small_font.render("Escolha seu palpite:", True, TEXT_COLOR),
                    (panel_x, controls_y),
                )
                controls_y += 27
                options = self._guess_options()
                button_width = 145
                for index, (guess, label) in enumerate(options):
                    column = index % 2
                    row = index // 2
                    rect = pygame.Rect(
                        panel_x + column * 155,
                        controls_y + row * 42,
                        button_width,
                        35,
                    )
                    self._button(
                        screen,
                        small_font,
                        rect,
                        label,
                        f"guess:{guess}",
                        enabled=not self.falling,
                        selected=self.selected_guess == guess,
                    )
                controls_y += ((len(options) + 1) // 2) * 42 + 10

            is_penalty = self.action in ("phase2_red", "phase3_red")
            if is_penalty:
                penalty_slots = ", ".join(
                    str(slot + 1) for slot in self.saved_green_slots
                )
                screen.blit(
                    small_font.render(
                        f"Cobranca nas colunas: {penalty_slots}",
                        True,
                        TEXT_COLOR,
                    ),
                    (panel_x, controls_y),
                )
                controls_y += 28
                screen.blit(
                    small_font.render(
                        "A cobranca repete as posicoes verdes.",
                        True,
                        TEXT_COLOR,
                    ),
                    (panel_x, controls_y),
                )
                controls_y += 32
            else:
                selected_text = (
                    ", ".join(str(slot + 1) for slot in self.selected_slots)
                    if self.selected_slots
                    else "nenhuma"
                )
                screen.blit(
                    small_font.render(
                        f"Posicoes escolhidas: {selected_text}",
                        True,
                        TEXT_COLOR,
                    ),
                    (panel_x, controls_y),
                )
                controls_y += 28
                screen.blit(
                    small_font.render(
                        f"Selecione {self.required_balls} posicao(oes) no topo.",
                        True,
                        TEXT_COLOR,
                    ),
                    (panel_x, controls_y),
                )
                controls_y += 32
            self._button(
                screen,
                small_font,
                pygame.Rect(panel_x, controls_y, 145, 38),
                "Soltar vermelhas" if is_penalty else "Soltar bolas",
                "launch",
                enabled=self._can_launch(),
            )
            screen.blit(
                small_font.render("Enter solta | Backspace desfaz", True, (165, 181, 190)),
                (panel_x, controls_y + 48),
            )

        footer = small_font.render("R reinicia | Esc sai | 1-7 escolhe coluna", True, (155, 169, 178))
        screen.blit(footer, (panel_x, HEIGHT - 34))


def wrap_text(
    text: str,
    font: pygame.font.Font,
    max_width: int,
) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current_line = ""

    for word in words:
        candidate = f"{current_line} {word}".strip()
        if current_line and font.size(candidate)[0] > max_width:
            lines.append(current_line)
            current_line = word
        else:
            current_line = candidate

    if current_line:
        lines.append(current_line)
    return lines


def main() -> None:
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption("Pachinko - Ride the Bus")
    clock = pygame.time.Clock()
    font = pygame.font.Font(None, 26)
    small_font = pygame.font.Font(None, 21)
    game = PachinkoGame()

    running = True
    accumulator = 0.0
    while running:
        frame_time = min(clock.tick(FPS) / 1000, 0.05)
        accumulator += frame_time

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False
                else:
                    game.handle_key(event.key)
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                game.handle_click(event.pos)

        while accumulator >= PHYSICS_STEP:
            game.update(PHYSICS_STEP)
            accumulator -= PHYSICS_STEP

        game.draw(screen, font, small_font)
        pygame.display.flip()

    pygame.quit()


if __name__ == "__main__":
    main()
