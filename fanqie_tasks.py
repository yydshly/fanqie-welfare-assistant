from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from functools import cached_property, lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import time

import cv2
import numpy as np

from coin_claim import ClaimError, Device, bounds, claim_identity, compact, exclusive_claim, find_adb, labels
from ledger_amounts import LedgerAmounts
from task_rules import Evidence, LUNCH_REWARD, MEAL_STREAK_DAY2_REWARD, READING_CHALLENGE_SECONDS, RED_DIRECT_LIMIT, TaskStep


TEMPLATES = Path(__file__).with_name("fanqie_templates")


@lru_cache(maxsize=1)
def ledger_amounts() -> LedgerAmounts:
    return LedgerAmounts(TEMPLATES)
WIDTH = 490
PACKAGE = "com.dragon.read"
WELFARE_ACTIVITY = "PolarisMultiTabActivity"
MALL_ACTIVITY = "MallPageActivity"
HOME_ACTIVITY = "SplashActivity"
REWARD_TABS = {"赚钱", "福利", "福利中心", "任务中心"}
HOME_TABS = {"首页", "书城", "分类", "书架", "我的", "听书", "短剧"}
WELFARE_ENTRY_HELP = (
    "请在手机打开番茄免费小说，手动进入底部「赚钱」或「福利」页，关闭遮挡弹窗后再点「扫描福利页」。"
    "如果手动打开后仍报错，请提供番茄版本和手机福利页截图。"
)
DRAW_ACTIVITY = "LuckyCatLynxActivity"
SLEEP_ACTIVITY = "LuckyCatBrowserActivity"
CAR_ACTIVITY = "AnnieXHostActivity"
READER_ACTIVITY = "ReaderActivity"
WELFARE_PROMOS = (
    ("cash_invite_title", (150, 322, 342, 433), "cash_invite_close", (187, 697, 305, 859)),
    ("meal_promo", (140, 220, 350, 321), "meal_promo_close", (191, 862, 303, 1004)),
    ("lucky_promo", (105, 234, 390, 361), "lucky_promo_close", (187, 766, 307, 912)),
    ("vip_promo", (90, 265, 285, 409), "vip_promo_close", (187, 725, 308, 859)),
    ("raffle_promo", (100, 405, 395, 581), "raffle_promo_close", (199, 726, 292, 861)),
    ("booking_sent_heading", (145, 170, 347, 235), "booking_sent_close", (210, 883, 281, 956)),
    ("signin_day2_heading", (56, 243, 284, 297), "signin_welfare_close", (220, 813, 274, 870)),
    ("daily_signin_dialog", (45, 200, 295, 415), "daily_signin_close", (190, 735, 293, 925)),
    ("piggy_result", (133, 405, 370, 554), "piggy_close", (190, 708, 302, 838)),
    ("float_result", (118, 270, 383, 407), "float_close", (186, 731, 300, 858)),
)
BROWSE_REWARD = 100
BROWSE_ALTERNATE_REWARD = 360
RETURN_REWARD = 23400
RETURN_DAY2_REWARD = 46800
DAILY_SIGNIN_REWARD = 2828
DAILY_SIGNIN_DAY2_REWARD = 10528
DAILY_SIGNIN_7068_REWARD = 7068
SHOP_RECORD = ("browse_record", "browse_amount")
SHOP_ALTERNATE_RECORD = ("browse_record", "browse_ledger_360")
RETURN_RECORD = ("return_record", "return_ledger_amount")
RETURN_DAY2_RECORD = ("return_record", "return_day2_ledger_amount")
RETURN_RECORDS = {RETURN_REWARD: RETURN_RECORD, RETURN_DAY2_REWARD: RETURN_DAY2_RECORD}
DAILY_SIGNIN_RECORD = ("daily_signin_record", "daily_signin_ledger_amount")
DAILY_SIGNIN_DAY2_RECORD = ("daily_signin_record", "+10528")
DAILY_SIGNIN_RECORDS = {
    DAILY_SIGNIN_REWARD: DAILY_SIGNIN_RECORD,
    DAILY_SIGNIN_DAY2_REWARD: DAILY_SIGNIN_DAY2_RECORD,
    DAILY_SIGNIN_7068_REWARD: ("daily_signin_record", "+7068"),
}
DINNER_RECORD = ("meal_record", "meal_79_amount")
LUNCH_RECORD = ("meal_record", "+160")
MEAL_BONUS_RECORD = ("meal_bonus_record", "meal_35_amount")
MEAL_STREAK_DAY2_RECORD = ("meal_bonus_record", "+154")
PIGGY_RECORD = ("piggy_record", "piggy_ledger_88")
FLOAT_RECORD = ("float_record", "float_ledger_90")
FLOAT_RECORD_88 = ("float_record", "float_ledger_88")
FLOAT_RECORD_83 = ("float_record", "float_ledger_83")
FLOAT_RECORD_75 = ("float_record", "float_ledger_75")
FLOAT_RECORD_76 = ("float_record", "+76")
FLOAT_RECORD_78 = ("float_record", "+78")
FLOAT_RECORD_79 = ("float_record", "+79")
FLOAT_RECORD_68 = ("float_record", "float_ledger_68")
FLOAT_RECORDS = {
    68: FLOAT_RECORD_68, 75: FLOAT_RECORD_75, 76: FLOAT_RECORD_76, 78: FLOAT_RECORD_78,
    79: FLOAT_RECORD_79, 83: FLOAT_RECORD_83, 88: FLOAT_RECORD_88, 90: FLOAT_RECORD,
}
RED_TEN_RECORD = ("red_ten_record", "red_ten_ledger_400")
WATER_RECORD = ("water_record", "water_ledger_94")
DRAW_STREAK_RECORD = ("draw_streak_record", "draw_ledger_38")
TIMED_RECORD = ("timed_record", "timed_ledger_189")
CAR_DAILY_RECORD = ("car_daily_record", "car_daily_ledger_388")
READ_CHALLENGE_RECORD = ("reading_challenge_record", "reading_challenge_ledger_98")
READ_CHALLENGE_105_RECORD = ("reading_challenge_record", "+105")
READING_772_RECORD = ("reading_772_record", "+772")
BOOK_DUE_RECORD = ("book_due_record", "+1197")
BOOK_DUE_REWARD = 1197
SLEEP_CLAIM_RECORD = ("sleep_claim_record", "+132")
SLEEP_CLAIM_REWARD = 132
RAIN_RECORD = ("rain_record", "rain_ledger_53")
RAIN_TASK = "金币红包雨"
PIGGY_TASK = "顶部存钱罐"
FLOAT_TASK = "悬浮宝箱"
CURRENT_CARD_TITLES = frozenset({
    "street_shop_title", "jump_game_title", "lucky_draw_title",
    "water_reward_title", "daily_extra_title", "skip_cash_03",
    "continuous_video_title", "home_shortcut_title", "timed_reward_title",
    "audiobook_title", "skip_cash_sign_in", "car_daily_title",
    "short_stories_title", "live_coin_title", "game_coin_title",
    "quiz_coin_title", "pop_bubbles_title", "skip_share_book",
    "skip_electric_bill", "skip_card_repay", "write_novel_title",
    "skip_music_install", "skip_invite_friends", "skip_add_vehicle",
    "newbie_reward_title", "skip_invite_new", "skip_invite_vip",
    "skip_invite_read", "sign_in_tomorrow", "skip_donation_coins",
})


@dataclass(frozen=True)
class Match:
    x: int
    y: int
    width: int
    height: int
    score: float

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.width // 2, self.y + self.height // 2


@lru_cache(maxsize=None)
def template(name: str) -> np.ndarray:
    return cv2.imdecode(
        np.frombuffer((TEMPLATES / f"{name}.png").read_bytes(), dtype=np.uint8),
        cv2.IMREAD_GRAYSCALE,
    )


@lru_cache(maxsize=None)
def scaled_template(name: str, scale: float) -> np.ndarray:
    image = template(name)
    if scale == 1:
        return image
    height, width = image.shape
    return cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_CUBIC)


class Frame:
    def __init__(self, data: bytes):
        pixels = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if pixels is None:
            raise ClaimError("无法读取手机画面。")
        height, self.width = pixels.shape
        if height <= self.width:
            raise ClaimError("请在竖屏使用番茄任务脚本。")
        self.height = round(WIDTH * height / self.width)
        self.pixels = cv2.resize(pixels, (WIDTH, self.height), interpolation=cv2.INTER_AREA)

    def device_point(self, x: int, y: int) -> tuple[int, int]:
        return round(x * self.width / WIDTH), round(y * self.width / WIDTH)

    def matches(
        self, name: str, region: tuple[int, int, int, int], threshold=0.86, *, scales=(1.0, 1.04, 1.06)
    ) -> list[Match]:
        left, top, right, bottom = region
        top = max(0, top)
        left = max(0, left)
        area = self.pixels[top:bottom, left:right]
        for scale in scales:
            hits = self.match_at_scale(name, area, (left, top), threshold, scale)
            if hits:
                return hits
        return []

    @staticmethod
    def match_at_scale(
        name: str, area: np.ndarray, offset: tuple[int, int], threshold: float, scale: float
    ) -> list[Match]:
        image = scaled_template(name, scale)
        height, width = image.shape
        if area.shape[0] < height or area.shape[1] < width:
            return []
        scores = cv2.matchTemplate(area, image, cv2.TM_CCOEFF_NORMED)
        hits = []
        while True:
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if not np.isfinite(score) or score < threshold:
                break
            hits.append(Match(x + offset[0], y + offset[1], width, height, float(score)))
            scores[max(0, y - height // 2):y + height // 2 + 1,
                   max(0, x - width // 2):x + width // 2 + 1] = -1
        return hits

    def match(self, name: str, region: tuple[int, int, int, int], threshold=0.86) -> Match | None:
        hits = self.matches(name, region, threshold)
        return hits[0] if len(hits) == 1 else None

    def header(self, name: str) -> Match | None:
        area = (15, 42, WIDTH - 15, round(self.height * 0.11))
        hit = self.match(name, area)
        if hit is not None or name != "welfare":
            return hit
        hits = self.matches(name, area, 0.91, scales=(0.88, 0.92, 0.95, 0.98, 1.10, 1.14, 1.20))
        return hits[0] if len(hits) == 1 else None

    def welfare(self) -> bool:
        return self.header("welfare") is not None

    @cached_property
    def welfare_card_scales(self) -> tuple[float, ...]:
        header = self.header("welfare")
        if header and header.x >= 45:
            return (0.96, 0.98, 0.94, 1.0)
        return (1.0, 1.04, 1.06)

    def card_match(self, name: str, region: tuple[int, int, int, int], threshold: float) -> Match | None:
        hits = self.matches(name, region, threshold, scales=self.welfare_card_scales)
        return hits[0] if len(hits) == 1 else None

    def task_card_title(self, name: str, region: tuple[int, int, int, int], threshold: float) -> Match | None:
        title = self.card_match(name, region, threshold)
        if title is None and name in CURRENT_CARD_TITLES:
            return self.card_match(f"current_{name}", region, 0.91)
        return title

    def welfare_dimmed(self) -> bool:
        return np.median(self.pixels[57:101, 350:464]) < 120 and self.welfare()

    def welfare_promo(self) -> tuple[str, tuple[int, int, int, int]] | None:
        if self.timed_received():
            return "timed_received_close", (214, 732, 278, 803)
        if self.timed_open():
            return "timed_close", (9, 539, 60, 606)
        if self.reading_challenge_direct():
            return "reading_challenge_choice_close", (212, 737, 279, 808)
        if self.reading_reward_modal():
            return "reading_offer_close", (210, 647, 282, 726)
        if self.welfare_dimmed() and self.piggy_655_direct_choice():
            return "piggy_choice_close", (209, 717, 284, 789)
        if self.flip_reward_modal():
            return "flip_free_close", (210, 670, 281, 769)
        if self.welfare() and self.match("piggy_choice_result", (133, 405, 370, 554), 0.94) and self.match(
            "piggy_result_88", (160, 490, 333, 610), 0.93
        ):
            return "piggy_choice_close", (215, 733, 276, 796)
        if self.match("coin_rain_result", (85, 305, 408, 402), 0.94) and self.match(
            "coin_rain_zero", (178, 376, 310, 453), 0.97
        ):
            return "coin_rain_back", (154, 703, 337, 772)
        for title, area, close, close_area in WELFARE_PROMOS:
            if self.match(title, area, 0.9):
                if title == "piggy_result" and self.welfare_dimmed() and not self.match(close, close_area, 0.90):
                    center = (226, 739, 266, 804)
                    if self.match("piggy_choice_close", center, 0.90):
                        return "piggy_choice_close", center
                return close, close_area
        if self.welfare_dimmed():
            signin_close = (214, round(self.height * 0.73), 278, round(self.height * 0.84))
            if self.signin_today_dialog() and self.match("signin_today_close", signin_close, 0.93):
                return "signin_today_close", signin_close
            chest_close = (213, round(self.height * 0.63), 278, round(self.height * 0.74))
            if self.match("float_choice_title", (102, 309, 391, 399), 0.94) and self.match(
                "float_choice_close", chest_close, 0.94
            ):
                return "float_choice_close", chest_close
            return_close = (199, 735, 290, self.height - 70)
            if self.match("return_dialog", (57, 220, 235, round(self.height * 0.43)), 0.94) and self.match(
                "return_close", return_close, 0.90
            ):
                return "return_close", return_close
            area = (216, round(self.height * 0.58), 274, round(self.height * 0.90))
            if self.match("dim_welfare_close", area, 0.94):
                return "dim_welfare_close", area
        return None

    def footer(self) -> bool:
        return self.match("footer", (100, 115, 376, self.height)) is not None

    def balance_link(self) -> Match | None:
        area = (20, 108, 140, round(self.height * 0.26))
        return self.match("coin_earnings", area) or self.match("embedded_coin_earnings", area)

    def returning_expand_button(self) -> Match | None:
        group = self.card_match("return_group", (22, 205, 210, round(self.height * 0.52)), 0.86)
        if group is None:
            return None
        return self.card_match("return_expand", (166, group.y + 86, 315, group.y + 220), 0.90)

    def daily_expand_button(self) -> Match | None:
        charity = self.card_match("skip_donation_coins", (18, 135, 175, self.height - 40), 0.90)
        if charity:
            return self.match("daily_group_expand", (201, charity.y - 103, 292, charity.y - 34), 0.91)
        return None

    def browse_button(self) -> Match | None:
        title = self.match("browse_task", (21, 111, 205, self.height - 55), 0.81)
        if title is None:
            return None
        return self.match("browse_button", (330, title.y - 10, 468, title.y + 63), 0.85)

    def browse_sheet_action(self) -> Match | None:
        if not self.match("browse_sheet", (140, 560, 350, self.height - 90)):
            return None
        return self.match("browse_sheet_button", (170, 780, 325, self.height))

    def browse_resume_action(self) -> Match | None:
        if not self.match("browse_resume_100", (175, 450, 320, 570), 0.92):
            return None
        return self.match("browse_resume_action", (175, 580, 320, 668), 0.92)

    def shop_wallet(self, name: str, threshold: float) -> Match | None:
        area = (12, round(self.height * 0.58), 85, round(self.height * 0.79))
        return self.match(name, area, threshold)

    def activity_button(self, name: str, action: str) -> Match | None:
        title = self.card_match(name, (18, 108, 290, self.height - 40), 0.81)
        if title is None:
            return None
        return self.card_match(action, (348, title.y - 9, 468, title.y + 61), 0.88)

    def daily_extra_button(self) -> Match | None:
        title = self.card_match("daily_extra_title", (18, 108, 208, self.height - 45), 0.86)
        if not title or not self.card_match("daily_extra_hint", (23, title.y + 20, 240, title.y + 64), 0.88):
            return None
        return self.card_match("daily_extra_action", (348, title.y - 4, 466, title.y + 57), 0.9)

    def daily_coins_entry(self) -> Match | None:
        title = self.card_match("daily_coins", (20, 108, 151, self.height - 48), 0.88)
        if title:
            return self.card_match("daily_coins_open", (348, title.y - 7, 469, title.y + 57), 0.90)
        return None

    def car_daily_entry(self) -> Match | None:
        title = self.card_match("car_daily_title", (18, 108, 206, self.height - 53), 0.88)
        if title and self.card_match(
            "car_rule_15", (24, title.y + 19, 177, title.y + 63), 0.89
        ) and self.card_match("car_amount_388", (179, title.y - 8, 233, title.y + 38), 0.90):
            return self.card_match("car_daily_open", (348, title.y - 6, 469, title.y + 57), 0.88)
        return None

    def car_service(self) -> bool:
        return bool(self.match("car_service_header", (146, 55, 337, 118), 0.95))

    def car_browse_done(self) -> bool:
        return self.car_service() and bool(self.match("car_done_badge_text", (377, 522, 490, 804), 0.89))

    def car_exit_wheel(self) -> bool:
        return bool(self.match("car_wheel_header", (61, 177, 430, 262), 0.95))

    def reading_card_rewards(self, title: Match) -> list[int]:
        labeled = []
        amount_area = (18, title.y + 47, 465, min(title.y + 126, self.height - 22))
        for amount in (209, 307, 793):
            number = self.match(f"reading_tier_amount_{amount}", amount_area, 0.94)
            if number and self.match(
                "reading_tier_claim", (number.x - 17, number.y + 23, number.x + 48, number.y + 69), 0.92
            ):
                labeled.append(amount)
        return labeled

    def reading_reward_772(self) -> Match | None:
        title = self.card_match("reading_video", (18, 108, 290, self.height - 16), 0.81)
        if not title:
            return None
        amount = self.match("reading_tier_amount_772", (29, title.y + 52, 90, title.y + 110), 0.95)
        if amount:
            return self.match("reading_tier_claim_772", (amount.x - 14, amount.y + 26, amount.x + 48, amount.y + 75), 0.95)
        return None

    def reading_reward_modal(self) -> bool:
        return bool(self.welfare_dimmed() and self.match(
            "reading_offer_title", (54, 270, 201, 336), 0.95,
        ) and self.match("reading_offer_video", (280, 483, 409, 546), 0.95))

    def reading_772_direct(self) -> Match | None:
        if self.reading_reward_modal() and self.match(
            "reading_offer_772", (91, 447, 201, 507), 0.95,
        ) and self.match("reading_offer_base", (93, 486, 194, 545), 0.95):
            return self.match("reading_offer_take_772", (90, 546, 206, 610), 0.95)
        return None

    def flip_reward_modal(self) -> bool:
        if not self.welfare_dimmed() or not self.match("flip_free_heading", (72, 342, 423, 410), 0.95):
            return False
        return bool(
            self.match("flip_video_gate", (145, 573, 356, 657), 0.94)
            or self.match("flip_free_button", (151, 589, 350, 663), 0.95)
        )

    def reading_challenge_ready(self, amount: int = 98) -> Match | None:
        title = self.card_match("reading_challenge", (18, 109, 189, self.height - 128), 0.88)
        if not title:
            return None
        region = (23, title.y + 47, 167, title.y + 129)
        name = "reading_ready_105" if amount == 105 else "reading_challenge_ready_98"
        if self.card_match(name, region, 0.94):
            return self.card_match("reading_challenge_claim", (357, title.y - 7, 472, title.y + 57), 0.93)
        return None

    def reading_challenge_start(self) -> Match | None:
        title = self.card_match("reading_challenge", (18, 109, 212, self.height - 130), 0.88)
        if title and self.card_match("reading_start_105", (25, title.y + 42, 150, title.y + 137), 0.94):
            return self.card_match("reading_challenge_button", (353, title.y - 7, 471, title.y + 66), 0.89)
        return None

    def reading_challenge_direct(self, amount: int = 98) -> Match | None:
        if amount == 105:
            if self.match("reading_105_window", (119, 312, 371, 399), 0.94) and self.match(
                "reading_105_video", (159, 587, 333, 643), 0.94
            ):
                return self.match("reading_105_direct", (163, 646, 328, 701), 0.95)
            return None
        if self.match("reading_challenge_dialog", (125, 315, 366, 402), 0.95) and self.match(
            "reading_challenge_direct_digits", (239, 654, 283, 694), 0.94
        ):
            return self.match("reading_challenge_direct_98", (153, 644, 338, 704), 0.95)
        return None

    def rain_entry(self) -> Match | None:
        if self.welfare_card_scales[0] >= 1:
            return self.activity_button("red_packet", "coin_rain_open")
        title = self.card_match("red_packet", (18, 108, 198, self.height - 52), 0.87)
        if title:
            return self.match("rain_open_standalone", (352, title.y - 5, 468, title.y + 54), 0.89)
        return None

    def rain_result_visible(self) -> bool:
        return bool(
            self.match("rain_result_heading", (84, 288, 413, 435), 0.91)
            or self.match("coin_rain_result", (84, 303, 413, 435), 0.91)
        )

    def rain_packet(self) -> Match | None:
        if np.median(self.pixels[125:143, 323:397]) < 170 or np.median(self.pixels[142:173, 357:390]) > 100:
            return None
        hits = [
            hit
            for name in ("rain_packet_upper", "rain_packet_middle", "rain_packet_lower")
            for hit in self.matches(name, (25, 175, 466, 898), 0.83, scales=(1.0, 0.94, 0.86))
        ]
        return max(hits, key=lambda hit: hit.score, default=None)

    def rain_direct_reward(self) -> Match | None:
        if self.rain_result_visible() and self.match("rain_result_10", (156, 359, 333, 430), 0.94):
            return self.match("rain_direct_claim", (183, 746, 310, 812), 0.95)
        return None

    def draw_open(self) -> bool:
        return bool(self.match("draw_detail", (10, 88, 306, 221), 0.93))

    def draw_streak_ready(self) -> Match | None:
        if self.draw_open() and self.match("draw_streak_zero", (27, 803, 199, 875), 0.94):
            return self.match("draw_streak_38", (34, 907, 103, 1004), 0.95)
        return None

    def draw_streak_done(self) -> bool:
        return self.draw_open() and bool(self.match("draw_streak_38_done", (35, 899, 110, 1012), 0.94))

    def sleep_open(self) -> bool:
        return bool(self.match("sleep_detail", (163, 107, 338, 170), 0.94))

    def sleep_ready_button(self) -> Match | None:
        if self.sleep_open():
            return self.match("sleep_ready", (146, 979, 338, self.height - 20), 0.95)
        return None

    def sleep_is_active(self) -> bool:
        return self.sleep_open() and bool(
            self.match("sleep_active", (17, 202, 300, 282), 0.93)
            and self.match("sleep_wake", (144, 973, 336, self.height - 19), 0.94)
        )

    def sleep_card_active(self, title: Match) -> bool:
        return bool(self.match("sleep_active_card_hint", (24, title.y + 19, 268, title.y + 62), 0.86))

    def sleep_claim_entry(self) -> Match | None:
        title = self.card_match("sleep_reward", (18, 108, 206, self.height - 75), 0.84)
        if title:
            return self.match("sleep_due_button", (348, title.y - 7, 472, title.y + 58), 0.92)
        return None

    def sleep_direct_132(self) -> Match | None:
        if self.sleep_open() and self.match("sleep_claim_hi", (23, 207, 323, 286), 0.94) and self.match(
            "sleep_due_badge_132", (219, 533, 296, 589), 0.93
        ):
            return self.match("sleep_direct_132", (166, 1009, 333, 1080), 0.95)
        return None

    def sleep_132_result(self) -> Match | None:
        if self.sleep_open() and self.match("sleep_result_title", (182, 454, 327, 533), 0.93) and self.match(
            "sleep_result_132", (166, 522, 320, 626), 0.93
        ):
            return self.match("piggy_choice_close", (202, 746, 292, 848), 0.90)
        return None

    def timed_open(self) -> bool:
        return bool(self.match("timed_detail", (153, 534, 343, 626), 0.95))

    def timed_card_wait(self) -> Match | None:
        title = self.match("timed_reward_title", (19, 108, 176, self.height - 48), 0.88)
        if title and self.match("timed_card_wait_hint", (25, title.y + 24, 161, title.y + 71), 0.87):
            return self.match("timed_card_tomorrow", (348, title.y - 4, 468, title.y + 58), 0.90)
        return None

    def timed_ready(self) -> Match | None:
        if not self.timed_open() or not self.match("timed_19_hour", (90, 623, 268, 725), 0.95):
            return None
        if self.match("timed_window_prefix", (145, 828, 312, 883), 0.84) and self.match(
            "timed_digits_189", (236, 760, 290, 811), 0.95
        ):
            return self.match("timed_claim_189", (138, 747, 365, 825), 0.95)
        return None

    def timed_done(self) -> bool:
        return self.timed_open() and bool(
            self.match("timed_tomorrow", (173, 754, 320, 815), 0.93)
            and self.match("timed_done_hint", (136, 829, 358, 882), 0.91)
        )

    def timed_received(self) -> bool:
        return self.welfare() and bool(
            self.match("piggy_choice_result", (133, 405, 370, 554), 0.93)
            and self.match("timed_received_189", (152, 492, 334, 596), 0.95)
        )

    def water_entry(self, supplement=False) -> Match | None:
        title = self.match("water_reward_title", (18, 108, 170, self.height - 72), 0.90)
        if not title:
            return None
        subtitle = (26, title.y + 23, 163, title.y + 68)
        action = (352, title.y + 4, 463, title.y + 58)
        if supplement:
            if self.match("water_makeup_hint", subtitle, 0.92):
                return self.match("water_extra_button", action, 0.95)
            return None
        offer = self.match("water_direct_94", subtitle, 0.95)
        if offer and self.match(
            "water_card_digits_94", (offer.x + 53, offer.y, offer.x + 78, offer.y + offer.height), 0.94
        ):
            return self.match("water_direct_button", action, 0.95)
        return None

    def water_open(self) -> bool:
        return bool(self.match("water_detail_title", (115, 65, 377, 237), 0.94))

    def water_detail_direct(self) -> Match | None:
        if not self.water_open() or self.match("water_choice", (108, 328, 390, 425), 0.95):
            return None
        button = self.match("water_detail_direct_94", (135, 906, 360, 983), 0.95)
        if button and self.match(
            "water_button_digits_94", (button.x + 61, button.y, button.x + 94, button.y + button.height), 0.95
        ):
            return button
        return None

    def water_uses_video(self) -> bool:
        return self.water_open() and any(
            self.match(name, (130, 926, 283, 975), 0.92)
            for name in ("water_detail_ad", "water_detail_ad_two_digits")
        )

    def water_direct_choice(self) -> Match | None:
        if not self.water_open() or not self.match("water_choice", (108, 328, 390, 425), 0.95):
            return None
        if self.match("water_choice_direct", (87, 575, 202, 640), 0.95) and self.match(
            "water_choice_digits_94", (113, 652, 147, 691), 0.95
        ):
            return self.match("water_choice_94", (66, 642, 214, 701), 0.95)
        return None

    def red_ten_card_progress(self, title: Match) -> int | None:
        captions = {0: "red_ten_progress", 1: "red_ten_first_done", 4: "red_ten_card_four"}
        region = (25, title.y + 15, 260, title.y + 71)
        if self.welfare_card_scales[0] < 1 and self.match("red_ten_card_four_standalone", region, 0.92):
            return 4
        states = {count for count, name in captions.items() if self.card_match(name, region, 0.90)}
        if self.card_match("red_card_today_zero", region, 0.94):
            states.add(0)
        return next(iter(states)) if len(states) == 1 else None

    def red_ten_card_title(self) -> Match | None:
        region = (18, 108, 230, self.height - 52)
        return self.card_match("red_ten_title", region, 0.81) or self.card_match("red_card_today_title", region, 0.91)

    def red_ten_card_action(self) -> Match | None:
        title = self.red_ten_card_title()
        if title:
            region = (348, title.y - 9, 469, title.y + 63)
            return self.card_match("red_ten_entry", region, 0.88) or self.card_match("red_card_today_action", region, 0.93)
        return None

    def red_ten_open(self) -> bool:
        return bool(self.match("red_ten_detail", (75, 82, 429, 189), 0.93))

    def red_ten_detail_progress(self, amount: int) -> bool:
        if amount == 5:
            progress = self.match("red_ten_count_five", (341, 931, 450, 989), 0.96)
            return bool(progress and self.match("red_ten_number_five", (386, 944, 410, 970), 0.96))
        if amount >= 2:
            progress = self.match(f"red_ten_progress_{amount}", (341, 931, 450, 989), 0.95)
            return bool(progress and self.match(
                f"red_ten_digit_{amount}",
                (progress.x + 31, progress.y, progress.x + 48, progress.y + progress.height), 0.94,
            ))
        name = ("red_ten_zero_detail", "red_ten_one_detail")[amount]
        progress = self.match(name, (320, 875, 458, self.height - 35), 0.92)
        return bool(progress and self.match(
            f"red_ten_detail_digit_{amount}",
            (progress.x + 37, progress.y + 3, progress.x + 51, progress.y + 25), 0.94,
        ))

    def red_ten_video_round(self) -> bool:
        return self.red_ten_open() and bool(
            self.match("red_ten_video_round", (142, 435, 363, 499), 0.94)
            or self.match("red_ten_video_unlock", (51, 804, 351, 879), 0.94)
            or self.match("red_ten_watch_super", (52, 805, 349, 881), 0.95)
        )

    def red_ten_progress(self) -> int | None:
        rounds = [amount for amount in range(RED_DIRECT_LIMIT + 1) if self.red_ten_detail_progress(amount)]
        return rounds[0] if len(rounds) == 1 else None

    def red_ten_open_button(self, completed: int) -> Match | None:
        if not self.red_ten_open() or self.red_ten_video_round() or self.red_ten_progress() != completed:
            return None
        if self.match("red_ten_choice", (110, 282, 370, 396), 0.93):
            return None
        return self.match("red_ten_first_open", (191, 510, 300, 650), 0.9)

    def red_ten_direct_button(self) -> Match | None:
        if not self.red_ten_open() or not self.match("red_ten_choice", (110, 282, 370, 396), 0.93):
            return None
        if not self.match("red_ten_direct_label", (53, 438, 213, 516), 0.92):
            return None
        offer = self.match("red_ten_direct_400", (55, 583, 217, 685), 0.94)
        if offer and self.match(
            "red_ten_digits_400", (offer.x + 30, offer.y, offer.x + 63, offer.y + offer.height), 0.94
        ):
            return offer
        return None

    def piggy_choice_entry(self) -> Match | None:
        if not self.balance_link():
            return None
        if high_offer := self.piggy_655_entry():
            return high_offer
        entry = self.match("header_case_296", (356, 174, 477, 271), 0.94)
        if entry and self.match(
            "piggy_digits_296", (entry.x + 10, entry.y, entry.x + 40, entry.y + entry.height), 0.95
        ):
            return entry
        return None

    def piggy_655_entry(self) -> Match | None:
        return self.match("piggy_655_entry", (350, 176, 477, 246), 0.96) if self.balance_link() else None

    def piggy_655_direct_choice(self) -> Match | None:
        if not self.match("piggy_choice_title", (109, 301, 387, 411), 0.94):
            return None
        labels = (
            ("piggy_655_direct_amount", (118, 503, 177, 562)),
            ("piggy_655_own_label", (91, 551, 201, 595)),
            ("piggy_655_video_amount", (304, 503, 386, 562)),
            ("piggy_655_video_label", (289, 550, 400, 595)),
        )
        if all(self.match(name, region, 0.95) for name, region in labels):
            return self.match("piggy_655_direct_button", (88, 607, 202, 668), 0.95)
        return None

    def piggy_direct_choice(self) -> Match | None:
        if self.match("piggy_choice_title", (109, 301, 387, 411), 0.95) and self.match(
            "piggy_choice_own", (87, 542, 211, 603), 0.94
        ) and self.match("piggy_choice_88", (106, 494, 190, 566), 0.96):
            return self.match("piggy_choice_direct", (86, 604, 212, 667), 0.95)
        return None

    @property
    def floating_label_bottom(self) -> int:
        return self.height - (10 if self.welfare_card_scales[0] < 1 else 34)

    def floating_label(self) -> Match | None:
        return self.match(
            "float_possible_reward", (366, round(self.height * 0.86), 466, self.floating_label_bottom), 0.90
        )

    def chest_offer(self, task: str) -> tuple[Match, int] | None:
        if task == PIGGY_TASK and self.balance_link():
            if entry := self.piggy_choice_entry():
                return entry, 88
            offer = self.match("header_case_88", (356, 174, 477, 271), 0.93)
            if offer and self.match(
                "piggy_digits_88", (offer.x + 11, offer.y, offer.x + 29, offer.y + offer.height), 0.94
            ):
                return offer, 88
        if task == FLOAT_TASK:
            offer = self.floating_label()
            if offer:
                region = (offer.x + 43, offer.y - 3, offer.x + 63, offer.y + offer.height + 2)
                amounts = [amount for amount in FLOAT_RECORDS if self.match(f"float_digits_{amount}", region, 0.95)]
                if len(amounts) == 1:
                    return offer, amounts[0]
        return None

    def chest_waiting(self, task: str) -> str | None:
        if task == PIGGY_TASK and self.balance_link() and self.match("piggy_empty", (370, 177, 466, 263)):
            return "accumulating"
        if task == FLOAT_TASK and self.match(
            "float_wait", (386, round(self.height * 0.86), 480, self.floating_label_bottom), 0.88
        ):
            return "cooldown"
        return None

    def booking_pending(self) -> Match | None:
        title = self.match("book_reward", (18, 108, 290, self.height - 21), 0.81)
        if title is None:
            return None
        return self.match("book_card_wait", (24, title.y + 17, 208, title.y + 68), 0.84) or self.match(
            "book_pending_button", (349, title.y - 8, 466, title.y + 58), 0.87
        )

    def booking_open(self) -> bool:
        return self.match("book_detail", (45, 85, 449, 210), 0.9) is not None

    def booking_due(self) -> Match | None:
        title = self.card_match("book_reward", (18, 108, 220, self.height - 65), 0.84)
        if title and self.match("book_due_1764", (146, title.y - 11, 204, title.y + 30), 0.94) and self.match(
            "book_due_hint", (25, title.y + 15, 252, title.y + 56), 0.94
        ):
            return self.match("book_due_button", (349, title.y - 5, 465, title.y + 58), 0.94)
        return None

    def booking_due_direct(self) -> Match | None:
        if self.booking_open() and self.match("book_watch_1764", (150, 555, 346, 626), 0.95):
            return self.match("book_direct_1197", (165, 727, 333, 796), 0.95)
        return None

    def booking_due_result(self) -> Match | None:
        if self.booking_open() and self.match("book_due_received", (154, 402, 346, 474), 0.94) and self.match(
            "book_due_result_amount", (179, 465, 316, 554), 0.94
        ):
            return self.match("book_due_result_close", (213, 703, 281, 773), 0.93)
        return None

    def booking_next_button(self) -> Match | None:
        if self.match("book_continue_1158", (188, 568, 310, 634), 0.95):
            return self.match("book_continue_button", (180, 667, 309, 722), 0.95)
        return self.match("book_confirm", (140, 550, 355, 815), 0.9)

    def booking_next_receipt(self) -> Match | None:
        if self.match("book_continue_sent", (174, 444, 322, 491), 0.94):
            return self.match("book_continue_close", (211, 683, 278, 746), 0.93)
        return None

    def booking_shortcut_sheet(self) -> Match | None:
        return self.match("book_shortcut_sheet", (80, 906, 408, 974), 0.94) if self.booking_open() else None

    def meal_open(self) -> bool:
        return self.match("meal_detail", (40, 68, 450, 210), 0.88) is not None

    def meal_bonus_button(self) -> Match | None:
        label = self.match("meal_first_bonus", (41, 1018, 126, self.height - 12), 0.89)
        if label is None:
            return None
        return self.match("meal_bonus_35", (45, label.y - 125, 121, label.y - 9), 0.93)

    def meal_dinner_button(self) -> Match | None:
        return self.match("meal_dinner", (138, 650, 352, 900), 0.92)

    def meal_lunch_button(self) -> Match | None:
        if self.meal_open() and self.match("meal_lunch_window", (71, 306, 290, 360), 0.94):
            return self.match("meal_lunch_160", (147, 742, 344, 800), 0.95)
        return None

    def meal_streak_day2_button(self) -> Match | None:
        if self.meal_open() and self.match("meal_streak_second_ready", (130, 1030, 207, 1082), 0.95):
            return self.match("meal_streak_second_154", (138, 951, 189, 997), 0.95)
        return None

    def meal_dinner_claimed(self) -> bool:
        return bool(self.match("meal_dinner_done", (250, 678, 338, 731), 0.86))

    def meal_bonus_claimed(self) -> bool:
        return bool(self.match("meal_bonus_done", (40, 1018, 126, self.height - 12), 0.9))

    def meal_slots_ready(self) -> bool:
        return bool(
            (self.meal_dinner_button() or self.meal_dinner_claimed())
            and (self.meal_bonus_button() or self.meal_bonus_claimed())
        )

    def returning_reward_button(self) -> Match | None:
        title = self.match("returning", (18, 108, 290, self.height - 16))
        if title is None:
            return None
        if not self.match("return_sign_in", (78, title.y, 250, title.y + 70)):
            return None
        first_day = (20, title.y + 60, 96, title.y + 175)
        if not self.match("return_today", first_day):
            return None
        if not self.match("return_amount", first_day, 0.92):
            return None
        return self.match("return_claim", (344, title.y - 10, 465, title.y + 75))

    def returning_entry(self, title: Match) -> Match | None:
        return self.card_match("return_claim", (344, title.y - 10, 465, title.y + 75), 0.90)

    def returning_offer(self) -> tuple[int, Match] | None:
        title = self.card_match("returning", (18, 108, 290, self.height - 16), 0.93)
        if title and self.card_match(
            "return_day2_card_amount", (86, title.y + 65, 143, title.y + 112), 0.95
        ) and self.card_match(
            "return_day2_today", (86, title.y + 123, 143, title.y + 167), 0.95
        ):
            if button := self.returning_entry(title):
                return RETURN_DAY2_REWARD, button
        if button := self.returning_reward_button():
            return RETURN_REWARD, button
        return None

    def returning_dialog_button(self, amount: int = RETURN_REWARD) -> Match | None:
        if not self.match("return_dialog", (57, 220, 235, round(self.height * 0.43))):
            return None
        if amount == RETURN_DAY2_REWARD:
            if not self.match("return_day2_dialog_badge", (159, 389, 195, 423), 0.96) or not self.match(
                "return_day2_dialog_amount", (169, 460, 235, 493), 0.96
            ):
                return None
        elif amount != RETURN_REWARD or not self.match(
            "return_dialog_amount", (65, 397, 175, round(self.height * 0.54)), 0.92
        ):
            return None
        return self.match("return_dialog_claim", (176, 570, 328, round(self.height * 0.74)))

    def returning_claimed(self, amount: int = RETURN_REWARD) -> bool:
        title = self.match("returning", (18, 108, 290, self.height - 16))
        if title is None:
            return False
        region = (86, title.y + 123, 143, title.y + 167) if amount == RETURN_DAY2_REWARD else (
            20, title.y + 60, 96, title.y + 175
        )
        return bool(self.match("return_done", region))

    def daily_signin_card_offer(self) -> tuple[int, Match] | None:
        title = self.match("sign_in", (19, 111, 220, self.height - 40))
        if not title:
            return None
        amount_area = (135, title.y - 4, 215, title.y + 36)
        button = self.match("daily_signin_action", (345, title.y - 9, 468, title.y + 62), 0.90)
        if not button:
            return None
        if self.match("signin_7068_card_amount", amount_area, 0.94):
            return DAILY_SIGNIN_7068_REWARD, button
        if self.match("daily_signin_amount", amount_area, 0.90):
            return DAILY_SIGNIN_REWARD, button
        return None

    def daily_signin_entry(self) -> Match | None:
        if offer := self.daily_signin_card_offer():
            return offer[1]
        return self.activity_button("sign_in", "daily_signin_action")

    def signin_day2_dialog(self) -> Match | None:
        return self.match("signin_day2_heading", (56, 243, 284, 297), 0.94)

    def signin_day2_direct(self) -> Match | None:
        if self.signin_day2_dialog() and self.match("signin_day2_modal_amount", (184, 454, 310, 511), 0.96):
            return self.match("signin_day2_direct", (79, 655, 205, 708), 0.95)
        return None

    def signin_today_dialog(self) -> Match | None:
        area = (46, round(self.height * 0.21), 225, round(self.height * 0.31))
        return self.match("signin_today_heading", area, 0.93)

    def daily_signin_offer(self) -> tuple[int, Match | None] | None:
        if self.signin_day2_dialog():
            return DAILY_SIGNIN_DAY2_REWARD, self.signin_day2_direct()
        today = self.signin_today_dialog()
        if today and self.welfare_dimmed() and self.match(
            "signin_7068_amount", (165, 440, 315, 520), 0.96
        ):
            return DAILY_SIGNIN_7068_REWARD, self.match("signin_7068_direct", (70, 640, 217, 724), 0.95)
        if button := self.daily_signin_dialog_button():
            return DAILY_SIGNIN_REWARD, button
        return (0, None) if today else None

    def daily_signin_dialog_button(self) -> Match | None:
        title = self.match("daily_signin_dialog", (45, 200, 295, 415), 0.90)
        if title is None:
            return None
        return self.match("daily_signin_direct", (55, title.y + 310, 217, title.y + 465), 0.90)

    def daily_signin_close(self) -> Match | None:
        if not self.match("daily_signin_done", (54, 298, 202, 446), 0.89):
            return None
        return self.match("daily_signin_close", (190, 735, 293, self.height - 45), 0.89)

    def receipt_positions(self, record: tuple[str, str]) -> list[int]:
        title, amount = record
        titles = self.matches(title, (15, 316, 205, self.height - 23))
        if amount.startswith("+") and amount[1:].isdecimal():
            return [
                hit.y for hit in titles
                if ledger_amounts().read(self.pixels[hit.y - 6:hit.y + 45, 395:WIDTH - 10]) == amount
            ]
        return [
            hit.y for hit in titles
            if self.match(amount, (395, hit.y - 6, WIDTH - 10, hit.y + 45), 0.90)
        ]

    def receipt_count(self, record: tuple[str, str]) -> int:
        return len(self.receipt_positions(record))

    def coins_selected(self, tabs: tuple[int, int, int, int]) -> bool:
        hit = self.match("ledger_coin_selected", tabs, 0.92)
        if hit is None:
            return False
        label = self.pixels[hit.y:hit.y + hit.height, hit.x:hit.x + hit.width]
        return float(np.percentile(label, 4)) < 100


@dataclass(frozen=True)
class Receipt:
    balance: int
    matching_visible_rows: int
    latest_matches: bool = False

    def confirms(self, before: Receipt, amount: int) -> bool:
        has_new_entry = self.matching_visible_rows == before.matching_visible_rows + 1 or (
            self.latest_matches and not before.latest_matches
        )
        return self.balance == before.balance + amount and has_new_entry


class PendingReceipts:
    def __init__(self, path: Path):
        self.path = path
        self.step_owner: tuple[str, int] | None = None
        self.entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(self.entries, dict):
            raise ClaimError("待核账文件格式无法读取。")

    def _commit(self, entries: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)
        self.entries = entries

    @staticmethod
    def key(record: tuple[str, str]) -> str:
        return record[0]

    def begin(
        self, record: tuple[str, str], name: str, amount: int, before: Receipt, *, alternatives: tuple[dict, ...] = (),
    ) -> None:
        key = self.key(record)
        if key in self.entries:
            raise ClaimError(f"{name}有一笔待核账，暂缓再次执行。")
        entry = {"record": list(record), "task": name, "amount": amount, "before": asdict(before)}
        if alternatives:
            entry["alternatives"] = [{**item, "record": list(item["record"])} for item in alternatives]
        if self.step_owner is not None:
            entry.update(owner=list(self.step_owner), dispatched=False)
        self._commit({**self.entries, key: entry})

    def mark_dispatched(self) -> None:
        if self.step_owner is None:
            return
        owner = list(self.step_owner)
        for key, entry in self.entries.items():
            if entry.get("owner") == owner and entry.get("dispatched") is False:
                self._commit({**self.entries, key: {**entry, "dispatched": True}})
                return

    def confirm(self, record: tuple[str, str], before: Receipt, after: Receipt) -> None:
        key = self.key(record)
        entry = self.entries.get(key)
        if entry is None or "owner" not in entry:
            self.clear(record)
            return
        outcome = {"status": "verified", "before": asdict(before), "after": asdict(after)}
        self._commit({**self.entries, key: {**entry, "verified": outcome}})

    def clear(self, record: tuple[str, str]) -> None:
        key = self.key(record)
        if key in self.entries:
            entries = self.entries.copy()
            del entries[key]
            self._commit(entries)


def pending_path(serial: str) -> Path:
    base = Path(os.getenv("LOCALAPPDATA") or (Path.home() / ".local" / "state"))
    return base / "AndroidCoinClaim" / "fanqie" / (sha256(serial.encode()).hexdigest()[:24] + ".json")


@contextmanager
def fanqie_session(device: Device, state_dir: Path | None = None):
    identity = claim_identity(device)
    with exclusive_claim(identity):
        path = pending_path(identity)
        if state_dir:
            path = state_dir / path.name
        journal = PendingReceipts(path)
        legacy_path = path.with_name(pending_path(device.serial).name)
        if legacy_path != path and legacy_path.exists():
            legacy = PendingReceipts(legacy_path)
            if legacy.entries:
                if journal.entries:
                    raise ClaimError("发现两份待核账记录。请先核对设备的历史记录。")
                legacy_path.replace(path)
                journal = PendingReceipts(path)
        yield Fanqie(device, journal, identity=identity)


def earning_tab(screen, frame: Frame, *, allow_legacy: bool = True) -> tuple[int, int, int, int] | None:
    candidates = set()
    peers = set()
    legacy = set()
    height = frame.height * frame.width / WIDTH
    for node in screen.root.iter("node"):
        if node.get("package") != PACKAGE or node.get("enabled") == "false" or node.get("visible-to-user") == "false":
            continue
        region = bounds(node)
        if region is None:
            continue
        left, top, right, bottom = region
        x, y = (left + right) / 2, (top + bottom) / 2
        if (not 0 <= left < right <= frame.width or bottom > height + 2 or y < height * 0.84
                or right - left > frame.width * 0.32 or bottom - top > height * 0.12):
            continue
        names = set()
        for text in map(compact, labels(node)):
            name, *qualifiers = text.split(",")
            if all(value in {"已选中", "未选中", "标签页", "选项卡", "按钮"} for value in qualifiers):
                names.add(name)
        if names & HOME_TABS:
            peers.update((name, x, y) for name in names & HOME_TABS)
        if names & REWARD_TABS:
            candidates.add((region, x, y))
        if allow_legacy and "赚钱" in names and frame.width * 0.38 < x < frame.width * 0.62 and y > height * 0.92:
            legacy.add(region)

    matched = {
        region for region, x, y in candidates
        if len({name for name, px, py in peers
                if abs(y - py) <= height * 0.035 and abs(x - px) >= frame.width * 0.075}) >= 2
    }
    options = matched or legacy
    if not options:
        return None
    region = min(options, key=lambda box: (box[2] - box[0]) * (box[3] - box[1]))
    x, y = (region[0] + region[2]) / 2, (region[1] + region[3]) / 2
    return region if all(left <= x < right and top <= y < bottom for left, top, right, bottom in options) else None


INVENTORY = {
    "returning": ("老用户7天回归礼", "回归签到"),
    "reading_video": ("阅读看剧奖励", "进度或待领"),
    "reading_challenge": ("读书挑战赛", "支持已达标的1分钟98金币档"),
    "read_published": ("读出版物赚金币", "阅读进度"),
    "listening_reading": ("边听边读赚金币", "有效听读时长"),
    "daily": ("日常福利", "分组"),
    "video": ("看视频赚金币", "视频任务"),
    "sign_in": ("签到领金币", "签到任务"),
    "meal": ("吃饭补贴升级", "补贴任务"),
    "meal_daily": ("吃饭补贴", "补贴任务"),
    "red_packet": (RAIN_TASK, "支持实测结果的红包雨直领"),
    "flip_card_title": ("翻卡赢金币", "翻卡活动"),
    "sleep_reward": ("睡觉赚金币", "按页面开放时间"),
    "book_reward": ("预约领金币", "预约后次日领取"),
    "daily_coins": ("每日领金币", "跳过，真机确认进入放心借活动"),
    "daily_extra_title": ("天天领金币", "跳过，真机确认进入抖音支付钱包"),
    "red_ten_title": ("红包10连开", "连续开红包活动"),
    "lucky_draw_title": ("抽奖必中金币", "连续抽奖金币可直领"),
    "water_reward_title": ("喝水赚金币", "补领条件待核对"),
    "continuous_video_title": ("连续刷视频领金币", "视频任务，待核对领取条件"),
    "browse_task": ("浏览商品赚钱", "自动发放"),
    "street_shop_title": ("逛街赚金币", "浏览条件已见，到账未验证"),
    "jump_game_title": ("跳一跳赢金币", "小游戏规则及到账待核对"),
    "home_shortcut_title": ("添加赚钱助手到桌面", "涉及修改桌面，待处理"),
    "timed_reward_title": ("每天定时领奖", "设定时间后按时领取"),
    "audiobook_title": ("听书赚金币", "有效听书时长待核对"),
    "car_daily_title": ("车主每日领金币", "限车主服务页15秒浏览金币档"),
    "short_stories_title": ("读短篇赚金币", "阅读时长"),
    "live_coin_title": ("看直播赚超大额金币", "直播，待核对内容"),
    "game_coin_title": ("玩游戏赚大额金币", "游戏时长及到账待核对"),
    "quiz_coin_title": ("5道题，轻松赚金币", "跳过，真机确认进入理财及家庭情况问卷"),
    "pop_bubbles_title": ("戳泡泡领金币", "小游戏规则及到账待核对"),
    "write_novel_title": ("写小说赚金币", "发布章节才有奖励，待处理"),
    "newbie_reward_title": ("领奖励就趁现在", "跳过，真机确认要求放心借查额度和征信授权"),
    "sign_in_tomorrow": ("明日签到", "今日已完成"),
    "skip_cash": ("提现0.5元到微信", "现金，跳过"),
    "skip_cash_03": ("微信提现0.3元", "现金，跳过"),
    "skip_cash_sign_in": ("连续签到领现金", "现金，跳过"),
    "skip_credit_limit": ("一键查额得奖励", "信用额度相关，跳过"),
    "skip_return_cash": ("老用户0.64元回归礼", "现金，跳过"),
    "skip_electric_bill": ("缴电费赚金币", "缴费，跳过"),
    "skip_group_cash": ("组队开红包", "现金及邀请，跳过"),
    "skip_card_repay": ("信用卡还款赚金币", "信用卡，跳过"),
    "skip_invite_friends": ("邀请好友", "现金及邀请，跳过"),
    "skip_add_vehicle": ("添加我的爱车", "绑定车主信息，跳过"),
    "skip_invite_new": ("邀新领金币", "需要邀请好友，跳过"),
    "skip_invite_vip": ("免费领VIP", "需要邀请好友，跳过"),
    "skip_invite_read": ("读爆款书赚金币", "需要邀请好友读书，跳过"),
    "skip_share_book": ("分享《太白金星有点烦》", "需要外部分享，跳过"),
    "skip_music_install": ("去畅听音乐版听歌赚金币", "需要下载安装另一个应用，跳过"),
    "skip_donation_coins": ("金币献爱心", "公益活动区，跳过"),
}

COVERAGE_NOTES = {
    PIGGY_TASK: "支持88金币直领。显示296或655时只领弹窗左侧88金币，右侧视频档跳过。",
    FLOAT_TASK: "冷却结束后会开放新档。当前只领取已适配的金币金额，视频加奖跳过。",
    "老用户7天回归礼": "适配首日23400金币和第2天46800金币。须同时确认当天档和领取按钮。",
    "签到领金币": "确认2828、10528或7068金币档后只选金币直领。视频加奖跳过。",
    "预约领金币": "按活动开放时间领取，预约成功后等次日。已核对1197金币直领档，较高的视频档跳过。",
    "吃饭补贴": "按饭点开放。已核对午饭160、晚饭79、连续首日35和第2天154，其他金额待确认。",
    "吃饭补贴升级": "与吃饭补贴共用活动。按饭点开放，过期补领可能需要视频。",
    "喝水赚金币": "当前时段曾核对94金币直领。过期补领需要视频，其他金额待确认。",
    "红包10连开": "活动按轮解锁。已核对直领轮次，遇到视频门槛时暂停该活动，后续轮次等待解锁。",
    "抽奖必中金币": "连续抽奖首格38金币已核账，后续档位待核对。含现金的随机奖池跳过。",
    "每天定时领奖": "按活动设定的时段开放。19:00的189金币档已核账，连续奖励和其他金额待确认。",
    "睡觉赚金币": "睡眠计时结束后由用户确认醒来。页面开放132金币档时可自动领取。",
    "浏览商品赚钱": "需在官方商城浏览约60秒，已核对100和360金币。后续档位按本轮进度及冷却判断。",
    "阅读看剧奖励": "需累计有效阅读或看剧进度。已核对772金币基础档，其他进度档待确认。",
    "读书挑战赛": "一分钟首档已核对98和105金币。后续需完成页面显示的章节数，领取和到账条件待确认。",
    "读出版物赚金币": "需完成有效阅读。首笔收益对应的进度和领取方式待确认。",
    "读短篇赚金币": "需累计有效阅读。页面展示3、6、18、36、72分钟等档位，首档结算待确认。",
    "听书赚金币": "需累计有效播放。计时规则、档位解锁和到账待确认。",
    "边听边读赚金币": "需累计有效听读。首档计时与发放方式待确认。",
    RAIN_TASK: "需完成红包雨互动。已核对一种直领结果，其他结果或入口待确认。",
    "跳一跳赢金币": "需完成游戏互动。得分条件与金币结算待确认。",
    "翻卡赢金币": "实测入口自动翻开个位数，显示6但官方金币未变化。翻十位明确需要观看视频。",
    "戳泡泡领金币": "需完成游戏互动，关卡条件和金币结算待确认。",
    "玩游戏赚大额金币": "需完成游戏互动。是否要另装应用以及实际结算规则待确认。",
    "看视频赚金币": "需观看视频。曾自动进入投资直播，播放内容在进入前无法确认，留待人工判断。",
    "连续刷视频领金币": "需多次观看。每次的发放条件和播放内容待确认，留待人工判断。",
    "看直播赚超大额金币": "需观看直播。频道内容待人工确认，金融直播跳过。",
    "添加赚钱助手到桌面": "需要修改手机桌面，由用户决定。",
    "写小说赚金币": "需要发布章节，由用户操作。",
    "逛街赚金币": "页面写明浏览60秒奖励152金币。真机浏览69秒并返回后无新增金币明细，实际发放条件待核对。",
    "车主每日领金币": "实测在车主服务页完成15秒浏览，金币明细新增「车主天天领金币 +388」。只确认浏览完成及退出，不操作车牌、保险、额度、现金抽奖或签到领省钱豆。",
}

# A card can first appear clipped. Keep looking for its controls until we have a state.
STATEFUL_CARDS = frozenset({
    "red_ten_title", "water_reward_title", "returning", "reading_video", "reading_challenge",
    "sign_in", "browse_task", "book_reward", "sleep_reward", "lucky_draw_title",
    "timed_reward_title", "meal", "meal_daily", "red_packet", "car_daily_title",
})


class Fanqie:
    def __init__(self, device: Device, journal: PendingReceipts | None = None, *, identity: str | None = None):
        self.device = device
        self.journal = journal
        self.identity = identity if identity is not None else device.serial

    def frame(self) -> Frame:
        self.require_app()
        return Frame(self.device.call("exec-out", "screencap", "-p"))

    def focus(self) -> str:
        output = self.device.call("shell", "dumpsys", "window").decode(errors="replace")
        display = None
        unscoped = ""
        for line in output.splitlines():
            line = line.strip()
            if match := re.match(r"Display:\s+mDisplayId=(\d+)\b", line):
                display = int(match[1])
            elif line.startswith("mCurrentFocus="):
                if display == 0:
                    return line
                if display is None and not unscoped:
                    unscoped = line
        return unscoped

    @staticmethod
    def check_screen_access(focus: str) -> None:
        if any(name in focus.lower() for name in ("notificationshade", "keyguard", "scrim")):
            raise ClaimError("手机锁屏或通知栏挡住页面，请先解锁手机并收起通知栏。")

    def wait_for_focus(self) -> str:
        focus = self.focus()
        for _ in range(3):
            if focus and "mCurrentFocus=null" not in focus:
                return focus
            time.sleep(0.2)
            focus = self.focus()
        if not focus or "mCurrentFocus=null" in focus:
            raise ClaimError("暂时未读取到手机主屏，请解锁手机并打开番茄小说后重试。")
        return focus

    def require_app(self, activity: str | None = None) -> None:
        focus = self.wait_for_focus()
        self.check_screen_access(focus)
        embedded_welfare = activity == WELFARE_ACTIVITY and HOME_ACTIVITY in focus
        if f" {PACKAGE}/" not in focus or (activity and activity not in focus and not embedded_welfare):
            raise ClaimError("番茄页面已切换，停止操作。")

    def tap(self, frame: Frame, hit: Match, activity: str | None = None) -> None:
        self.require_app(activity)
        point = frame.device_point(*hit.center)
        if self.journal:
            self.journal.mark_dispatched()
        self.device.tap((*point, *point))

    def swipe(self, frame: Frame, downward: bool, activity: str, *, duration=535, distance=0.50, x=240) -> None:
        self.require_app(activity)
        top = 0.78 - distance
        start, end = (0.78, top) if downward else (top, 0.78)
        x1, y1 = frame.device_point(x, round(frame.height * start))
        x2, y2 = frame.device_point(x, round(frame.height * end))
        self.device.call("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(duration))
        time.sleep(0.55)

    def back(self) -> None:
        self.require_app()
        self.device.call("shell", "input", "keyevent", "KEYCODE_BACK")
        time.sleep(0.45)

    def wait_for(self, predicate, message: str, timeout=12) -> Frame:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            frame = self.frame()
            if predicate(frame):
                return frame
            time.sleep(0.35)
        raise ClaimError(message)

    def open_welfare(self) -> None:
        focus = self.wait_for_focus()
        self.check_screen_access(focus)
        if ".voip." in focus.lower() or ".incall" in focus.lower():
            raise ClaimError("手机正在通话，暂缓启动番茄小说。")
        if f" {PACKAGE}/" not in focus:
            intent = ("-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER")
            resolved = self.device.call(
                "shell", "cmd", "package", "resolve-activity", "--brief", *intent, PACKAGE,
            ).decode(errors="replace")
            components = [
                line.strip() for line in resolved.splitlines()
                if re.fullmatch(re.escape(PACKAGE) + r"/[A-Za-z0-9_.$]+", line.strip())
            ]
            if len(components) != 1:
                raise ClaimError("手机上未找到番茄小说的启动入口。")
            self.device.call(
                "shell", "am", "start", *intent, "-n", components[0],
            )
            time.sleep(1)
        last_read_error = None
        for _ in range(8):
            focus = self.focus()
            self.check_screen_access(focus)
            if f" {PACKAGE}/" not in focus:
                time.sleep(0.55)
                continue
            frame = self.frame()
            if frame.welfare() or frame.welfare_promo():
                self.welfare_frame()
                return
            if frame.header("ledger_title"):
                self.leave_ledger()
                return
            known_home = HOME_ACTIVITY in focus
            if not known_home and frame.booking_open():
                self.leave_booking_page()
                continue
            if not known_home and (
                frame.header("wallet_records") or frame.meal_open()
                or frame.red_ten_open() or frame.water_open() or frame.draw_open() or frame.sleep_open()
                or frame.match("skip_daily_loan_brand", (172, 33, 316, 111), 0.92)
            ):
                self.back()
                continue
            try:
                screen = self.device.screen("fanqie")
            except ClaimError as error:
                last_read_error = error
            else:
                tab = earning_tab(screen, frame, allow_legacy=known_home)
                if tab and self.focus() == focus:
                    self.device.tap(tab)
                    self.wait_for(
                        lambda view: view.welfare() or view.welfare_promo(),
                        f"已点击番茄导航栏的福利入口，尚未确认进入福利页。{WELFARE_ENTRY_HELP}", timeout=18,
                    )
                    self.welfare_frame()
                    return
            time.sleep(0.55)
        raise ClaimError(f"未确认当前手机上的番茄福利入口。{WELFARE_ENTRY_HELP}") from last_read_error

    def welfare_frame(self) -> Frame:
        frame = self.wait_for(
            lambda view: view.welfare() or view.welfare_promo(),
            "请先在番茄小说内打开福利中心。", timeout=4,
        )
        for _ in range(3):
            promo = frame.welfare_promo()
            if promo is None:
                break
            close = frame.match(*promo, 0.9)
            if close is None:
                raise ClaimError("活动弹窗遮住了福利入口，未确认关闭按钮。")
            self.tap(frame, close, WELFARE_ACTIVITY)
            frame = self.wait_for(
                lambda view: view.welfare_promo() != promo and (
                    (view.welfare() and not view.welfare_dimmed()) or view.welfare_promo()
                ),
                "退出活动弹窗后未回到福利中心。",
            )
        if frame.welfare_dimmed():
            raise ClaimError("已进入福利页，当前有弹窗遮挡。请在手机上关闭弹窗后重新扫描。")
        if not frame.welfare() or frame.welfare_promo():
            raise ClaimError("请先在番茄小说内打开福利中心。")
        return frame

    def top(self) -> tuple[Frame, Match]:
        frame = self.welfare_frame()
        for _ in range(30):
            if frame.balance_link():
                time.sleep(0.8)
                frame = self.welfare_frame()
                if expand := frame.returning_expand_button():
                    self.tap(frame, expand, WELFARE_ACTIVITY)
                    time.sleep(0.55)
                    frame = self.welfare_frame()
                if hit := frame.balance_link():
                    return frame, hit
            self.swipe(frame, False, WELFARE_ACTIVITY, duration=480, distance=0.58, x=50)
            frame = self.welfare_frame()
        raise ClaimError("未找到金币收益入口。")

    def inventory(self) -> dict:
        frame, _ = self.top()
        seen = {}
        expanded_daily = False
        for _ in range(36):
            for task in (PIGGY_TASK, FLOAT_TASK):
                if task in seen:
                    continue
                state = frame.chest_waiting(task)
                if offer := frame.chest_offer(task):
                    state = f"识别到可领{offer[1]}金币"
                    if task == PIGGY_TASK and frame.piggy_choice_entry():
                        advertised = 655 if frame.piggy_655_entry() else 296
                        state = f"入口显示{advertised}金币，右侧需视频，只领取确认的左侧88金币"
                if task == PIGGY_TASK and not state and frame.balance_link():
                    if frame.match("piggy_ready_pill", (356, 178, 476, 244), 0.88) or frame.match(
                        "piggy_icon", (356, 126, 476, 231), 0.87
                    ):
                        state = "金额待识别"
                if task == FLOAT_TASK and not state and frame.floating_label():
                    state = "金额待识别"
                if state:
                    row = {"task": task, "type": "直接金币奖励", "observed_state": state}
                    if offer:
                        row.update(evidence=Evidence.DIRECT, direct_ready=True, expected_coins=offer[1])
                    elif state in {"cooldown", "accumulating"}:
                        row["evidence"] = Evidence.WAITING
                    seen[task] = row
            for name, (title, kind) in INVENTORY.items():
                previous = seen.get(name)
                if previous and (name not in STATEFUL_CARDS or previous.get("evidence")):
                    continue
                if (name == "meal" and "meal_daily" in seen) or (name == "meal_daily" and "meal" in seen):
                    continue
                threshold = 0.92 if name in {"skip_return_cash", "audiobook_title"} else 0.81
                right_edge = 151 if name == "daily_coins" else 290
                hit = (frame.red_ten_card_title() if name == "red_ten_title" else
                       frame.task_card_title(name, (18, 108, right_edge, frame.height - 16), threshold))
                if not hit:
                    continue
                row = {"task": title, "type": kind}
                if name == "daily_extra_title":
                    row["observed_state"] = "该入口实测进入抖音支付「我的钱包」"
                    if frame.daily_extra_button():
                        row["entry_visible"] = True
                if name == "red_ten_title":
                    completed = frame.red_ten_card_progress(hit)
                    row["entry_visible"] = bool(
                        frame.red_ten_card_action() or (previous and previous["entry_visible"])
                    )
                    if completed is None:
                        row["observed_state"] = "已识别活动，当前进度待查详情"
                    else:
                        row.update(
                            completed_rounds=completed, remaining_rounds=10 - completed,
                            observed_state=f"已开{completed}/10，剩余{10 - completed}个",
                        )
                        if completed < 4 and row["entry_visible"]:
                            row.update(
                                evidence=Evidence.DIRECT, expected_coins=400,
                                observed_state=f"已开 {completed}/10，逐笔复查当前轮次和400金币直领",
                            )
                        elif completed == 10:
                            row["evidence"] = Evidence.DONE
                    row["remaining_execution"] = "本次第1至5轮已核账，第6轮需要看视频"
                if name == "water_reward_title":
                    if frame.water_entry():
                        row["observed_state"] = "当前时段标示可领94金币"
                        row.update(evidence=Evidence.DIRECT, direct_ready=True, expected_coins=94)
                    elif frame.water_entry(supplement=True) or frame.card_match(
                        "current_water_makeup", (355, hit.y, 465, hit.y + 66), 0.94
                    ):
                        row.update(evidence=Evidence.VIDEO, observed_state="已过时段的补领需看视频")
                if name == "returning":
                    if offer := frame.returning_offer():
                        amount, _ = offer
                        day = 2 if amount == RETURN_DAY2_REWARD else 1
                        row["observed_state"] = f"第{day}天可领{amount}金币"
                        row.update(evidence=Evidence.DIRECT, direct_ready=True, expected_coins=amount)
                    elif frame.returning_entry(hit):
                        row["observed_state"] = "已识别回归礼领取入口，当前金币档待适配"
                    elif frame.returning_claimed(RETURN_DAY2_REWARD):
                        row["observed_state"] = "第2天已领取，其他日期领取状态待确认"
                    elif frame.returning_claimed():
                        row["observed_state"] = "首日已领取，其他日期领取状态待确认"
                if name == "reading_video":
                    if frame.reading_reward_772():
                        row.update(evidence=Evidence.DIRECT, expected_coins=772, observed_state="首档772金币已开放，可领取基础奖励")
                    elif amounts := frame.reading_card_rewards(hit):
                        row["candidate_reward_amounts"] = amounts
                        row["observed_state"] = "卡片标示可领取，尚未核对到账"
                    elif frame.match("reading_accumulating", (18, hit.y + 68, 455, hit.y + 155)):
                        row.update(evidence=Evidence.WAITING, observed_state="阅读奖励仍在累计，未确认已适配的772金币档可以领取")
                    else:
                        row["remaining_execution"] = "未确认772金币基础档已开放，其他档位待核对"
                if name == "flip_card_title" and (
                    frame.activity_button(name, "flip_card_open")
                    or frame.card_match("flip_units_done", (23, hit.y + 21, 298, hit.y + 64), 0.90)
                ):
                    row.update(evidence=Evidence.VIDEO, observed_state="个位翻出后未入账，继续翻十位需要看视频")
                if name == "video":
                    row["execution"] = "视频内容在播放前无法核对，待处理"
                    if frame.match("daily_video_condition", (24, hit.y, 166, hit.y + 68)):
                        row["observed_state"] = "看视频后发放"
                    if frame.activity_button("video", "video_action"):
                        row["entry_visible"] = True
                if name == "browse_task" and frame.browse_button():
                    row.update(
                        evidence=Evidence.ENTRY, entry_visible=True,
                        observed_state="去浏览 · 商城内约60秒，金额以本次金币明细为准",
                    )
                if name == "book_reward" and frame.booking_due():
                    row.update(
                        evidence=Evidence.DIRECT, expected_coins=BOOK_DUE_REWARD,
                        observed_state="预约已到领取时间，确认下方1197金币直领；1764为视频档",
                    )
                elif name == "book_reward" and frame.booking_pending():
                    row.update(evidence=Evidence.WAITING, observed_state="已预约，明日可领")
                elif name == "book_reward" and frame.activity_button(name, "book_action"):
                    row.update(evidence=Evidence.ENTRY, observed_state="可预约次日金币，预约后检查页面状态")
                if name == "reading_challenge":
                    if frame.reading_challenge_ready(105):
                        row.update(observed_state="一分钟105金币档已开放，可直接领取",
                                   evidence=Evidence.DIRECT, direct_ready=True, expected_coins=105)
                    elif frame.reading_challenge_ready():
                        row["observed_state"] = "98金币档可直接领取"
                        row.update(evidence=Evidence.DIRECT, direct_ready=True, expected_coins=98)
                    elif frame.reading_challenge_start():
                        row.update(evidence=Evidence.ENTRY,
                                   observed_state="进入番茄正文阅读约1分钟，再复查105金币首档")
                    elif frame.card_match(
                        "reading_challenge_button", (360, hit.y - 2, 467, hit.y + 56), 0.89
                    ):
                        row["observed_state"] = "可进入阅读，领取状态待核对"
                if name == "sign_in":
                    if offer := frame.daily_signin_card_offer():
                        row.update(
                            observed_state=f"已识别{offer[0]}金币签到档",
                            evidence=Evidence.DIRECT, direct_ready=True, expected_coins=offer[0],
                        )
                    elif frame.daily_signin_entry():
                        row.update(evidence=Evidence.ENTRY, observed_state="进详情确认签到金额和金币直领按钮")
                if name == "lucky_draw_title":
                    row["remaining_execution"] = "连续抽奖仅适配首格38金币，含现金的随机抽奖跳过"
                    if frame.activity_button(name, "lucky_draw_open"):
                        row.update(evidence=Evidence.ENTRY, observed_state="进详情只复查连续奖励的首格38金币")
                if name == "sleep_reward":
                    if frame.sleep_card_active(hit):
                        row.update(evidence=Evidence.WAITING, observed_state="卡片显示醒来后领取，计时已开启")
                    elif frame.sleep_claim_entry():
                        row.update(evidence=Evidence.ENTRY, observed_state="进详情复查已开放的132金币档")
                if name == "timed_reward_title":
                    row["remaining_execution"] = "已适配19:00时段189金币直领，连续7天加奖待验证"
                    if frame.timed_card_wait():
                        row.update(evidence=Evidence.WAITING, observed_state="卡片显示明日再来")
                    elif frame.activity_button(name, "timed_reward_open"):
                        row.update(evidence=Evidence.ENTRY, observed_state="进详情复查当前是否开放19:00的189金币档")
                if name == "red_packet":
                    if frame.rain_entry():
                        row.update(evidence=Evidence.ENTRY, observed_state="可开启红包雨，只领已验证的金币档")
                if name == "daily_coins":
                    row["observed_state"] = "该入口实测进入放心借「每日攒金币」"
                    if frame.daily_coins_entry():
                        row["entry_visible"] = True
                if name == "car_daily_title" and frame.car_daily_entry():
                    row.update(
                        evidence=Evidence.ENTRY, observed_state="仅浏览已验证的金币任务页面15秒",
                        expected_coins=388,
                    )
                if name in {"meal", "meal_daily"} and frame.activity_button(name, "meal_action"):
                    row.update(evidence=Evidence.ENTRY, observed_state="进详情分别复查晚饭79金币和连续首日35金币")
                    if frame.card_match("meal_lunch_card", (28, hit.y + 20, 280, hit.y + 66), 0.90):
                        row.update(expected_coins=LUNCH_REWARD, observed_state="进详情复查午饭160金币和连续第2天154金币")
                    elif frame.card_match("meal_streak_card_154", (35, hit.y + 19, 285, hit.y + 66), 0.93):
                        row.update(expected_coins=MEAL_STREAK_DAY2_REWARD, observed_state="进详情复查连续第2天154金币")
                seen[name] = row
            if not expanded_daily and (expand := frame.daily_expand_button()):
                self.tap(frame, expand, WELFARE_ACTIVITY)
                expanded_daily = True
                frame = self.wait_for(
                    lambda view: view.welfare() and not view.daily_expand_button(), "未确认日常福利已展开。"
                )
                continue
            if frame.footer():
                red = seen.get("red_ten_title")
                if red and not red.get("evidence"):
                    self.probe_red_inventory(red)
                status = "scanned_to_footer" if seen else "unrecognized_layout"
                return self.inventory_result(seen, status, True)
            self.swipe(frame, True, WELFARE_ACTIVITY, distance=0.38)
            frame = self.welfare_frame()
        return self.inventory_result(seen, "partial", False)

    def probe_red_inventory(self, row: dict) -> None:
        detail = self.enter_red_activity()
        if detail is None:
            return
        completed = detail.red_ten_progress()
        video_required = detail.red_ten_video_round()
        self.leave_red_activity()
        if completed is None:
            return
        row.update(completed_rounds=completed, remaining_rounds=10 - completed, entry_visible=True)
        if video_required:
            row.update(evidence=Evidence.VIDEO, observed_state=f"详情确认已开 {completed}/10，下一轮需要视频")
        elif completed < RED_DIRECT_LIMIT:
            row.update(evidence=Evidence.DIRECT, expected_coins=400,
                       observed_state=f"详情确认已开 {completed}/10，逐轮核对400金币直领")

    def inventory_result(self, seen: dict, status: str, reached_footer: bool) -> dict:
        actions = self.task_actions()
        counts = dict.fromkeys(("mapped", "unmapped", "excluded", "group", "observed_done"), 0)
        for row in seen.values():
            if row["type"] == "分组":
                coverage = "group"
            elif row["type"] == "今日已完成":
                coverage = "observed_done"
            elif "跳过" in row["type"]:
                coverage = "excluded"
            else:
                coverage = "mapped" if row["task"] in actions else "unmapped"
            row["coverage"] = coverage
            counts[coverage] += 1
        return {
            "status": status, "reached_footer": reached_footer, "coverage_counts": counts,
            "known_tasks": list(seen.values()),
        }

    def coverage_report(self) -> dict:
        inventory = self.inventory()
        catalog = dict(INVENTORY.values())
        catalog.update({PIGGY_TASK: "直接金币奖励", FLOAT_TASK: "直接金币奖励"})
        visible = {item["task"]: item for item in inventory["known_tasks"]}
        rows = {}
        for task, kind in catalog.items():
            row = {**visible.get(task, {"task": task, "type": kind}), "visible_now": task in visible}
            if task in COVERAGE_NOTES:
                row["execution_note"] = COVERAGE_NOTES[task]
            elif "remaining_execution" in row:
                row["execution_note"] = row["remaining_execution"]
            else:
                row["execution_note"] = kind
            rows[task] = row
        report = self.inventory_result(rows, inventory["status"], inventory["reached_footer"])
        report["visible_coverage_counts"] = inventory["coverage_counts"]
        return report

    def open_coin_ledger(self) -> Frame:
        frame, hit = self.top()
        self.tap(frame, hit, WELFARE_ACTIVITY)
        frame = self.wait_for(
            lambda view: view.header("wallet_records") or view.match(
                "wallet_offer", (90, 300, 400, view.height - 100)
            ),
            "打开金币收益后未找到「收益明细」。",
        )
        if frame.match("wallet_offer", (90, 300, 400, frame.height - 100)):
            close = frame.match("offer_close", (205, 640, 291, min(899, frame.height)), 0.9)
            if close is None:
                raise ClaimError("现金推广弹窗遮住了收益入口。")
            self.tap(frame, close)
            frame = self.wait_for(lambda view: view.header("wallet_records"), "关闭弹窗后找不到收益明细。")
        hit = frame.header("wallet_records")
        if hit is None:
            raise ClaimError("没有确认收益明细入口。")
        self.tap(frame, hit)
        frame = self.wait_for(lambda view: view.header("ledger_title"), "未打开官方收益记录。")
        tabs = (176, round(frame.height * 0.22), 315, round(frame.height * 0.35))
        if not frame.coins_selected(tabs):
            hit = frame.match("ledger_coin_tab", tabs)
            if hit is None:
                raise ClaimError("未找到金币收益明细标签。")
            self.tap(frame, hit)
            frame = self.wait_for(
                lambda view: view.header("ledger_title") and view.coins_selected(tabs),
                "未切换到金币收益明细。",
            )
        return frame

    def receipt(self, frame: Frame, record: tuple[str, str]) -> Receipt:
        label = frame.match("ledger_balance", (20, 100, 170, 166))
        if not label or not frame.header("ledger_title"):
            raise ClaimError("无法定位金币收益总额。")
        screen = self.device.screen("fanqie")
        totals = set()
        for node in screen.root.iter("node"):
            if not (box := bounds(node)):
                continue
            x = (box[0] + box[2]) * WIDTH / (2 * frame.width)
            y = (box[1] + box[3]) * WIDTH / (2 * frame.width)
            if 18 < x < 164 and label.y + label.height < y < label.y + 77:
                totals.update(
                    int(text.replace(",", "")) for text in labels(node)
                    if re.fullmatch(r"[0-9]+(?:,[0-9]{3})*", text)
                )
        if len(totals) != 1:
            raise ClaimError("控件树未给出唯一的金币收益总额。")
        return self.receipt_rows(frame, record, totals.pop())

    @staticmethod
    def receipt_rows(frame: Frame, record: tuple[str, str], balance: int) -> Receipt:
        rows = frame.receipt_positions(record)
        return Receipt(balance, len(rows), any(y < 398 for y in rows))

    def prepare_reward(
        self, record: tuple[str, str], task: str, amount: int, before: Receipt, *, alternatives: tuple[dict, ...] = (),
    ) -> None:
        if self.journal:
            self.journal.begin(record, task, amount, before, alternatives=alternatives)

    def reward_pending(self, record: tuple[str, str]) -> bool:
        return bool(self.journal and self.journal.key(record) in self.journal.entries)

    def reward_verified(self, record: tuple[str, str], before: Receipt, after: Receipt, amount: int) -> bool:
        if not after.confirms(before, amount):
            return False
        if self.journal:
            self.journal.confirm(record, before, after)
        return True

    def reconcile_pending(self) -> list[dict]:
        if not self.journal or not self.journal.entries:
            return []
        ledger = self.open_coin_ledger()
        results = []
        for entry in list(self.journal.entries.values()):
            result = {"task": entry["task"], **self.verify_recorded_reward(ledger, entry)}
            if "owner" in entry:
                result["owner"] = entry["owner"]
            results.append(result)
        self.leave_ledger()
        return results

    def verify_recorded_reward(self, ledger: Frame, entry: dict) -> dict:
        if "verified" in entry:
            return entry["verified"]
        record = tuple(entry["record"])
        before = Receipt(**entry["before"])
        after = self.receipt(ledger, record)
        if self.reward_verified(record, before, after, entry["amount"]):
            return {"status": "verified", "before": asdict(before), "after": asdict(after)}
        for choice in entry.get("alternatives", ()):
            alternate = tuple(choice["record"])
            alternate_before = Receipt(**choice["before"])
            amount = choice["amount"]
            if alternate[0] != record[0] or alternate_before.balance != before.balance:
                raise ClaimError("待核账的替代档位与原任务基线不一致。")
            if after.balance != before.balance + amount:
                continue
            alternate_after = self.receipt_rows(ledger, alternate, after.balance)
            if self.reward_verified(alternate, alternate_before, alternate_after, amount):
                return {"status": "verified", "before": asdict(alternate_before), "after": asdict(alternate_after)}
        return {
            "status": "unverified", "before": asdict(before), "after": asdict(after),
            "detail": f"官方金币收益 {before.balance} → {after.balance}，尚未核对到新增的同任务同金额明细",
        }

    def leave_ledger(self) -> None:
        for _ in range(3):
            if self.frame().welfare():
                return
            self.back()
        self.welfare_frame()

    def prepare_task_step(self) -> None:
        if self.frame().header("ledger_title"):
            self.leave_ledger()
        self.welfare_frame()

    def prepare_recovery(self) -> None:
        focus = self.focus()
        self.check_screen_access(focus)
        if f" {PACKAGE}/" in focus:
            if MALL_ACTIVITY in focus:
                self.leave_browse(check_resume=True)
            elif CAR_ACTIVITY in focus:
                self.leave_car_service()
            elif READER_ACTIVITY in focus:
                self.back()
        self.open_welfare()

    def execute_task_step(self, step: TaskStep, actions: dict) -> dict:
        if step.round_completed is not None:
            return self.claim_red_round(last_round=RED_DIRECT_LIMIT, expected_completed=step.round_completed)
        if step.meal_reward is not None:
            outcome = self.claim_meal(only=step.meal_reward)
            rewards = outcome["rewards"]
            return rewards[0] if rewards else outcome
        if step.task_id in {PIGGY_TASK, FLOAT_TASK}:
            return self.claim_chest(step.task_id, expected_amount=step.expected_coins)
        if step.task_id == "老用户7天回归礼":
            return self.claim_returning(expected_amount=step.expected_coins)
        if step.task_id == "签到领金币":
            return self.claim_daily_signin(expected_amount=step.expected_coins)
        if step.task_id == "预约领金币" and step.expected_coins == BOOK_DUE_REWARD:
            return self.claim_booking_due()
        if step.task_id == "读书挑战赛":
            if step.expected_coins is None:
                return self.run_reading_challenge()
            return self.claim_reading_challenge(amount=step.expected_coins)
        return actions[step.task_id]()

    def find_welfare_action(self, locate, *, distance=0.50) -> tuple[Frame, Match] | None:
        frame, _ = self.top()
        for _ in range(36):
            if locate(frame):
                time.sleep(0.8)
                frame = self.welfare_frame()
                if hit := locate(frame):
                    return frame, hit
            if frame.footer():
                return None
            self.swipe(frame, True, WELFARE_ACTIVITY, distance=distance)
            frame = self.welfare_frame()
        return None

    def browse(self) -> dict:
        task = "浏览商品赚钱"
        if self.reward_pending(SHOP_RECORD):
            return {"task": task, "status": "pending_receipt"}
        ledger = self.open_coin_ledger()
        before = self.receipt(ledger, SHOP_RECORD)
        alternatives = ({
            "record": SHOP_ALTERNATE_RECORD, "amount": BROWSE_ALTERNATE_REWARD,
            "before": asdict(self.receipt_rows(ledger, SHOP_ALTERNATE_RECORD, before.balance)),
        },)
        print(f"已读取领取前金币收益 {before.balance}，开始查找商品浏览任务。", file=sys.stderr, flush=True)
        self.leave_ledger()
        entry = self.find_welfare_action(Frame.browse_button)
        if entry is None:
            raise ClaimError("未找到能与商品浏览任务配对的「去浏览」。")
        self.prepare_reward(SHOP_RECORD, task, BROWSE_REWARD, before, alternatives=alternatives)
        self.tap(*entry, WELFARE_ACTIVITY)

        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if MALL_ACTIVITY in self.focus():
                break
            time.sleep(0.4)
        else:
            raise ClaimError("商品任务没有进入番茄商城。")

        frame = self.wait_for(
            lambda view: view.shop_wallet("mall_progress", 0.86) or view.shop_wallet("mall_reward", 0.84),
            "商品任务未显示进度入口。",
        )
        progress = frame.shop_wallet("mall_progress", 0.86)
        already_rewarded = progress is None
        if not already_rewarded:
            self.tap(frame, progress, MALL_ACTIVITY)
            frame = self.wait_for(
                Frame.browse_sheet_action,
                "商城中没有同时确认商品任务详情和「去浏览」按钮。",
            )
            self.tap(frame, frame.browse_sheet_action(), MALL_ACTIVITY)
            self.wait_shop_reward()
        return self.finish_browse(before, already_rewarded, alternatives)

    def resume_browse(self) -> dict:
        entry = self.journal.entries.get(SHOP_RECORD[0]) if self.journal else None
        if not entry or entry["amount"] != BROWSE_REWARD or tuple(entry["record"]) != SHOP_RECORD:
            raise ClaimError("没有可继续的商品浏览待核账记录。")
        self.require_app(MALL_ACTIVITY)
        frame = self.frame()
        button = frame.browse_resume_action()
        if button is None:
            raise ClaimError("未确认在原商品任务的「继续浏览」窗口，已保留待核账记录。")
        self.tap(frame, button, MALL_ACTIVITY)
        self.wait_shop_reward()
        return self.finish_browse(Receipt(**entry["before"]), False, tuple(entry.get("alternatives", ())))

    def wait_shop_reward(self) -> None:
        print("正在浏览商城，等待官方任务进度达到发放条件。", file=sys.stderr, flush=True)
        deadline = time.monotonic() + 85
        next_swipe = time.monotonic() + 9
        while time.monotonic() < deadline:
            self.require_app(MALL_ACTIVITY)
            frame = self.frame()
            progress = frame.shop_wallet("mall_progress", 0.86)
            if frame.shop_wallet("mall_reward", 0.84) and not progress:
                return
            if time.monotonic() >= next_swipe and progress:
                self.swipe(frame, True, MALL_ACTIVITY, duration=650)
                next_swipe = time.monotonic() + 11
            time.sleep(1.1)

    def leave_browse(self, *, check_resume: bool = False) -> None:
        if not check_resume or not self.frame().browse_resume_action():
            self.back()
        if MALL_ACTIVITY in self.focus():
            view = self.frame()
            if view.browse_resume_action():
                leave = view.match("browse_resume_exit", (180, 649, 313, 719), 0.92)
                if leave is None:
                    raise ClaimError("未确认商城退出按钮，已保留待核账记录。")
                self.tap(view, leave, MALL_ACTIVITY)

    def finish_browse(self, before: Receipt, already_rewarded: bool, alternatives: tuple[dict, ...] = ()) -> dict:
        task = "浏览商品赚钱"
        self.leave_browse()
        self.welfare_frame()
        result = self.verify_recorded_reward(self.open_coin_ledger(), {
            "record": SHOP_RECORD, "amount": BROWSE_REWARD, "before": asdict(before), "alternatives": alternatives,
        })
        if result["status"] == "unverified" and already_rewarded and result["before"] == result["after"]:
            result["status"] = "cooldown"
            result["detail"] = "商城显示冷却，本次金币收益未变化"
            if self.journal:
                self.journal.clear(SHOP_RECORD)
        return {"task": task, **result}

    def claim_returning(self, *, expected_amount: int | None = None) -> dict:
        task = "老用户7天回归礼"
        if self.reward_pending(RETURN_RECORD):
            return {"task": task, "status": "pending_receipt"}
        frame, _ = self.top()
        offer = frame.returning_offer()
        if offer is None:
            claimed = frame.returning_claimed(expected_amount or RETURN_REWARD)
            return {"task": task, "status": "already_claimed" if claimed else "condition_unconfirmed"}
        amount, _ = offer
        if expected_amount is not None and expected_amount != amount:
            return {"task": task, "status": "condition_changed", "detail": "回归礼当前档位已变化"}
        record = RETURN_RECORDS[amount]
        before = self.receipt(self.open_coin_ledger(), record)
        self.leave_ledger()
        frame, _ = self.top()
        offer = frame.returning_offer()
        if offer is None or offer[0] != amount:
            return {"task": task, "status": "condition_changed"}
        self.tap(frame, offer[1], WELFARE_ACTIVITY)
        dialog = self.wait_for(lambda view: view.returning_dialog_button(amount), "未确认回归礼当天的金币领取窗口。")
        self.prepare_reward(record, task, amount, before)
        self.tap(dialog, dialog.returning_dialog_button(amount), WELFARE_ACTIVITY)

        def result_visible(view: Frame) -> bool:
            # Day 2 can collapse its card after the popup closes. The coin ledger remains authoritative.
            if not view.welfare() or view.welfare_dimmed():
                return False
            return view.returning_claimed(amount) or (
                amount == RETURN_DAY2_REWARD and bool(view.balance_link())
            )

        def dismissed_or_can_close(view: Frame) -> bool:
            if result_visible(view):
                return True
            promo = view.welfare_promo()
            return bool(promo and promo[0] == "return_close" and not view.returning_dialog_button(amount))

        result = self.wait_for(
            dismissed_or_can_close,
            "已点击回归礼，结果待核对，请勿重复点击。",
        )
        if not result_visible(result):
            close = result.match(*result.welfare_promo(), 0.90)
            self.tap(result, close, WELFARE_ACTIVITY)
            self.wait_for(result_visible, "领取后未确认回归礼状态，请核对收益明细。")
        after = self.receipt(self.open_coin_ledger(), record)
        return {
            "task": task,
            "status": "verified" if self.reward_verified(record, before, after, amount) else "unverified",
            "before": asdict(before),
            "after": asdict(after),
        }

    def claim_daily_signin(self, *, expected_amount: int | None = None) -> dict:
        task = "签到领金币"
        if self.reward_pending(DAILY_SIGNIN_RECORD):
            return {"task": task, "status": "pending_receipt"}
        ledger = self.open_coin_ledger()
        primary = self.receipt(ledger, DAILY_SIGNIN_RECORD)
        baselines = {
            amount: primary if record == DAILY_SIGNIN_RECORD else self.receipt_rows(ledger, record, primary.balance)
            for amount, record in DAILY_SIGNIN_RECORDS.items()
        }
        self.leave_ledger()
        entry = self.find_welfare_action(Frame.daily_signin_entry)
        if entry is None:
            return {"task": task, "status": "condition_unconfirmed"}
        self.tap(*entry, WELFARE_ACTIVITY)
        dialog = self.wait_for(
            Frame.daily_signin_offer,
            "未确认日常签到详情或金币直领选项。",
        )
        amount, button = dialog.daily_signin_offer()
        if button is None or (expected_amount is not None and expected_amount != amount):
            self.welfare_frame()
            return {"task": task, "status": "condition_changed", "detail": "签到档位或直领按钮未能确认"}
        record = DAILY_SIGNIN_RECORDS[amount]
        before = baselines[amount]
        self.prepare_reward(record, task, amount, before)
        self.tap(dialog, button, WELFARE_ACTIVITY)
        result = self.wait_for(
            lambda view: view.daily_signin_close() or (
                amount in {DAILY_SIGNIN_DAY2_REWARD, DAILY_SIGNIN_7068_REWARD}
                and view.welfare() and not view.welfare_dimmed()
            ),
            "已点击金币签到，结果待核对，请勿重复点击。",
        )
        if close := result.daily_signin_close():
            self.tap(result, close, WELFARE_ACTIVITY)
        after = self.receipt(self.open_coin_ledger(), record)
        return {
            "task": task,
            "status": "verified" if self.reward_verified(record, before, after, amount) else "unverified",
            "before": asdict(before),
            "after": asdict(after),
        }

    def claim_chest(self, task: str, *, expected_amount: int | None = None) -> dict:
        if task == PIGGY_TASK:
            records = {88: PIGGY_RECORD}
            notice = ("piggy_result", (133, 405, 370, 554))
            coin_area = (160, 490, 333, 610)
            coin_template = "piggy_result_88"
        else:
            records = FLOAT_RECORDS
            notice = ("float_result", (118, 270, 383, 407))
            coin_area = (162, 337, 325, 436)
        if any(self.reward_pending(record) for record in records.values()):
            return {"task": task, "status": "pending_receipt"}
        frame, _ = self.top()
        offer = frame.chest_offer(task)
        if offer is None:
            return {"task": task, "status": frame.chest_waiting(task) or "condition_unconfirmed"}
        _, amount = offer
        if expected_amount is not None and amount != expected_amount:
            return {"task": task, "status": "condition_changed", "detail": f"金币档位由 {expected_amount} 变为 {amount}"}
        record = records[amount]
        if task == FLOAT_TASK:
            coin_template = f"float_result_{amount}"
        before = self.receipt(self.open_coin_ledger(), record)
        self.leave_ledger()
        frame, _ = self.top()
        offer = frame.chest_offer(task)
        if offer is None or offer[1] != amount:
            return {"task": task, "status": frame.chest_waiting(task) or "condition_changed"}

        hit = offer[0]
        if task == PIGGY_TASK and frame.piggy_choice_entry():
            locate = Frame.piggy_655_direct_choice if frame.piggy_655_entry() else Frame.piggy_direct_choice
            self.tap(frame, hit, WELFARE_ACTIVITY)
            frame = self.wait_for(locate, "未确认左侧存钱罐88金币直领选项。")
            hit = locate(frame)
            notice = ("piggy_choice_result", (133, 405, 370, 554))
        self.prepare_reward(record, task, amount, before)
        self.tap(frame, hit, WELFARE_ACTIVITY)
        # These tiers are rechecked by their source badge and exact official ledger amount.
        amount_in_ledger = task == FLOAT_TASK and record[1].startswith("+")
        self.wait_for(
            lambda view: view.match(*notice, 0.92) and (amount_in_ledger or view.match(coin_template, coin_area, 0.92)),
            f"{task}缺少与领取金额一致的回执，待核账。",
        )
        self.welfare_frame()
        after = self.receipt(self.open_coin_ledger(), record)
        return {
            "task": task, "status": "verified" if self.reward_verified(record, before, after, amount) else "unverified",
            "amount": amount, "before": asdict(before), "after": asdict(after),
        }

    def claim_water(self) -> dict:
        task = "喝水赚金币"
        if self.reward_pending(WATER_RECORD):
            return {"task": task, "status": "pending_receipt"}

        def locate(view: Frame):
            return view.water_entry() or view.water_entry(supplement=True)

        found = self.find_welfare_action(locate)
        if found is None:
            return {"task": task, "status": "condition_unconfirmed"}
        if found[0].water_entry(supplement=True):
            return {"task": task, "status": "video_required", "detail": "已过时段的补领需看视频"}

        before = self.receipt(self.open_coin_ledger(), WATER_RECORD)
        self.leave_ledger()
        found = self.find_welfare_action(Frame.water_entry)
        if found is None:
            return {"task": task, "status": "condition_changed"}
        self.tap(*found, WELFARE_ACTIVITY)
        detail = self.wait_for(
            lambda view: view.water_detail_direct() or view.water_uses_video(), "未确认喝水详情奖励选项。"
        )
        if detail.water_uses_video():
            self.back()
            return {"task": task, "status": "video_required"}
        self.tap(detail, detail.water_detail_direct(), "BulletContainerActivity")
        choice = self.wait_for(Frame.water_direct_choice, "未确认左侧喝水奖励94金币。")
        self.prepare_reward(WATER_RECORD, task, 94, before)
        self.tap(choice, choice.water_direct_choice(), "BulletContainerActivity")
        result = self.wait_for(
            lambda view: view.match("water_received", (113, 447, 380, 534), 0.94)
            and view.match("water_received_94", (163, 508, 328, 620), 0.95),
            "未确认喝水奖励94金币的回执，已保留待核账记录。",
        )
        close = result.match("water_received_close", (197, 746, 294, 850), 0.93)
        if close is None:
            raise ClaimError("未确认喝水结果关闭按钮。")
        self.tap(result, close, "BulletContainerActivity")
        self.wait_for(Frame.water_open, "未回到喝水详情。")
        self.back()
        self.wait_for(lambda view: view.welfare() or view.welfare_promo(), "未回到福利页。")
        after = self.receipt(self.open_coin_ledger(), WATER_RECORD)
        return {
            "task": task, "status": "verified" if self.reward_verified(WATER_RECORD, before, after, 94) else "unverified",
            "amount": 94, "before": asdict(before), "after": asdict(after),
        }

    def claim_draw_streak(self) -> dict:
        task = "抽奖必中金币"
        if self.reward_pending(DRAW_STREAK_RECORD):
            return {"task": task, "status": "pending_receipt"}
        before = self.receipt(self.open_coin_ledger(), DRAW_STREAK_RECORD)
        self.leave_ledger()
        found = self.find_welfare_action(lambda view: view.activity_button("lucky_draw_title", "lucky_draw_open"))
        if found is None:
            return {"task": task, "status": "condition_unconfirmed"}
        self.tap(*found, WELFARE_ACTIVITY)
        detail = self.wait_for(
            lambda view: view.draw_streak_ready() or view.draw_streak_done(),
            "未确认连续抽奖的首个38金币格或已领状态。",
        )
        hit = detail.draw_streak_ready()
        if hit is None:
            self.back()
            return {"task": task, "status": "already_claimed", "amount": 38}
        self.prepare_reward(DRAW_STREAK_RECORD, task, 38, before)
        self.tap(detail, hit, DRAW_ACTIVITY)
        self.wait_for(Frame.draw_streak_done, "未确认连续抽奖首格已领，已保留待核账记录。")
        self.back()
        self.wait_for(lambda view: view.welfare() or view.welfare_promo(), "未回到福利中心。")
        after = self.receipt(self.open_coin_ledger(), DRAW_STREAK_RECORD)
        return {
            "task": task, "amount": 38,
            "status": "verified" if self.reward_verified(DRAW_STREAK_RECORD, before, after, 38) else "unverified",
            "before": asdict(before), "after": asdict(after),
        }

    def run_sleep(self, *, start: bool = False) -> dict:
        task = "睡觉赚金币"

        def locate(view: Frame):
            return view.match("sleep_reward", (19, 110, 168, view.height - 50), 0.88)

        found = self.find_welfare_action(locate)
        if found is None:
            return {"task": task, "status": "condition_unconfirmed"}
        detail, title = found
        if detail.sleep_card_active(title):
            return {"task": task, "status": "in_progress"}
        if title.y > detail.height * 0.73:
            self.swipe(detail, True, WELFARE_ACTIVITY, distance=0.28, duration=470)
            detail = self.welfare_frame()
            title = locate(detail)
        if title is None:
            return {"task": task, "status": "condition_changed"}
        if detail.sleep_card_active(title):
            return {"task": task, "status": "in_progress"}
        hit = detail.match("sleep_start_entry", (348, title.y - 7, 467, title.y + 57), 0.91)
        if hit is None:
            return {"task": task, "status": "condition_unconfirmed"}
        self.tap(detail, hit, WELFARE_ACTIVITY)
        detail = self.wait_for(Frame.sleep_open, "未确认睡觉赚金币详情。", timeout=18)
        hit = detail.sleep_ready_button()
        if detail.sleep_is_active():
            status = "in_progress"
        elif hit and start:
            self.tap(detail, hit, SLEEP_ACTIVITY)
            self.wait_for(Frame.sleep_is_active, "未确认睡觉计时已经开启。")
            status = "started"
        else:
            status = "ready_to_start" if hit else "condition_unconfirmed"
        self.back()
        self.wait_for(lambda view: view.welfare() or view.welfare_promo(), "未回到福利中心。")
        return {"task": task, "status": status}

    def claim_sleep_reward(self) -> dict:
        task = "睡觉赚金币"
        if self.reward_pending(SLEEP_CLAIM_RECORD):
            return {"task": task, "status": "pending_receipt"}
        before = self.receipt(self.open_coin_ledger(), SLEEP_CLAIM_RECORD)
        self.leave_ledger()
        entry = self.find_welfare_action(Frame.sleep_claim_entry)
        if entry is None:
            return {"task": task, "status": "condition_changed", "detail": "睡觉奖励入口已变化"}
        self.tap(*entry, WELFARE_ACTIVITY)
        detail = self.wait_for(Frame.sleep_open, "未确认睡觉金币详情页。")
        button = detail.sleep_direct_132()
        if button is None:
            is_active = detail.sleep_is_active()
            self.back()
            self.open_welfare()
            reason = "还在睡觉计时，需先确认醒来" if is_active else "未确认已开放的132金币档"
            return {"task": task, "status": "condition_unconfirmed", "detail": reason}
        self.prepare_reward(SLEEP_CLAIM_RECORD, task, SLEEP_CLAIM_REWARD, before)
        self.tap(detail, button, SLEEP_ACTIVITY)
        result = self.wait_for(Frame.sleep_132_result, "睡觉金币回执待核对，请勿重复点击。")
        self.tap(result, result.sleep_132_result(), SLEEP_ACTIVITY)
        self.back()
        self.open_welfare()
        after = self.receipt(self.open_coin_ledger(), SLEEP_CLAIM_RECORD)
        return {
            "task": task, "status": "verified" if self.reward_verified(SLEEP_CLAIM_RECORD, before, after, SLEEP_CLAIM_REWARD) else "unverified",
            "before": asdict(before), "after": asdict(after),
        }

    def claim_timed(self) -> dict:
        task = "每天定时领奖"
        if self.reward_pending(TIMED_RECORD):
            return {"task": task, "status": "pending_receipt"}
        before = self.receipt(self.open_coin_ledger(), TIMED_RECORD)
        self.leave_ledger()
        found = self.find_welfare_action(
            lambda view: view.timed_card_wait() or view.activity_button("timed_reward_title", "timed_reward_open")
        )
        if found is None:
            return {"task": task, "status": "condition_unconfirmed"}
        if found[0].timed_card_wait():
            return {"task": task, "status": "next_window", "detail": "卡片显示明日再来"}
        self.tap(*found, WELFARE_ACTIVITY)
        sheet = self.wait_for(Frame.timed_open, "未确认每天定时领奖弹层。")
        hit = sheet.timed_ready()
        if hit is None:
            status = "already_claimed" if sheet.timed_done() else "condition_unconfirmed"
            self.welfare_frame()
            return {"task": task, "status": status}
        self.prepare_reward(TIMED_RECORD, task, 189, before)
        self.tap(sheet, hit, WELFARE_ACTIVITY)
        self.wait_for(Frame.timed_received, "未确认定时奖励189金币回执，已保留待核账记录。")
        self.welfare_frame()
        after = self.receipt(self.open_coin_ledger(), TIMED_RECORD)
        return {
            "task": task, "amount": 189,
            "status": "verified" if self.reward_verified(TIMED_RECORD, before, after, 189) else "unverified",
            "before": asdict(before), "after": asdict(after),
        }

    def leave_car_service(self) -> None:
        for _ in range(4):
            frame = self.frame()
            if frame.welfare() or frame.welfare_promo():
                return
            if frame.car_exit_wheel():
                close = frame.match("car_wheel_close", (438, 188, 490, 253), 0.94)
                if close is None:
                    raise ClaimError("未确认车主服务退出抽奖弹层的关闭按钮。")
                self.tap(frame, close, CAR_ACTIVITY)
            elif frame.car_service():
                self.require_app(CAR_ACTIVITY)
                self.back()
            else:
                raise ClaimError("未确认车主服务的退出路径。")
            time.sleep(0.65)
        self.wait_for(lambda view: view.welfare() or view.welfare_promo(), "未回到番茄福利中心。")

    def claim_car_daily(self) -> dict:
        task = "车主每日领金币"
        if self.reward_pending(CAR_DAILY_RECORD):
            return {"task": task, "status": "pending_receipt"}
        before = self.receipt(self.open_coin_ledger(), CAR_DAILY_RECORD)
        self.leave_ledger()
        found = self.find_welfare_action(Frame.car_daily_entry)
        if found is None:
            return {"task": task, "status": "condition_unconfirmed"}

        self.prepare_reward(CAR_DAILY_RECORD, task, 388, before)
        self.tap(*found, WELFARE_ACTIVITY)
        self.wait_for(Frame.car_service, "未确认车主服务浏览页，已保留待核账记录。", timeout=18)
        self.require_app(CAR_ACTIVITY)
        self.wait_for(Frame.car_browse_done, "未确认15秒浏览任务完成，已保留待核账记录。", timeout=40)
        self.leave_car_service()
        after = self.receipt(self.open_coin_ledger(), CAR_DAILY_RECORD)
        return {
            "task": task, "amount": 388,
            "status": "verified" if self.reward_verified(CAR_DAILY_RECORD, before, after, 388) else "unverified",
            "before": asdict(before), "after": asdict(after),
        }

    def run_reading_challenge(self) -> dict:
        task = "读书挑战赛"
        if self.reward_pending(READ_CHALLENGE_105_RECORD):
            return {"task": task, "status": "pending_receipt"}
        found = self.find_welfare_action(Frame.reading_challenge_start, distance=0.38)
        if found is None:
            return {"task": task, "status": "condition_changed", "detail": "一分钟阅读入口已变化"}
        self.tap(*found, WELFARE_ACTIVITY)
        deadline = time.monotonic() + 12
        while READER_ACTIVITY not in self.focus():
            self.require_app()
            if time.monotonic() >= deadline:
                self.open_welfare()
                return {"task": task, "status": "condition_unconfirmed", "detail": "未从任务入口进入番茄正文"}
            time.sleep(0.35)
        finish = time.monotonic() + READING_CHALLENGE_SECONDS
        while time.monotonic() < finish:
            frame = self.frame()
            self.require_app(READER_ACTIVITY)
            y = round(frame.height * 0.53)
            x1, y1 = frame.device_point(413, y)
            x2, y2 = frame.device_point(85, y)
            self.device.call("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), "525")
            time.sleep(min(11, max(0, finish - time.monotonic())))
        self.require_app(READER_ACTIVITY)
        self.back()
        self.open_welfare()
        return self.claim_reading_challenge(amount=105)

    def claim_reading_challenge(self, *, amount: int = 98) -> dict:
        task = "读书挑战赛"
        record = {98: READ_CHALLENGE_RECORD, 105: READ_CHALLENGE_105_RECORD}[amount]
        if self.reward_pending(record):
            return {"task": task, "status": "pending_receipt"}
        def locate(view: Frame):
            return view.reading_challenge_ready(amount)

        def direct(view: Frame):
            return view.reading_challenge_direct(amount)

        found = self.find_welfare_action(locate, distance=0.38)
        if found is None:
            return {"task": task, "status": "condition_unconfirmed", "detail": f"首档未显示{amount}金币可领取"}
        before = self.receipt(self.open_coin_ledger(), record)
        self.leave_ledger()
        found = self.find_welfare_action(locate, distance=0.38)
        if found is None:
            return {"task": task, "status": "condition_changed"}
        self.tap(*found, WELFARE_ACTIVITY)
        dialog = self.wait_for(direct, f"未确认读书挑战{amount}金币直领选项。")
        self.prepare_reward(record, task, amount, before)
        self.tap(dialog, direct(dialog), WELFARE_ACTIVITY)
        self.wait_for(
            lambda view: view.welfare() and not view.welfare_dimmed(), "未确认阅读奖励已关闭，等待核账。"
        )
        after = self.receipt(self.open_coin_ledger(), record)
        return {
            "task": task, "amount": amount,
            "status": "verified" if self.reward_verified(record, before, after, amount) else "unverified",
            "before": asdict(before), "after": asdict(after),
        }

    def claim_reading_reward(self) -> dict:
        task = "阅读看剧奖励"
        record = READING_772_RECORD
        if self.reward_pending(record):
            return {"task": task, "status": "pending_receipt"}
        if self.find_welfare_action(Frame.reading_reward_772) is None:
            return {"task": task, "status": "condition_unconfirmed", "detail": "未确认772金币档的领取入口"}
        before = self.receipt(self.open_coin_ledger(), record)
        self.leave_ledger()
        found = self.find_welfare_action(Frame.reading_reward_772)
        if found is None:
            return {"task": task, "status": "condition_changed", "detail": "772金币档在领取前已变化"}
        self.tap(*found, WELFARE_ACTIVITY)
        option = self.wait_for(Frame.reading_reward_modal, "未确认阅读看剧的奖励选项。")
        button = option.reading_772_direct()
        if not button:
            self.welfare_frame()
            return {"task": task, "status": "condition_changed", "detail": "未确认左侧772金币基础奖励"}
        self.prepare_reward(record, task, 772, before)
        self.tap(option, button, WELFARE_ACTIVITY)
        self.wait_for(
            lambda view: view.welfare() and not view.welfare_dimmed(), "阅读基础奖励已点击，等待官方明细核对。",
        )
        after = self.receipt(self.open_coin_ledger(), record)
        return {
            "task": task, "status": "verified" if self.reward_verified(record, before, after, 772) else "unverified",
            "before": asdict(before), "after": asdict(after),
        }

    def claim_rain(self) -> dict:
        task = RAIN_TASK
        if self.reward_pending(RAIN_RECORD):
            return {"task": task, "status": "pending_receipt"}
        before = self.receipt(self.open_coin_ledger(), RAIN_RECORD)
        self.leave_ledger()
        found = self.find_welfare_action(Frame.rain_entry)
        if found is None:
            return {"task": task, "status": "condition_unconfirmed"}
        self.tap(*found, WELFARE_ACTIVITY)
        deadline = time.monotonic() + 22
        result = None
        while time.monotonic() < deadline:
            frame = Frame(self.device.call("exec-out", "screencap", "-p"))
            if frame.rain_result_visible():
                result = frame
                break
            if target := frame.rain_packet():
                self.tap(frame, target, WELFARE_ACTIVITY)
            else:
                time.sleep(0.12)
        if result is None:
            raise ClaimError("未确认金币红包雨的结果页。")
        hit = result.rain_direct_reward()
        if hit is None:
            if result.match("coin_rain_zero", (178, 376, 310, 453), 0.97):
                self.welfare_frame()
                return {"task": task, "status": "zero_reward"}
            return {"task": task, "status": "condition_unconfirmed", "detail": "结果金额待适配，保留领取页面"}

        self.prepare_reward(RAIN_RECORD, task, 53, before)
        self.tap(result, hit, WELFARE_ACTIVITY)
        self.wait_for(
            lambda view: view.welfare() and not view.rain_result_visible() and not view.welfare_dimmed(),
            "未确认已从红包雨结果页返回，保留待核账记录。",
        )
        after = self.receipt(self.open_coin_ledger(), RAIN_RECORD)
        return {
            "task": task, "amount": 53, "displayed_amount": 10,
            "status": "verified" if self.reward_verified(RAIN_RECORD, before, after, 53) else "unverified",
            "before": asdict(before), "after": asdict(after),
        }

    def enter_red_activity(self) -> Frame | None:
        found = self.find_welfare_action(Frame.red_ten_card_action, distance=0.38)
        if found is None:
            return None
        self.tap(*found, WELFARE_ACTIVITY)
        return self.wait_for(Frame.red_ten_open, "未确认红包10连开详情。")

    def leave_red_activity(self) -> None:
        self.back()
        self.wait_for(lambda view: view.welfare() or view.welfare_promo(), "未确认从红包活动回到福利页。")

    def claim_red_round(self, last_round: int, *, expected_completed: int | None = None) -> dict:
        task = "红包10连开"
        if self.reward_pending(RED_TEN_RECORD):
            return {"task": task, "status": "pending_receipt"}
        before = self.receipt(self.open_coin_ledger(), RED_TEN_RECORD)
        self.leave_ledger()
        detail = self.enter_red_activity()
        if detail is None:
            return {"task": task, "status": "condition_unconfirmed", "detail": "福利卡未出现可确认的红包入口"}
        completed = detail.red_ten_progress()
        video_required = detail.red_ten_video_round()
        if completed is None or (completed >= last_round) or video_required or (
            expected_completed is not None and completed != expected_completed
        ):
            self.leave_red_activity()
        if video_required:
            return {"task": task, "status": "video_required", "round": (completed + 1) if completed is not None else None,
                    "completed": completed}
        if completed is None:
            return {"task": task, "status": "condition_unconfirmed", "detail": "详情未确认当前已开轮次"}
        if last_round == 1 and completed >= 1:
            return {"task": task, "status": "already_claimed", "round": 1, "completed": completed}
        if expected_completed is not None and completed != expected_completed:
            return {"task": task, "status": "condition_changed", "completed": completed, "detail": "红包进度已变化"}
        if completed >= last_round:
            return {"task": task, "status": "condition_unconfirmed", "completed": completed}

        detail = self.wait_for(
            lambda view: view.red_ten_open_button(completed), "未确认红包开钮、当前轮次及直领条件。"
        )
        self.tap(detail, detail.red_ten_open_button(completed), "BulletContainerActivity")
        dialog = self.wait_for(Frame.red_ten_direct_button, "未确认左侧可直接领取400金币。")
        round_number = completed + 1
        self.prepare_reward(RED_TEN_RECORD, f"{task}第{round_number}轮", 400, before)
        self.tap(dialog, dialog.red_ten_direct_button(), "BulletContainerActivity")
        result = self.wait_for(
            lambda view: view.match("red_ten_received", (137, 342, 365, 457), 0.92)
            and view.match("red_ten_received_400", (110, 405, 360, 549), 0.92),
            "未确认红包400金币回执，已保留待核账记录。",
        )
        close = result.match("red_ten_close", (185, 748, 309, 886), 0.9)
        if close is None:
            raise ClaimError("已看到首轮回执，未确认红包结果关闭按钮。")
        self.tap(result, close, "BulletContainerActivity")
        self.wait_for(
            lambda view: view.red_ten_open() and view.red_ten_progress() == round_number
            and not view.match("red_ten_received", (137, 342, 365, 457), 0.92),
            f"关闭红包结果后，未确认{round_number}/10进度。",
        )
        self.leave_red_activity()
        after = self.receipt(self.open_coin_ledger(), RED_TEN_RECORD)
        status = "verified" if self.reward_verified(RED_TEN_RECORD, before, after, 400) else "unverified"
        return {
            "task": task, "status": status, "round": round_number, "amount": 400,
            "before": asdict(before), "after": asdict(after),
        }

    def claim_red_first(self) -> dict:
        return self.claim_red_round(last_round=1)

    def claim_red_series(self) -> dict:
        claimed = []
        for _ in range(RED_DIRECT_LIMIT + 1):
            result = self.claim_red_round(last_round=RED_DIRECT_LIMIT)
            if result["status"] != "verified":
                return {**result, "claimed": claimed}
            claimed.append(result)
            self.leave_ledger()
        raise ClaimError("红包轮次未按预期停止。")

    def book_reward(self) -> dict:
        task = "预约领金币"

        def locate(view: Frame):
            return view.booking_pending() or view.activity_button("book_reward", "book_action")

        entry = self.find_welfare_action(locate)
        if entry is None:
            return {"task": task, "status": "condition_unconfirmed"}
        frame, hit = entry
        if frame.booking_pending():
            return {"task": task, "status": "already_booked", "reward_state": "明日可领"}
        self.tap(frame, hit, WELFARE_ACTIVITY)
        detail = self.wait_for(Frame.booking_open, "未确认金币预约活动页。")
        button = detail.booking_next_button()
        if button:
            self.tap(detail, button, "BulletContainerActivity")
        result = self.wait_for(
            lambda view: view.booking_open() and (
                view.booking_next_receipt() or view.match("book_success", (160, 400, 332, 550), 0.9)
                or (
                    view.match("book_wait", (135, 770, 239, 855), 0.88)
                    and view.match("book_tomorrow", (130, 715, 360, 810), 0.88)
                )
            ),
            "预约结果待核对，请勿重复预约。",
        )
        confirmed = result.booking_next_receipt()
        if close := confirmed or result.match("book_close", (195, 630, 296, 805), 0.9):
            self.tap(result, close, "BulletContainerActivity")
        self.leave_booking_page()
        if confirmed:
            return {"task": task, "status": "booked", "reward_state": "明日可领"}
        next_entry = self.find_welfare_action(Frame.booking_pending)
        if next_entry is None:
            return {"task": task, "status": "unverified"}
        return {"task": task, "status": "booked", "reward_state": "明日可领"}

    def leave_booking_page(self) -> None:
        view = self.frame()
        if not view.booking_open():
            raise ClaimError("未确认预约活动的退出页面。")
        if close := view.booking_due_result():
            self.tap(view, close, "BulletContainerActivity")
            view = self.wait_for(
                lambda frame: frame.booking_open() and not frame.booking_due_result(),
                "预约领取回执未关闭。",
            )
        if view.booking_shortcut_sheet():
            self.tap(view, Match(113, 80, 10, 12, 1.0), "BulletContainerActivity")
            view = self.wait_for(
                lambda frame: frame.booking_open() and not frame.booking_shortcut_sheet(),
                "添加桌面助手的推荐浮层未关闭。",
            )
        arrow = view.match("book_detail_back", (20, 55, 76, 112), 0.89)
        if not arrow:
            raise ClaimError("未确认预约详情左上角返回按钮。")
        self.tap(view, arrow, "BulletContainerActivity")

    def claim_booking_due(self) -> dict:
        task = "预约领金币"
        if self.reward_pending(BOOK_DUE_RECORD):
            return {"task": task, "status": "pending_receipt"}
        before = self.receipt(self.open_coin_ledger(), BOOK_DUE_RECORD)
        self.leave_ledger()
        entry = self.find_welfare_action(Frame.booking_due)
        if entry is None:
            return {"task": task, "status": "condition_changed", "detail": "预约可领卡片已变化"}
        self.tap(*entry, WELFARE_ACTIVITY)
        page = self.wait_for(Frame.booking_open, "未确认预约金币详情页。")
        direct = page.booking_due_direct()
        if direct is None:
            self.leave_booking_page()
            return {"task": task, "status": "condition_unconfirmed", "detail": "未确认1197金币直领按钮"}
        self.prepare_reward(BOOK_DUE_RECORD, task, BOOK_DUE_REWARD, before)
        self.tap(page, direct, "BulletContainerActivity")
        self.wait_for(Frame.booking_due_result, "预约金币回执待核对，请勿重复点击。")
        self.leave_booking_page()
        self.open_welfare()
        after = self.receipt(self.open_coin_ledger(), BOOK_DUE_RECORD)
        return {
            "task": task, "status": "verified" if self.reward_verified(BOOK_DUE_RECORD, before, after, BOOK_DUE_REWARD) else "unverified",
            "before": asdict(before), "after": asdict(after),
        }

    def open_meal_detail(self) -> Frame | None:
        entry = self.find_welfare_action(
            lambda view: view.activity_button("meal_daily", "meal_action")
            or view.activity_button("meal", "meal_action")
        )
        if entry is None:
            return None
        self.tap(*entry, WELFARE_ACTIVITY)
        detail = self.wait_for(Frame.meal_open, "未确认饭点金币补贴页。")
        deadline = time.monotonic() + 7
        while not (detail.meal_slots_ready() or detail.meal_lunch_button() or detail.meal_streak_day2_button()) and time.monotonic() < deadline:
            time.sleep(0.35)
            detail = self.frame()
            if not detail.meal_open():
                raise ClaimError("饭点补贴详情已切换。")
        return detail

    def claim_meal(self, *, only: str | None = None) -> dict:
        task = "吃饭补贴"
        slots = (
            ("午饭补贴", LUNCH_REWARD, LUNCH_RECORD, "meal_lunch_success", Frame.meal_lunch_button, None),
            ("晚饭补贴", 79, DINNER_RECORD, "meal_dinner_success", Frame.meal_dinner_button, Frame.meal_dinner_claimed),
            ("连续吃饭首日奖励", 35, MEAL_BONUS_RECORD, "meal_bonus_success", Frame.meal_bonus_button, Frame.meal_bonus_claimed),
            ("连续吃饭第2天奖励", MEAL_STREAK_DAY2_REWARD, MEAL_STREAK_DAY2_RECORD,
             "meal_streak_second_success", Frame.meal_streak_day2_button, None),
        )
        if only is not None:
            slots = tuple(slot for slot in slots if slot[0] == only)
            if not slots:
                raise ClaimError("未适配所选吃饭补贴档位。")
        results = []
        video_top_up = False
        detail = None
        for label, amount, record, success, locate, is_claimed in slots:
            if self.reward_pending(record):
                results.append({"reward": label, "status": "pending_receipt"})
                continue
            if detail is None:
                detail = self.open_meal_detail()
            if detail is None:
                return {"task": task, "status": "condition_unconfirmed", "rewards": results}
            video_top_up |= bool(detail.match("meal_video_gate", (130, 700, 360, 848), 0.9))
            if not locate(detail):
                if only is None and is_claimed is None:
                    continue
                claimed = is_claimed and is_claimed(detail)
                results.append({
                    "reward": label, "status": "already_claimed" if claimed else "condition_unconfirmed",
                    "detail": "详情显示本档已领取" if claimed else f"详情未出现已适配的{amount}金币直领按钮",
                })
                continue

            self.back()
            before = self.receipt(self.open_coin_ledger(), record)
            self.leave_ledger()
            detail = self.open_meal_detail()
            button = locate(detail) if detail else None
            if button is None:
                results.append({
                    "reward": label, "status": "condition_changed",
                    "detail": f"正式领取前复查时，{amount}金币按钮已变化",
                })
                continue
            self.prepare_reward(record, label, amount, before)
            self.tap(detail, button, "BulletContainerActivity")
            result = self.wait_for(
                lambda view: view.match(success, (170, 392, 358, 543), 0.9),
                "吃饭补贴领取结果待核对，请勿重复点击。",
            )
            close = result.match("meal_close", (196, 679, 295, 828), 0.88)
            if not close:
                raise ClaimError("已看到金币回执，未确认补贴弹窗退出按钮。")
            self.tap(result, close, "BulletContainerActivity")
            self.back()
            detail = None
            after = self.receipt(self.open_coin_ledger(), record)
            self.leave_ledger()
            status = "verified" if self.reward_verified(record, before, after, amount) else "unverified"
            results.append({"reward": label, "status": status, "before": asdict(before), "after": asdict(after)})
            if status == "unverified":
                break

        if detail:
            self.back()
        statuses = {item["status"] for item in results}
        if statuses == {"already_claimed"}:
            status = "already_claimed"
        elif statuses <= {"verified", "already_claimed"}:
            status = "verified"
        else:
            status = "partial"
        result = {"task": task, "status": status, "rewards": results}
        if video_top_up:
            result["video_top_up"] = "需看视频，待核对内容"
        return result

    def task_actions(self) -> dict:
        return {
            PIGGY_TASK: lambda: self.claim_chest(PIGGY_TASK),
            FLOAT_TASK: lambda: self.claim_chest(FLOAT_TASK),
            "红包10连开": self.claim_red_series,
            "喝水赚金币": self.claim_water,
            "抽奖必中金币": self.claim_draw_streak,
            "睡觉赚金币": self.claim_sleep_reward,
            "每天定时领奖": self.claim_timed,
            "车主每日领金币": self.claim_car_daily,
            "读书挑战赛": self.claim_reading_challenge,
            "阅读看剧奖励": self.claim_reading_reward,
            RAIN_TASK: self.claim_rain,
            "老用户7天回归礼": self.claim_returning,
            "浏览商品赚钱": self.browse,
            "签到领金币": self.claim_daily_signin,
            "预约领金币": self.book_reward,
            "吃饭补贴": self.claim_meal,
            "吃饭补贴升级": self.claim_meal,
        }

    def run_all(self) -> dict:
        inventory = self.inventory()
        if inventory["status"] != "scanned_to_footer":
            return inventory
        actions = self.task_actions()
        results = []
        stop_reason = None
        for item in inventory["known_tasks"]:
            if item["task"] not in actions:
                continue
            if item["task"] == RAIN_TASK:
                results.append({"task": RAIN_TASK, "status": "not_attempted", "reason": "使用 claim-rain 独立运行"})
                continue
            if self.journal and self.journal.entries:
                stop_reason = "有待核账金币，先保留余额基线"
            if stop_reason:
                results.append({"task": item["task"], "status": "not_attempted", "reason": stop_reason})
                continue
            if self.frame().header("ledger_title"):
                self.leave_ledger()
            try:
                results.append(actions[item["task"]]())
            except ClaimError as error:
                results.append({"task": item["task"], "status": "error", "message": str(error)})
                stop_reason = "上一任务异常，待确认当前页面"
        pending = [
            item for item in inventory["known_tasks"]
            if "remaining_execution" in item or item["coverage"] == "unmapped"
        ]
        finished = {
            "verified", "already_claimed", "cooldown", "accumulating", "booked", "already_booked",
            "in_progress", "next_window",
        }
        return {
            "status": "partial" if pending or any(item["status"] not in finished for item in results) else "complete",
            "reached_footer": True,
            "coverage_counts": inventory["coverage_counts"],
            "results": results,
            "pending_review": pending,
            "skipped": [item for item in inventory["known_tasks"] if item["coverage"] == "excluded"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="番茄小说真机福利识别和商品浏览核账")
    parser.add_argument("--adb")
    parser.add_argument("--serial")
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("action", choices=(
        "scan-all", "coverage-all", "browse", "resume-browse", "claim-returning", "claim-daily-signin", "book", "claim-meal",
        "claim-piggy", "claim-floating", "claim-red-first", "claim-red", "claim-water",
        "claim-draw-streak", "sleep-status", "start-sleep", "claim-timed", "claim-car-daily",
        "claim-reading-challenge", "claim-rain", "run-all", "reconcile",
    ))
    args = parser.parse_args()
    try:
        device = Device(find_adb(args.adb), args.serial)
        with fanqie_session(device, args.state_dir) as fanqie:
            journal = fanqie.journal
            if args.action != "resume-browse":
                fanqie.open_welfare()
            actions = {
                "scan-all": fanqie.inventory,
                "coverage-all": fanqie.coverage_report,
                "browse": fanqie.browse,
                "resume-browse": fanqie.resume_browse,
                "claim-returning": fanqie.claim_returning,
                "claim-daily-signin": fanqie.claim_daily_signin,
                "claim-piggy": lambda: fanqie.claim_chest(PIGGY_TASK),
                "claim-floating": lambda: fanqie.claim_chest(FLOAT_TASK),
                "claim-red-first": fanqie.claim_red_first,
                "claim-red": fanqie.claim_red_series,
                "claim-water": fanqie.claim_water,
                "claim-draw-streak": fanqie.claim_draw_streak,
                "sleep-status": fanqie.run_sleep,
                "start-sleep": lambda: fanqie.run_sleep(start=True),
                "claim-timed": fanqie.claim_timed,
                "claim-car-daily": fanqie.claim_car_daily,
                "claim-reading-challenge": fanqie.claim_reading_challenge,
                "claim-rain": fanqie.claim_rain,
                "book": fanqie.book_reward,
                "claim-meal": fanqie.claim_meal,
                "run-all": fanqie.run_all,
            }
            pending = fanqie.reconcile_pending() if args.action not in {"scan-all", "coverage-all", "resume-browse"} else []
            if args.action == "reconcile":
                result = {"status": "partial" if journal.entries else "complete", "reconciled": pending}
            else:
                result = actions[args.action]()
                if pending:
                    result["reconciled"] = pending
            if journal.entries:
                result["pending_receipts"] = list(journal.entries.values())
                result["state_file"] = str(journal.path)
                if result["status"] == "complete":
                    result["status"] = "partial"
    except (ClaimError, OSError, ValueError) as error:
        print(json.dumps({"status": "error", "message": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    finished = {
        "complete", "scanned_to_footer", "verified", "cooldown", "accumulating",
        "already_claimed", "booked", "already_booked", "in_progress", "started", "ready_to_start", "next_window",
        "zero_reward",
    }
    return 0 if result["status"] in finished else 2


if __name__ == "__main__":
    raise SystemExit(main())
