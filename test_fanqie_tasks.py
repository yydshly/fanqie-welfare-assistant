import unittest
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree.ElementTree import fromstring

import cv2
import numpy as np

from coin_claim import ClaimError
from fanqie_tasks import (
    CAR_DAILY_RECORD, DAILY_SIGNIN_RECORD, DINNER_RECORD, DRAW_STREAK_RECORD, FLOAT_RECORD, FLOAT_RECORD_88, FLOAT_TASK, Fanqie, Frame,
    MEAL_BONUS_RECORD, PIGGY_RECORD, PIGGY_TASK, RED_TEN_RECORD, Match, Receipt,
    PendingReceipts, RETURN_DAY2_RECORD, RETURN_DAY2_REWARD, RETURN_RECORD, SHOP_ALTERNATE_RECORD, SHOP_RECORD,
    TIMED_RECORD, WATER_RECORD, WIDTH, earning_tab, scaled_template,
)
from task_rules import Evidence


class MatchingTest(unittest.TestCase):
    def setUp(self):
        self.pixels = np.full((1095, WIDTH), 255, dtype=np.uint8)

    def paste(self, name, x, y, scale=1.0):
        image = scaled_template(name, scale)
        height, width = image.shape
        self.pixels[y:y + height, x:x + width] = image

    def frame(self):
        success, encoded = cv2.imencode(".png", self.pixels)
        self.assertTrue(success)
        return Frame(encoded.tobytes())

    def test_browse_action_must_be_on_its_own_row(self):
        self.paste("browse_task", 37, 300)
        self.paste("browse_button", 383, 380)
        self.assertIsNone(self.frame().browse_button())
        self.paste("browse_button", 383, 309)
        self.assertIsNotNone(self.frame().browse_button())

    def test_embedded_welfare_accepts_larger_task_card(self):
        for name, x, y in (("browse_task", 37, 300), ("browse_button", 383, 309)):
            asset = scaled_template(name, 1.04)
            height, width = asset.shape
            self.pixels[y:y + height, x:x + width] = asset
        self.assertIsNotNone(self.frame().browse_button())

    def test_welfare_header_recognizes_an_alternate_display_scale(self):
        self.paste("welfare", 33, 65, 0.88)
        self.assertTrue(self.frame().welfare())

    def test_close_glyph_requires_a_dimmed_welfare_header(self):
        self.paste("welfare", 33, 67)
        self.paste("dim_welfare_close", 233, 788)
        self.assertIsNone(self.frame().welfare_promo())
        self.pixels[57:101, 350:464] = 50
        self.assertEqual(self.frame().welfare_promo()[0], "dim_welfare_close")

    def test_returning_popup_close_requires_title_and_dimmed_welfare(self):
        self.paste("welfare", 33, 67)
        self.paste("return_dialog", 68, 303)
        self.paste("return_close", 224, 804)
        self.assertIsNone(self.frame().welfare_promo())
        self.pixels[57:101, 350:464] = 50
        self.assertEqual(self.frame().welfare_promo()[0], "return_close")

    def test_today_signin_popup_requires_the_title_and_the_separate_close_button(self):
        self.paste("welfare", 33, 67)
        self.pixels[57:101, 350:464] = 70
        self.paste("signin_today_heading", 63, 258)
        self.assertIsNone(self.frame().welfare_promo())
        self.paste("signin_today_close", 224, 820)
        self.assertEqual(self.frame().welfare_promo()[0], "signin_today_close")

    def test_7068_signin_requires_the_exact_amount_and_left_button(self):
        self.paste("welfare", 33, 67)
        self.pixels[57:101, 350:464] = 70
        self.paste("signin_today_heading", 63, 258)
        self.paste("signin_7068_amount", 195, 461)
        self.paste("signin_7068_direct", 260, 670)
        self.assertEqual(self.frame().daily_signin_offer(), (7068, None))
        self.paste("signin_7068_direct", 94, 670)
        amount, direct = self.frame().daily_signin_offer()
        self.assertEqual(7068, amount)
        self.assertLess(direct.center[0], 217)

    def test_returning_day2_requires_the_active_second_tile_and_the_claim_button(self):
        self.paste("returning", 37, 331)
        self.paste("return_claim", 381, 345)
        self.paste("return_day2_card_amount", 97, 411)
        self.assertIsNone(self.frame().returning_offer())
        self.paste("return_day2_today", 88, 469)
        self.assertEqual(RETURN_DAY2_REWARD, self.frame().returning_offer()[0])
        self.pixels[411:425, 97:130] = 255
        self.paste("return_day2_card_amount", 370, 411)
        self.assertIsNone(self.frame().returning_offer())

    def test_returning_day2_dialog_requires_day_number_and_exact_amount(self):
        self.paste("return_dialog", 68, 303)
        self.paste("return_dialog_claim", 205, 659)
        self.paste("return_day2_dialog_amount", 173, 469)
        self.assertIsNone(self.frame().returning_dialog_button(RETURN_DAY2_REWARD))
        self.paste("return_day2_dialog_badge", 167, 398)
        self.assertIsNotNone(self.frame().returning_dialog_button(RETURN_DAY2_REWARD))
        self.assertIsNone(self.frame().returning_dialog_button())

    def test_signin_10528_requires_exact_offer_and_left_button(self):
        self.paste("signin_day2_heading", 63, 258)
        self.paste("signin_day2_direct", 92, 671)
        self.assertIsNone(self.frame().signin_day2_direct())
        self.paste("signin_day2_modal_amount", 191, 463)
        self.assertIsNotNone(self.frame().signin_day2_direct())
        self.assertIsNone(self.frame().daily_signin_dialog_button())

    def test_ledger_digits_are_read_only_on_the_matching_activity_row(self):
        self.paste("return_record", 22, 333)
        self.paste("browse_ledger_360", 412, 343)
        self.paste("daily_signin_ledger_amount", 412, 427)
        self.assertEqual(1, self.frame().receipt_count(("return_record", "+360")))
        self.assertEqual(0, self.frame().receipt_count(("return_record", "+2828")))
        self.assertEqual(0, self.frame().receipt_count(("return_record", "+380")))

    def test_returning_day2_receipt_requires_own_amount_on_the_same_row(self):
        self.paste("return_record", 22, 333)
        self.paste("return_ledger_amount", 423, 343)
        self.paste("return_day2_ledger_amount", 402, 431)
        self.assertEqual(1, self.frame().receipt_count(RETURN_RECORD))
        self.assertEqual(0, self.frame().receipt_count(RETURN_DAY2_RECORD))
        self.paste("return_record", 22, 421)
        self.assertEqual(1, self.frame().receipt_count(RETURN_DAY2_RECORD))

    def test_piggy_result_recognizes_alternate_close_glyph(self):
        self.paste("welfare", 33, 67)
        self.pixels[57:101, 350:464] = 50
        self.paste("piggy_result", 172, 450)
        self.paste("piggy_choice_close", 232, 752)
        self.assertEqual(self.frame().welfare_promo()[0], "piggy_choice_close")

    def test_piggy_655_requires_own_88_and_explicit_video_option(self):
        self.paste("piggy_choice_title", 141, 329)
        self.paste("piggy_655_direct_amount", 133, 516)
        self.paste("piggy_655_own_label", 105, 560)
        self.paste("piggy_655_direct_button", 102, 621)
        self.paste("piggy_655_video_amount", 313, 516)
        self.assertIsNone(self.frame().piggy_655_direct_choice())
        self.paste("piggy_655_video_label", 298, 559)
        hit = self.frame().piggy_655_direct_choice()
        self.assertIsNotNone(hit)
        self.assertLess(hit.center[0], WIDTH // 2)
        self.pixels[516:547, 133:166] = 255
        self.assertIsNone(self.frame().piggy_655_direct_choice())

    def test_flip_video_modal_can_only_be_dismissed_after_its_heading_is_recognized(self):
        self.paste("welfare", 33, 67)
        self.pixels[57:101, 350:464] = 50
        self.paste("flip_video_gate", 155, 601)
        self.paste("flip_free_close", 229, 699)
        self.assertFalse(self.frame().flip_reward_modal())
        self.paste("flip_free_heading", 86, 354)
        self.assertEqual(self.frame().welfare_promo()[0], "flip_free_close")

    def test_reading_772_claim_requires_its_own_tile_button(self):
        self.paste("reading_video", 34, 483)
        self.paste("reading_tier_amount_772", 46, 550)
        self.paste("reading_tier_claim_772", 95, 594)
        self.assertIsNone(self.frame().reading_reward_772())
        self.paste("reading_tier_claim_772", 37, 594)
        self.assertIsNotNone(self.frame().reading_reward_772())

    def test_reading_772_requires_the_left_base_reward_labels(self):
        self.paste("welfare", 33, 67)
        self.pixels[57:101, 350:464] = 50
        self.paste("reading_offer_title", 65, 282)
        self.paste("reading_offer_772", 104, 460)
        self.paste("reading_offer_video", 292, 494)
        self.paste("reading_offer_take_772", 100, 558)
        self.assertIsNone(self.frame().reading_772_direct())
        self.paste("reading_offer_base", 104, 496)
        hit = self.frame().reading_772_direct()
        self.assertIsNotNone(hit)
        self.assertLess(hit.center[0], WIDTH // 2)

    def test_shop_sheet_is_ready_only_when_its_title_and_action_render(self):
        self.paste("browse_sheet", 177, 712)
        self.assertIsNone(self.frame().browse_sheet_action())
        self.paste("browse_sheet_button", 209, 988)
        self.assertIsNotNone(self.frame().browse_sheet_action())

    def test_resume_is_bound_to_the_100_coin_browse_dialog(self):
        self.paste("browse_resume_action", 196, 610)
        self.assertIsNone(self.frame().browse_resume_action())
        self.paste("browse_resume_100", 194, 487)
        self.assertIsNotNone(self.frame().browse_resume_action())

    def test_meal_slots_are_ready_only_after_both_status_fields_render(self):
        self.paste("meal_dinner_done", 273, 693)
        self.assertFalse(self.frame().meal_slots_ready())
        self.paste("meal_bonus_done", 56, 1039)
        self.assertTrue(self.frame().meal_slots_ready())

    def test_resume_uses_original_balance_and_does_not_start_new_task(self):
        view = Mock()
        action = object()
        view.browse_resume_action.return_value = action
        before = Receipt(28343, 3)
        journal = Mock(entries={SHOP_RECORD[0]: {
            "record": list(SHOP_RECORD), "amount": 100,
            "before": {"balance": 28343, "matching_visible_rows": 3},
        }})
        fanqie = Fanqie(Mock(), journal)
        fanqie.require_app = Mock()
        fanqie.frame = Mock(return_value=view)
        fanqie.tap = Mock()
        fanqie.wait_shop_reward = Mock()
        fanqie.finish_browse = Mock(return_value={"status": "verified"})

        self.assertEqual(fanqie.resume_browse()["status"], "verified")
        fanqie.finish_browse.assert_called_once_with(before, False, ())
        journal.begin.assert_not_called()

    def test_coin_tab_requires_selected_text(self):
        tabs = (176, 240, 315, 383)
        self.paste("ledger_coin_tab", 208, 287)
        self.assertFalse(self.frame().coins_selected(tabs))
        self.paste("ledger_coin_selected", 208, 287)
        self.assertTrue(self.frame().coins_selected(tabs))

    def test_only_counts_credit_rows_with_matching_amount(self):
        self.paste("browse_record", 24, 352)
        self.paste("browse_record", 24, 434)
        self.paste("browse_amount", 432, 366)
        self.paste("browse_amount", 432, 541)
        self.assertEqual(self.frame().receipt_count(SHOP_RECORD), 1)
        self.paste("browse_amount", 432, 444)
        self.assertEqual(self.frame().receipt_count(SHOP_RECORD), 2)

    def test_returning_requires_confirmed_coin_dialog_and_separate_receipt(self):
        self.paste("return_dialog_claim", 205, 659)
        self.assertIsNone(self.frame().returning_dialog_button())
        self.paste("return_dialog", 68, 303)
        self.paste("return_dialog_amount", 87, 464)
        self.assertIsNotNone(self.frame().returning_dialog_button())
        self.paste("return_record", 24, 350)
        self.paste("return_ledger_amount", 412, 362)
        self.assertEqual(self.frame().receipt_count(RETURN_RECORD), 1)
        self.assertEqual(self.frame().receipt_count(SHOP_RECORD), 0)

    def test_daily_signin_requires_direct_claim_and_its_own_receipt(self):
        self.paste("daily_signin_dialog", 62, 283)
        self.paste("daily_signin_direct", 276, 697)
        self.assertIsNone(self.frame().daily_signin_dialog_button())
        self.paste("daily_signin_direct", 91, 697)
        direct = self.frame().daily_signin_dialog_button()
        self.assertIsNotNone(direct)
        self.assertLess(direct.center[0], WIDTH // 2)
        self.paste("daily_signin_record", 23, 348)
        self.paste("daily_signin_ledger_amount", 419, 361)
        self.assertEqual(self.frame().receipt_count(DAILY_SIGNIN_RECORD), 1)
        self.assertEqual(self.frame().receipt_count(RETURN_RECORD), 0)

    def test_booking_status_is_tied_to_booking_task(self):
        self.paste("book_reward", 37, 450)
        self.paste("book_card_wait", 38, 540)
        self.assertIsNone(self.frame().booking_pending())
        self.paste("book_card_wait", 38, 479)
        self.assertIsNotNone(self.frame().booking_pending())

    def test_booking_action_can_confirm_an_already_booked_card(self):
        self.paste("book_pending_button", 377, 464)
        self.assertIsNone(self.frame().booking_pending())
        self.paste("book_reward", 37, 450)
        self.assertIsNotNone(self.frame().booking_pending())

    def test_booking_due_claim_never_selects_the_video_offer(self):
        self.paste("book_detail", 75, 102)
        self.paste("book_watch_1764", 171, 572)
        self.assertIsNone(self.frame().booking_due_direct())
        self.paste("book_direct_1197", 176, 743)
        self.assertGreater(self.frame().booking_due_direct().y, 727)

    def test_extra_daily_entry_requires_its_own_one_coin_signin_description(self):
        self.paste("daily_extra_title", 37, 666)
        self.paste("daily_extra_action", 378, 679)
        self.assertIsNone(self.frame().daily_extra_button())
        self.paste("daily_extra_hint", 37, 699)
        self.assertIsNotNone(self.frame().daily_extra_button())

    def test_standalone_welfare_reads_smaller_titles_and_red_packet_progress(self):
        self.paste("welfare", 57, 64)
        self.paste("daily_extra_title", 37, 326, 0.96)
        self.paste("red_ten_title", 35, 410, 0.96)
        self.paste("red_ten_entry", 380, 430, 0.96)
        self.paste("red_ten_card_four", 114, 444, 0.98)
        self.paste("daily_coins", 36, 527, 0.96)
        view = self.frame()
        self.assertIsNotNone(view.card_match("daily_extra_title", (18, 108, 205, 510), 0.88))
        self.assertIsNotNone(view.card_match("daily_coins", (18, 481, 151, 590), 0.88))
        title = view.card_match("red_ten_title", (18, 300, 205, 500), 0.88)
        self.assertEqual(view.red_ten_card_progress(title), 4)
        self.assertIsNotNone(view.activity_button("red_ten_title", "red_ten_entry"))

    def test_current_hot_book_card_is_identified_as_an_invite(self):
        self.paste("current_skip_invite_read", 39, 368)
        view = self.frame()
        title = view.task_card_title("skip_invite_read", (18, 108, 290, 500), 0.81)
        self.assertIsNotNone(title)
        self.assertIsNone(view.task_card_title("reading_challenge", (18, 108, 290, 500), 0.81))

    def test_daily_expand_requires_the_donation_section_below(self):
        self.paste("welfare", 57, 64)
        self.paste("daily_group_expand", 217, 586)
        self.assertIsNone(self.frame().daily_expand_button())
        self.paste("skip_donation_coins", 38, 659, 0.96)
        self.assertIsNotNone(self.frame().daily_expand_button())

    def test_piggy_requires_coin_header_and_known_reward_button(self):
        self.paste("header_case_88", 386, 204)
        self.assertIsNone(self.frame().chest_offer(PIGGY_TASK))
        self.paste("embedded_coin_earnings", 37, 128)
        self.assertEqual(self.frame().chest_offer(PIGGY_TASK)[1], 88)

    def test_floating_chest_distinguishes_cooldown_from_claim(self):
        self.paste("float_wait", 423, 998)
        self.assertEqual(self.frame().chest_waiting(FLOAT_TASK), "cooldown")
        self.assertIsNone(self.frame().chest_offer(FLOAT_TASK))

    def test_floating_chest_matches_digits_independently_of_button_label(self):
        self.paste("float_case_90", 389, 992)
        self.assertEqual(self.frame().chest_offer(FLOAT_TASK)[1], 90)
        self.paste("float_digits_88", 435, 998)
        self.assertEqual(self.frame().chest_offer(FLOAT_TASK)[1], 88)
        self.paste("float_digits_90", 434, 998)
        self.pixels[1000:1013, 440:450] = 154
        self.assertIsNone(self.frame().chest_offer(FLOAT_TASK))

    def test_standalone_welfare_detects_75_coin_chest_at_the_bottom_edge(self):
        self.paste("welfare", 57, 64)
        self.paste("float_possible_reward", 390, 1050)
        self.paste("float_digits_75", 435, 1050)
        self.assertEqual(self.frame().chest_offer(FLOAT_TASK)[1], 75)

    def test_piggy_higher_preview_still_requires_its_left_88_coin_choice(self):
        self.paste("embedded_coin_earnings", 37, 128)
        self.paste("header_case_296", 382, 202)
        self.assertEqual(self.frame().chest_offer(PIGGY_TASK)[1], 88)
        self.paste("piggy_choice_title", 141, 329)
        self.paste("piggy_choice_own", 103, 560)
        self.paste("piggy_choice_direct", 306, 617)
        self.paste("piggy_choice_88", 126, 513)
        self.assertIsNone(self.frame().piggy_direct_choice())
        self.paste("piggy_choice_direct", 106, 617)
        self.assertIsNotNone(self.frame().piggy_direct_choice())

    def test_chests_verify_different_coin_receipts(self):
        self.paste("float_record", 23, 345)
        self.paste("float_ledger_90", 434, 359)
        self.paste("piggy_record", 23, 429)
        self.paste("piggy_ledger_88", 434, 442)
        self.assertEqual(self.frame().receipt_count(FLOAT_RECORD), 1)
        self.assertEqual(self.frame().receipt_count(PIGGY_RECORD), 1)
        self.assertEqual(self.frame().receipt_count(FLOAT_RECORD_88), 0)

    def test_red_ten_only_opens_from_zero_progress(self):
        self.paste("red_ten_detail", 126, 116)
        self.paste("red_ten_first_open", 211, 546)
        self.paste("red_ten_one_detail", 343, 950)
        self.assertIsNone(self.frame().red_ten_open_button(0))
        self.paste("red_ten_zero_detail", 343, 950)
        self.assertIsNotNone(self.frame().red_ten_open_button(0))

    def test_red_ten_matches_the_current_round_and_leaves_video_gate_alone(self):
        self.paste("red_ten_detail", 126, 116)
        self.paste("red_ten_first_open", 211, 546)
        self.paste("red_ten_progress_4", 359, 946)
        self.assertEqual(self.frame().red_ten_progress(), 4)
        self.assertIsNone(self.frame().red_ten_open_button(3))
        self.paste("red_ten_video_round", 164, 447)
        self.assertTrue(self.frame().red_ten_video_round())
        self.assertIsNone(self.frame().red_ten_open_button(4))

    def test_red_ten_current_sixth_round_requires_video(self):
        self.paste("red_ten_detail", 126, 116)
        self.paste("red_ten_first_open", 211, 546)
        self.paste("red_ten_count_five", 357, 946)
        self.paste("red_ten_watch_super", 68, 821)
        view = self.frame()
        self.assertEqual(view.red_ten_progress(), 5)
        self.assertTrue(view.red_ten_video_round())
        self.assertIsNone(view.red_ten_open_button(5))

    def test_red_ten_direct_reward_requires_left_label_and_exact_amount(self):
        self.paste("red_ten_detail", 126, 116)
        self.paste("red_ten_choice", 148, 310)
        self.paste("red_ten_direct_400", 300, 616)
        self.assertIsNone(self.frame().red_ten_direct_button())
        self.paste("red_ten_direct_400", 85, 616)
        self.assertIsNone(self.frame().red_ten_direct_button())
        self.paste("red_ten_direct_label", 81, 465)
        self.assertIsNotNone(self.frame().red_ten_direct_button())

    def test_red_ten_receipt_requires_400_on_its_own_row(self):
        self.paste("red_ten_record", 23, 345)
        self.paste("red_ten_ledger_400", 431, 441)
        self.assertEqual(self.frame().receipt_count(RED_TEN_RECORD), 0)
        self.paste("red_ten_ledger_400", 431, 358)
        self.assertEqual(self.frame().receipt_count(RED_TEN_RECORD), 1)

    def test_water_makeup_requires_its_own_card_and_is_never_a_direct_offer(self):
        self.paste("water_reward_title", 36, 335)
        self.paste("water_extra_button", 370, 349)
        self.assertIsNone(self.frame().water_entry(supplement=True))
        self.paste("water_makeup_hint", 36, 368)
        self.assertIsNotNone(self.frame().water_entry(supplement=True))
        self.assertIsNone(self.frame().water_entry())

    def test_water_choice_requires_the_left_reward_label_and_94_coins(self):
        self.paste("water_detail_title", 138, 77)
        self.paste("water_choice", 129, 348)
        self.paste("water_choice_94", 95, 655)
        self.assertIsNone(self.frame().water_direct_choice())
        self.paste("water_choice_direct", 104, 593)
        self.assertIsNotNone(self.frame().water_direct_choice())
        self.paste("water_record", 23, 345)
        self.paste("water_ledger_94", 432, 357)
        self.assertEqual(self.frame().receipt_count(WATER_RECORD), 1)

    def test_draw_streak_requires_a_claimable_coin_tile_and_its_own_ledger_row(self):
        self.paste("draw_detail", 22, 110)
        self.paste("draw_streak_38", 53, 918)
        self.assertIsNone(self.frame().draw_streak_ready())
        self.paste("draw_streak_zero", 43, 824)
        self.assertIsNotNone(self.frame().draw_streak_ready())
        self.paste("draw_streak_38_done", 49, 916)
        self.assertTrue(self.frame().draw_streak_done())
        self.assertIsNone(self.frame().draw_streak_ready())
        self.paste("draw_streak_record", 24, 347)
        self.paste("draw_ledger_38", 433, 357)
        self.assertEqual(self.frame().receipt_count(DRAW_STREAK_RECORD), 1)

    def test_sleep_running_status_never_produces_a_start_button(self):
        self.paste("sleep_detail", 185, 115)
        self.paste("sleep_active", 30, 222)
        self.paste("sleep_wake", 193, 1001)
        self.assertTrue(self.frame().sleep_is_active())
        self.assertIsNone(self.frame().sleep_ready_button())
        self.assertIsNone(self.frame().sleep_direct_132())

    def test_sleep_claim_requires_awake_state_and_exact_amount(self):
        self.paste("sleep_detail", 185, 115)
        self.paste("sleep_direct_132", 175, 1018)
        self.paste("sleep_claim_hi", 35, 225)
        self.assertIsNone(self.frame().sleep_direct_132())
        self.paste("sleep_due_badge_132", 231, 547)
        self.assertIsNotNone(self.frame().sleep_direct_132())

    def test_timed_claim_requires_active_window_and_189_coin_amount(self):
        self.paste("timed_detail", 177, 551)
        self.paste("timed_19_hour", 107, 633)
        self.paste("timed_claim_189", 177, 765)
        self.assertIsNone(self.frame().timed_ready())
        self.paste("timed_window_prefix", 166, 839)
        self.assertIsNotNone(self.frame().timed_ready())
        self.paste("timed_tomorrow", 211, 768)
        self.paste("timed_done_hint", 155, 839)
        self.assertTrue(self.frame().timed_done())
        self.assertIsNone(self.frame().timed_ready())
        self.paste("timed_record", 23, 346)
        self.paste("timed_ledger_189", 428, 358)
        self.assertEqual(self.frame().receipt_count(TIMED_RECORD), 1)

    def test_timed_card_tomorrow_is_separate_from_claimable_window(self):
        self.paste("timed_reward_title", 38, 527)
        self.paste("timed_card_tomorrow", 373, 542)
        self.assertIsNone(self.frame().timed_card_wait())
        self.paste("timed_card_wait_hint", 37, 563)
        self.assertIsNotNone(self.frame().timed_card_wait())
        self.assertIsNone(self.frame().timed_ready())

    def test_car_daily_entry_requires_the_browse_rule_and_388_coin_amount(self):
        self.paste("car_daily_title", 38, 793)
        self.paste("car_daily_open", 377, 806)
        self.assertIsNone(self.frame().car_daily_entry())
        self.paste("car_rule_15", 37, 824)
        self.assertIsNone(self.frame().car_daily_entry())
        self.paste("car_amount_388", 191, 795)
        self.assertIsNotNone(self.frame().car_daily_entry())
        self.paste("car_daily_record", 22, 347)
        self.paste("car_daily_ledger_388", 426, 358)
        self.assertEqual(self.frame().receipt_count(CAR_DAILY_RECORD), 1)

    def test_reading_challenge_claim_requires_the_first_98_coin_tier(self):
        self.paste("reading_challenge", 35, 160)
        self.paste("reading_challenge_claim", 381, 172)
        self.assertIsNone(self.frame().reading_challenge_ready())
        self.paste("reading_challenge_ready_98", 38, 230)
        self.assertIsNotNone(self.frame().reading_challenge_ready())
        self.paste("reading_challenge_dialog", 146, 334)
        self.paste("reading_challenge_direct_98", 176, 659)
        self.assertIsNotNone(self.frame().reading_challenge_direct())

    def test_reading_challenge_105_uses_the_lower_direct_button(self):
        self.paste("reading_105_window", 149, 336)
        self.paste("reading_105_video", 177, 602)
        self.assertIsNone(self.frame().reading_challenge_direct(105))
        self.paste("reading_105_direct", 176, 659)
        self.assertEqual(self.frame().reading_challenge_direct(105).y, 659)

    def test_rain_only_taps_packets_during_countdown_and_checks_direct_result(self):
        self.pixels.fill(32)
        self.paste("rain_packet_upper", 286, 250)
        self.assertIsNone(self.frame().rain_packet())
        self.pixels[125:143, 323:397] = 220
        self.assertIsNotNone(self.frame().rain_packet())
        self.paste("rain_result_heading", 114, 307)
        self.paste("rain_direct_claim", 207, 760)
        self.assertIsNone(self.frame().rain_direct_reward())
        self.paste("rain_result_10", 184, 369)
        self.assertIsNotNone(self.frame().rain_direct_reward())

    def test_meal_bonus_requires_pending_label_and_matching_first_tile(self):
        self.paste("meal_bonus_35", 60, 958)
        self.assertIsNone(self.frame().meal_bonus_button())
        self.paste("meal_first_bonus", 53, 1037)
        self.assertIsNotNone(self.frame().meal_bonus_button())

    def test_two_meal_rewards_have_separate_receipts(self):
        self.paste("meal_record", 23, 349)
        self.paste("meal_79_amount", 435, 360)
        self.paste("meal_bonus_record", 22, 430)
        self.paste("meal_35_amount", 435, 443)
        self.assertEqual(self.frame().receipt_count(DINNER_RECORD), 1)
        self.assertEqual(self.frame().receipt_count(MEAL_BONUS_RECORD), 1)

    def test_lunch_and_second_day_have_independent_ready_markers(self):
        self.paste("meal_detail", 50, 75)
        self.paste("meal_lunch_160", 163, 754)
        self.paste("meal_streak_second_154", 145, 961)
        self.assertIsNone(self.frame().meal_lunch_button())
        self.assertIsNone(self.frame().meal_streak_day2_button())
        self.paste("meal_lunch_window", 94, 316)
        self.assertIsNotNone(self.frame().meal_lunch_button())
        self.assertIsNone(self.frame().meal_streak_day2_button())
        self.paste("meal_streak_second_ready", 139, 1043)
        self.assertIsNotNone(self.frame().meal_streak_day2_button())


class ReceiptTest(unittest.TestCase):
    def test_day2_collapsed_card_proceeds_to_official_receipt(self):
        app = Fanqie(Mock())
        card, dialog, collapsed = Mock(), Mock(), Mock()
        card.returning_offer.return_value = (RETURN_DAY2_REWARD, Mock())
        dialog.returning_dialog_button.return_value = Mock()
        collapsed.returning_claimed.return_value = False
        collapsed.returning_dialog_button.return_value = None
        collapsed.welfare.return_value = True
        collapsed.welfare_dimmed.return_value = False
        app.top = Mock(return_value=(card, None))
        app.open_coin_ledger = Mock()
        app.receipt = Mock(side_effect=[Receipt(178, 0), Receipt(46978, 1, True)])
        app.leave_ledger = Mock()
        app.tap = Mock()
        app.prepare_reward = Mock()
        frames = iter((dialog, collapsed))

        def wait_for(check, _message):
            view = next(frames)
            self.assertTrue(check(view))
            return view

        app.wait_for = wait_for
        result = app.claim_returning(expected_amount=RETURN_DAY2_REWARD)
        self.assertEqual("verified", result["status"])
        app.prepare_reward.assert_called_once_with(
            RETURN_DAY2_RECORD, "老用户7天回归礼", RETURN_DAY2_REWARD, Receipt(178, 0),
        )
        self.assertEqual(2, app.open_coin_ledger.call_count)

    def test_inventory_checks_again_when_controls_were_clipped(self):
        frames = []
        for has_entry in (False, True):
            view = Mock(spec=Frame)
            view.height = 1095
            view.match.return_value = None
            view.chest_waiting.return_value = None
            view.chest_offer.return_value = None
            view.balance_link.return_value = None
            view.floating_label.return_value = None
            view.daily_expand_button.return_value = None
            title = Match(22, 390, 150, 23, 1.0)
            view.task_card_title.side_effect = lambda name, *args: title if name == "timed_reward_title" else None
            view.red_ten_card_title.return_value = None
            view.timed_card_wait.return_value = None
            view.activity_button.return_value = title if has_entry else None
            view.footer.return_value = has_entry
            frames.append(view)
        fanqie = Fanqie(Mock())
        fanqie.top = Mock(return_value=(frames[0], None))
        fanqie.swipe = Mock()
        fanqie.welfare_frame = Mock(return_value=frames[1])
        result = fanqie.inventory()
        row, = result["known_tasks"]
        self.assertEqual(("每天定时领奖", Evidence.ENTRY), (row["task"], row["evidence"]))

    def test_locked_phone_does_not_start_app(self):
        device = Mock()
        fanqie = Fanqie(device)
        fanqie.focus = Mock(return_value="mCurrentFocus=Window{42 u0 NotificationShade}")
        with self.assertRaisesRegex(ClaimError, "锁屏"):
            fanqie.open_welfare()
        device.call.assert_not_called()

    def test_changed_chest_amount_is_skipped_before_opening_receipt(self):
        fanqie = Fanqie(Mock())
        frame = Mock()
        frame.chest_offer.return_value = (Mock(), 68)
        fanqie.top = Mock(return_value=(frame, None))
        fanqie.open_coin_ledger = Mock()
        result = fanqie.claim_chest(FLOAT_TASK, expected_amount=90)
        self.assertEqual("condition_changed", result["status"])
        fanqie.open_coin_ledger.assert_not_called()

    def test_catalog_lists_unseen_tasks_and_preserves_the_live_status(self):
        fanqie = Fanqie(Mock())
        fanqie.inventory = Mock(return_value={
            "status": "scanned_to_footer",
            "reached_footer": True,
            "coverage_counts": {"mapped": 1},
            "known_tasks": [{"task": "睡觉赚金币", "type": "按页面开放时间", "observed_state": "计时中"}],
        })
        report = fanqie.coverage_report()
        rows = {row["task"]: row for row in report["known_tasks"]}
        self.assertEqual(report["visible_coverage_counts"], {"mapped": 1})
        self.assertTrue(rows["睡觉赚金币"]["visible_now"])
        self.assertEqual(rows["睡觉赚金币"]["observed_state"], "计时中")
        self.assertFalse(rows["5道题，轻松赚金币"]["visible_now"])
        self.assertEqual(rows["5道题，轻松赚金币"]["coverage"], "excluded")
        self.assertIn("理财", rows["5道题，轻松赚金币"]["execution_note"])

    def test_batch_reports_later_tasks_as_unattempted_when_a_receipt_is_pending(self):
        journal = SimpleNamespace(entries={})
        fanqie = Fanqie(Mock(), journal)
        fanqie.inventory = Mock(return_value={
            "status": "scanned_to_footer", "coverage_counts": {"mapped": 2},
            "known_tasks": [{"task": name, "coverage": "mapped"} for name in ("first", "second")],
        })
        fanqie.frame = Mock()
        fanqie.frame.return_value.header.return_value = None

        def first():
            journal.entries["receipt"] = {}
            return {"task": "first", "status": "unverified"}

        second = Mock()
        fanqie.task_actions = Mock(return_value={"first": first, "second": second})
        result = fanqie.run_all()
        self.assertEqual(result["status"], "partial")
        self.assertEqual([row["status"] for row in result["results"]], ["unverified", "not_attempted"])
        second.assert_not_called()

    def test_requires_new_matching_receipt_and_exact_balance_increase(self):
        before = Receipt(balance=100, matching_visible_rows=1)
        self.assertTrue(Receipt(200, 2).confirms(before, 100))
        self.assertFalse(Receipt(200, 1).confirms(before, 100))
        self.assertFalse(Receipt(100, 2).confirms(before, 100))
        self.assertFalse(Receipt(300, 2).confirms(before, 100))

    def test_new_top_row_can_replace_an_older_visible_row(self):
        before = Receipt(100, 1)
        self.assertTrue(Receipt(200, 1, latest_matches=True).confirms(before, 100))
        self.assertFalse(Receipt(200, 1, latest_matches=True).confirms(Receipt(100, 1, True), 100))
        self.assertFalse(Receipt(200, 1, latest_matches=True).confirms(before, 79))


class PendingReceiptsTest(unittest.TestCase):
    def test_alternate_shop_reward_requires_a_new_same_task_receipt(self):
        with TemporaryDirectory() as directory:
            journal = PendingReceipts(Path(directory) / "pending.json")
            journal.begin(SHOP_RECORD, "浏览商品赚钱", 100, Receipt(46978, 0), alternatives=({
                "record": SHOP_ALTERNATE_RECORD, "amount": 360, "before": asdict(Receipt(46978, 1, True)),
            },))
            app = Fanqie(Mock(), PendingReceipts(journal.path))
            entry = app.journal.entries[SHOP_RECORD[0]]
            app.receipt = Mock(return_value=Receipt(47338, 0))
            app.receipt_rows = Mock(side_effect=[Receipt(47338, 1, True), Receipt(47338, 2, True)])
            self.assertEqual("unverified", app.verify_recorded_reward(Mock(), entry)["status"])
            self.assertIn(SHOP_RECORD[0], app.journal.entries)
            result = app.verify_recorded_reward(Mock(), entry)
            self.assertEqual("verified", result["status"])
            self.assertEqual(360, result["after"]["balance"] - result["before"]["balance"])
            self.assertEqual({}, PendingReceipts(journal.path).entries)

    def test_write_failure_keeps_current_receipt_state(self):
        with TemporaryDirectory() as directory:
            journal = PendingReceipts(Path(directory) / "pending.json")
            before = Receipt(100, 1)
            with patch.object(Path, "replace", side_effect=OSError("disk write failed")):
                with self.assertRaises(OSError):
                    journal.begin(SHOP_RECORD, "浏览商品赚钱", 100, before)
            self.assertEqual(journal.entries, {})
            journal.begin(SHOP_RECORD, "浏览商品赚钱", 100, before)
            with patch.object(Path, "replace", side_effect=OSError("disk write failed")):
                with self.assertRaises(OSError):
                    journal.clear(SHOP_RECORD)
            self.assertEqual(journal.entries, PendingReceipts(journal.path).entries)
            self.assertIn(SHOP_RECORD[0], journal.entries)

    def test_pending_receipt_survives_restart_and_prevents_duplicate_attempt(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "pending.json"
            first = PendingReceipts(path)
            before = Receipt(100, 1)
            first.begin(SHOP_RECORD, "浏览商品赚钱", 100, before)

            resumed = PendingReceipts(path)
            saved = resumed.entries[SHOP_RECORD[0]]
            self.assertEqual(Receipt(**saved["before"]), before)
            with self.assertRaises(ClaimError):
                resumed.begin(SHOP_RECORD, "浏览商品赚钱", 100, before)
            resumed.clear(SHOP_RECORD)
            self.assertEqual(PendingReceipts(path).entries, {})

    def test_reconciliation_clears_only_a_confirmed_receipt(self):
        with TemporaryDirectory() as directory:
            journal = PendingReceipts(Path(directory) / "pending.json")
            before = Receipt(100, 1)
            journal.begin(SHOP_RECORD, "浏览商品赚钱", 100, before)
            journal.begin(DINNER_RECORD, "晚饭补贴", 79, before)
            fanqie = Fanqie(Mock(), journal)
            fanqie.open_coin_ledger = Mock()
            fanqie.leave_ledger = Mock()
            fanqie.receipt = Mock(side_effect=[Receipt(200, 2, True), Receipt(200, 0)])

            result = fanqie.reconcile_pending()

            self.assertEqual([row["status"] for row in result], ["verified", "unverified"])
            self.assertEqual(set(journal.entries), {DINNER_RECORD[0]})
            fanqie.leave_ledger.assert_called_once()

    def test_earning_tab_ignores_floating_and_unrelated_buttons(self):
        root = fromstring("""<hierarchy>
            <node package="com.dragon.read" text="点击赚钱" bounds="[420,710][480,760]"/>
            <node package="com.dragon.read" text="赚钱" bounds="[220,1045][270,1080]"/>
            <node package="com.other" text="赚钱" bounds="[228,1045][277,1080]"/>
        </hierarchy>""")
        self.assertEqual(
            earning_tab(SimpleNamespace(root=root), SimpleNamespace(width=490, height=1095)),
            (220, 1045, 270, 1080),
        )

    def test_shifted_reward_tab_uses_neighbors_and_deduplicates_its_container(self):
        root = fromstring("""<hierarchy>
            <node package="com.dragon.read" text="书城" bounds="[30,981][78,1011]"/>
            <node package="com.dragon.read" text="书架" bounds="[292,984][340,1013]"/>
            <node package="com.dragon.read" text="我的" bounds="[400,981][436,1014]"/>
            <node package="com.dragon.read" content-desc="福利，未选中，选项卡" bounds="[108,940][207,1019]">
                <node package="com.dragon.read" text="福利" bounds="[137,982][177,1014]"/>
            </node>
        </hierarchy>""")
        frame = SimpleNamespace(width=490, height=1095)
        self.assertEqual(earning_tab(SimpleNamespace(root=root), frame, allow_legacy=False), (137, 982, 177, 1014))

    def test_shifted_reward_tab_rejects_missing_home_neighbors_and_ambiguous_matches(self):
        root = fromstring("""<hierarchy>
            <node package="com.dragon.read" text="福利" bounds="[137,982][177,1014]"/>
            <node package="com.dragon.read" text="赚钱" bounds="[234,984][269,1014]"/>
            <node package="com.dragon.read" text="书架" bounds="[292,984][340,1013]"/>
            <node package="com.dragon.read" text="我的" bounds="[400,981][436,1014]"/>
        </hierarchy>""")
        frame = SimpleNamespace(width=490, height=1095)
        self.assertIsNone(earning_tab(SimpleNamespace(root=root), frame, allow_legacy=False))
        root.remove(root[-1])
        self.assertIsNone(earning_tab(SimpleNamespace(root=root), frame, allow_legacy=False))

    def test_open_welfare_uses_the_navigation_row_in_a_different_home_activity(self):
        device = Mock()
        fanqie = Fanqie(device)
        fanqie.focus = Mock(return_value="mCurrentFocus=Window{1 u0 com.dragon.read/com.dragon.read.MainActivity}")
        frame = Mock(width=490, height=1095)
        for method in ("welfare", "welfare_promo", "header", "booking_open", "meal_open", "red_ten_open",
                       "water_open", "draw_open", "sleep_open", "match"):
            getattr(frame, method).return_value = None
        fanqie.frame = Mock(return_value=frame)
        fanqie.wait_for = Mock()
        fanqie.welfare_frame = Mock()
        device.screen.return_value = SimpleNamespace(root=fromstring("""<hierarchy>
            <node package="com.dragon.read" text="福利" bounds="[137,982][177,1014]"/>
            <node package="com.dragon.read" text="书架" bounds="[292,984][340,1013]"/>
            <node package="com.dragon.read" text="我的" bounds="[400,981][436,1014]"/>
        </hierarchy>"""))
        fanqie.open_welfare()
        device.tap.assert_called_once_with((137, 982, 177, 1014))
        fanqie.welfare_frame.assert_called_once()

    def test_open_welfare_does_not_interrupt_an_active_call(self):
        device = Mock()
        device.call.return_value = b"mCurrentFocus=Window{1 u0 com.tencent.mm/com.tencent.mm.plugin.voip.ui.VideoActivity}"
        with self.assertRaises(ClaimError):
            Fanqie(device).open_welfare()
        device.call.assert_called_once_with("shell", "dumpsys", "window")

    def test_focus_uses_the_phone_screen_when_an_empty_virtual_display_is_listed_first(self):
        device = Mock()
        device.call.return_value = (
            b"  Display: mDisplayId=3\n  mCurrentFocus=null\n"
            b"  Display: mDisplayId=0 (organized)\n"
            b"  mCurrentFocus=Window{1 u0 com.dragon.read/com.dragon.read.MainActivity}\n"
        )
        self.assertIn("com.dragon.read/", Fanqie(device).focus())

    def test_focus_does_not_treat_an_app_on_a_virtual_display_as_the_phone_screen(self):
        device = Mock()
        device.call.return_value = (
            b"  Display: mDisplayId=3\n"
            b"  mCurrentFocus=Window{1 u0 com.dragon.read/com.dragon.read.MainActivity}\n"
            b"  Display: mDisplayId=0 (organized)\n  mCurrentFocus=null\n"
        )
        self.assertEqual(Fanqie(device).focus(), "mCurrentFocus=null")
        with patch("fanqie_tasks.time.sleep"), self.assertRaisesRegex(ClaimError, "未读取到手机主屏"):
            Fanqie(device).open_welfare()
        self.assertTrue(all(call.args == ("shell", "dumpsys", "window") for call in device.call.call_args_list))

    def test_open_welfare_does_not_interrupt_a_call_when_a_virtual_display_is_listed_first(self):
        device = Mock()
        device.call.return_value = (
            b"  Display: mDisplayId=3\n  mCurrentFocus=null\n"
            b"  Display: mDisplayId=0 (organized)\n"
            b"  mCurrentFocus=Window{1 u0 com.tencent.mm/com.tencent.mm.plugin.voip.ui.VideoActivity}\n"
        )
        with self.assertRaisesRegex(ClaimError, "手机正在通话"):
            Fanqie(device).open_welfare()
        device.call.assert_called_once_with("shell", "dumpsys", "window")

    def test_capture_stops_when_another_app_is_foreground(self):
        device = Mock()
        device.call.return_value = b"mCurrentFocus=Window{1 u0 com.other/com.other.MainActivity}"
        with self.assertRaises(ClaimError):
            Fanqie(device).frame()
        device.call.assert_called_once_with("shell", "dumpsys", "window")

    def test_focus_transition_rechecks_before_using_the_device(self):
        device = Mock()
        device.call.side_effect = [
            b"mCurrentFocus=null",
            b"mCurrentFocus=Window{1 u0 com.dragon.read/com.dragon.read.bullet.widget.BulletContainerActivity}",
        ]
        Fanqie(device).require_app("BulletContainerActivity")
        self.assertEqual(device.call.call_count, 2)

    def test_already_claimed_meal_slots_do_not_open_the_ledger(self):
        detail = Mock(height=1095)
        detail.match.side_effect = lambda name, *args: (
            object() if name in {"meal_dinner_done", "meal_bonus_done"} else None
        )
        fanqie = Fanqie(Mock())
        fanqie.open_meal_detail = Mock(return_value=detail)
        fanqie.open_coin_ledger = Mock()
        fanqie.back = Mock()

        result = fanqie.claim_meal()

        self.assertEqual(result["status"], "already_claimed")
        self.assertEqual(len(result["rewards"]), 2)
        fanqie.open_meal_detail.assert_called_once()
        fanqie.open_coin_ledger.assert_not_called()
        fanqie.back.assert_called_once()
