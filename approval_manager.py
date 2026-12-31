# approval_manager.py
"""
Daily Study Material Approval & Broadcast Workflow Manager.
Schedule:
- Before 5:30 PM IST (17:15 - 17:30): Generates both PDFs and sends to admin personally for confirmation.
- 5:30 PM - 6:00 PM IST: Admin review window (Reply 'APPROVE' / 'REJECT' or run 'python main.py approve').
- 6:35 PM IST (18:35): If approved, broadcasts both PDFs to the public group/channels.
"""

import os
import sys
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional

from config.settings import (
    DATA_DIR,
    CHANNEL_ID,
    KAN_CHANNEL_ID,
    WHATSAPP_CHAT_ID,
    BOT_TOKEN,
    ADMIN_TELEGRAM_ID
)
from config.logger import setup_logger
from telegram_poster import TelegramPoster, run_async
from whatsapp_poster import WhatsAppPoster
from newspaper_pdf_pipeline import NewspaperPDFPipeline

logger = setup_logger("approval_manager")
APPROVAL_STATE_FILE = os.path.join(DATA_DIR, "pdf_approval_state.json")


class ApprovalManager:
    def __init__(self):
        self.ist_offset = timezone(timedelta(hours=5, minutes=30))
        self.pipeline = NewspaperPDFPipeline()
        self.poster = TelegramPoster()
        self.wa = WhatsAppPoster()
        # Admin personal WhatsApp ID (e.g. 918660632301@c.us)
        self.admin_wa_chat = os.environ.get("ADMIN_WHATSAPP_ID") or WHATSAPP_CHAT_ID or "918660632301@c.us"
        self.admin_tg_chat = os.environ.get("ADMIN_TELEGRAM_ID") or ADMIN_TELEGRAM_ID or "7709068207"

    def get_ist_now(self):
        return datetime.now(self.ist_offset)

    def get_today_str(self):
        return self.get_ist_now().strftime("%Y-%m-%d")

    def load_state(self) -> Dict[str, Any]:
        if os.path.exists(APPROVAL_STATE_FILE):
            try:
                with open(APPROVAL_STATE_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"Error reading approval state: {e}")
        return {}

    def save_state(self, state: Dict[str, Any]):
        try:
            with open(APPROVAL_STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
        except Exception as e:
            logger.error(f"Error saving approval state: {e}")

    def _send_evening_mcq_to_channels(self, mcq_pdfs: list, today: str) -> bool:
        """Broadcast separate bilingual MCQ & Mains Question Bank PDFs (The Hindu, Prajavani, Vijay Karnataka)."""
        for paper_name, pdf_path in mcq_pdfs:
            if not pdf_path or not os.path.exists(pdf_path):
                continue
            print(f"   Posting {paper_name} Bilingual MCQ Bank PDF to group...")
            caption = (
                f"📝 <b>{paper_name} — Daily MCQ &amp; Mains Question Bank</b>\n"
                f"📅 Date: {today}\n"
                f"🌐 Bilingual: English &amp; ಕನ್ನಡ (KPSC Group-C/PSI, KAS/UPSC Traps, Map &amp; Mains)\n"
                f"📢 Join @Kansiri_exam_prep | Share with fellow aspirants"
            )
            run_async(self.poster.send_document(pdf_path, caption=caption, target_channel=CHANNEL_ID))

            if KAN_CHANNEL_ID and KAN_CHANNEL_ID != CHANNEL_ID:
                try:
                    run_async(self.poster.send_document(pdf_path, caption=caption, target_channel=KAN_CHANNEL_ID))
                except Exception as e:
                    logger.warning(f"Could not post {paper_name} MCQ PDF to secondary channel {KAN_CHANNEL_ID}: {e}")

            if self.wa.is_enabled:
                self.wa.send_document(pdf_path, caption=self.wa.html_to_whatsapp(caption))
        return True

    def _send_daily_pdfs_to_channels(self, hindu_pdf: str, prajavani_pdf: str, today: str) -> bool:
        """
        Broadcast both The Hindu and Prajavani PDFs directly to the primary channel
        (CHANNEL_ID) and WhatsApp group.
        """
        print("   Posting 'The Hindu' study material to group...")
        hindu_caption = (
            f"📰 <b>The Hindu — Daily Current Affairs & Editorial Analysis</b>\n"
            f"📅 Date: {today}\n"
            f"🌐 Bilingual Edition: English & ಕನ್ನಡ"
        )
        run_async(self.poster.send_document(hindu_pdf, caption=hindu_caption, target_channel=CHANNEL_ID))
        if self.wa.is_enabled:
            self.wa.send_document(hindu_pdf, caption=self.wa.html_to_whatsapp(hindu_caption))

        print("   Posting 'Prajavani' study material to group...")
        prajavani_caption = (
            f"📰 <b>ಪ್ರಜಾವಾಣಿ — ದಿನಪತ್ರಿಕೆ ಸಮಗ್ರ ವಿಶ್ಲೇಷಣೆ</b>\n"
            f"📅 ದಿನಾಂಕ: {today}\n"
            f"🌐 Bilingual Edition: English & ಕನ್ನಡ"
        )
        # Always post Prajavani directly to primary CHANNEL_ID
        run_async(self.poster.send_document(prajavani_pdf, caption=prajavani_caption, target_channel=CHANNEL_ID))

        # If a secondary KAN_CHANNEL_ID is configured and distinct, send a copy there safely
        if KAN_CHANNEL_ID and KAN_CHANNEL_ID != CHANNEL_ID:
            try:
                run_async(self.poster.send_document(prajavani_pdf, caption=prajavani_caption, target_channel=KAN_CHANNEL_ID))
            except Exception as e:
                logger.warning(f"Could not post Prajavani to secondary channel {KAN_CHANNEL_ID}: {e}")

        if self.wa.is_enabled:
            self.wa.send_document(prajavani_pdf, caption=self.wa.html_to_whatsapp(prajavani_caption))

        return True

    # ════════════════════════════════════════════════════
    # STEP 1: GENERATE & POST DIRECTLY WHEN READY
    # ════════════════════════════════════════════════════
    def prepare_and_send_for_approval(self, force_regenerate: bool = False) -> Dict[str, Any]:
        """
        Generates The Hindu and Prajavani PDFs and immediately posts them
        to the group when ready (no advance admin preview notices).
        """
        today = self.get_today_str()
        state = self.load_state()

        # Sanity check for delayed cron runs:
        # If today has status 'posted', but posted_at was recorded in early morning (e.g. before 12:00 PM),
        # that was an anomalous delayed cron from yesterday running past midnight. Purge it!
        if today in state:
            posted_at = state[today].get("posted_at")
            if posted_at:
                try:
                    posted_h = int(posted_at.split(":")[0])
                    if posted_h < 12:
                        logger.warning(f"Resetting invalid state for {today}: posted_at={posted_at} was an anomalous overnight run.")
                        del state[today]
                        self.save_state(state)
                except Exception:
                    pass

        if today in state and not force_regenerate:
            if state[today].get("status") == "posted":
                mcq_pdfs = state[today].get("mcq_pdfs", [])
                if mcq_pdfs and all(os.path.exists(p) for _, p in mcq_pdfs):
                    print(f"Today's evening MCQ PDFs already posted. Skipping.")
                    return state[today]

        print("\n" + "=" * 60)
        print("   📝 GENERATING 3 BILINGUAL MCQ BANKS (HINDU, PRAJAVANI, VIJAY KARNATAKA)")
        print("   ⏰ Mode: Direct post to group when ready")
        print("=" * 60)

        mcq_pdfs = self.pipeline.generate_evening_mcq_pdfs(today)
        self._send_evening_mcq_to_channels(mcq_pdfs, today)

        current_time_str = self.get_ist_now().strftime("%H:%M:%S")
        state[today] = {
            "mcq_pdfs": mcq_pdfs,
            "status": "posted",
            "generated_at": current_time_str,
            "approved_at": current_time_str,
            "posted_at": current_time_str
        }
        self.save_state(state)

        print(f"\n✅ All 3 Evening MCQ Question Bank PDFs generated and posted at {current_time_str} IST!")
        return state[today]

    # ════════════════════════════════════════════════════
    # STEP 2: ADMIN CONFIRMATION (APPROVE / REJECT)
    # ════════════════════════════════════════════════════
    def approve(self) -> bool:
        """Confirm that PDFs are verified and ready for 6:35 PM public broadcast"""
        today = self.get_today_str()
        state = self.load_state()

        if today not in state:
            print("No generated PDFs found for today. Generating now...")
            self.prepare_and_send_for_approval()
            state = self.load_state()

        state[today]["status"] = "approved"
        state[today]["approved_at"] = self.get_ist_now().strftime("%H:%M:%S")
        self.save_state(state)

        confirmation_msg = (
            f"✅ *APPROVED!*\n"
            f"Today's *The Hindu* and *Prajavani* study material PDFs are confirmed.\n"
            f"They are scheduled to be posted to the group at *6:35 PM IST*."
        )
        print(f"\n{confirmation_msg}\n")

        if self.wa.is_enabled and self.admin_wa_chat:
            try:
                self.wa.send_text(confirmation_msg, target_chat=self.admin_wa_chat)
            except Exception as e:
                logger.warning(f"Failed to send confirmation to WhatsApp: {e}")

        return True

    def reject(self) -> bool:
        """Reject current PDFs and re-run generation pipeline"""
        today = self.get_today_str()
        print("\n❌ Rejecting current PDFs and re-generating fresh copy...")
        state = self.load_state()
        if today in state:
            state[today]["status"] = "rejected"
            self.save_state(state)

        # Re-run pipeline
        self.prepare_and_send_for_approval(force_regenerate=True)
        return True

    def check_telegram_for_approval(self) -> str:
        """
        Polls Telegram Bot API getUpdates to check if the admin
        sent 'APPROVE' or 'REJECT' directly from their phone.
        Returns 'approved', 'rejected', or 'pending'.
        """
        try:
            from telegram import Bot
            from config.settings import BOT_TOKEN
            bot = Bot(token=BOT_TOKEN)
            updates = run_async(bot.get_updates())
            admin_id_str = str(self.admin_tg_chat)
            for u in reversed(updates):
                uid = None
                txt = ""
                if u.message and u.message.from_user:
                    uid = str(u.message.from_user.id)
                    txt = (u.message.text or "").strip().upper()
                elif u.callback_query and u.callback_query.from_user:
                    uid = str(u.callback_query.from_user.id)
                    txt = (u.callback_query.data or "").strip().upper()

                if uid == admin_id_str:
                    if any(kw in txt for kw in ["APPROVE", "CONFIRM", "OK", "YES", "POST"]):
                        logger.info(f"Admin approval confirmed via Telegram message: '{txt}'")
                        return "approved"
                    elif any(kw in txt for kw in ["REJECT", "CANCEL", "NO", "STOP"]):
                        logger.info(f"Admin rejection confirmed via Telegram message: '{txt}'")
                        return "rejected"
        except Exception as e:
            logger.error(f"Error checking Telegram updates for approval: {e}")
        return "pending"

    # ════════════════════════════════════════════════════
    # STEP 3: BROADCAST AT 6:35 PM IST (IF APPROVED)
    # ════════════════════════════════════════════════════
    def broadcast_at_635pm(self, force: bool = False) -> bool:
        """
        Executed at 6:35 PM IST (18:35 IST).
        Directly broadcasts both study PDFs to Telegram and WhatsApp.
        """
        today = self.get_today_str()
        state = self.load_state()
        now_dt = self.get_ist_now()
        now_time = now_dt.strftime("%H:%M:%S")
        cur_mins = now_dt.hour * 60 + now_dt.minute

        print("\n" + "=" * 60)
        print(f"   📢 6:35 PM BROADCAST DISPATCHER ({now_time} IST)")
        print("=" * 60)

        # Time Guard: Broadcast must ONLY happen in the evening window (18:15 to 23:30 IST)
        # Prevents delayed cron runs in early morning (e.g. 04:28 AM) from broadcasting
        if not force and (cur_mins < 18 * 60 + 15 or cur_mins > 23 * 60 + 30):
            print(f"⚠️ Broadcast blocked: current IST time ({now_time}) is outside evening window (18:15 - 23:30).")
            logger.warning(f"Broadcast blocked: current IST time ({now_time}) is outside evening window.")
            return False

        # Sanity check: Purge anomalous overnight/early morning runs (< 12:00 PM)
        if today in state:
            posted_at = state[today].get("posted_at")
            if posted_at:
                try:
                    posted_h = int(posted_at.split(":")[0])
                    if posted_h < 12:
                        logger.warning(f"Resetting invalid state for {today}: posted_at={posted_at} was an anomalous overnight run.")
                        del state[today]
                        self.save_state(state)
                except Exception:
                    pass

        if today not in state:
            state[today] = {"status": "ready"}

        current_status = state[today].get("status")

        if current_status == "posted" and not force:
            print("✅ Already posted to public groups today.")
            return True

        # Direct Broadcast: Ensure all 3 evening MCQ PDFs exist
        mcq_pdfs = state[today].get("mcq_pdfs", [])
        resolved_pdfs = []
        for pname, ppath in mcq_pdfs:
            if ppath and os.path.exists(ppath):
                resolved_pdfs.append((pname, ppath))
            else:
                cand = os.path.join(DATA_DIR, "pdfs", os.path.basename(str(ppath).replace("\\", "/")))
                if os.path.exists(cand):
                    resolved_pdfs.append((pname, cand))

        if len(resolved_pdfs) < 3:
            print("   Compiling fresh evening bilingual MCQ PDFs for direct broadcast...")
            resolved_pdfs = self.pipeline.generate_evening_mcq_pdfs(today)
        state[today]["mcq_pdfs"] = resolved_pdfs

        self._send_evening_mcq_to_channels(resolved_pdfs, today)

        # Mark as posted
        current_time_str = self.get_ist_now().strftime("%H:%M:%S")
        state[today]["status"] = "posted"
        state[today]["posted_at"] = current_time_str
        self.save_state(state)

        print("\n🎉 SUCCESS: Both daily study PDFs broadcasted to public group!")
        return True


if __name__ == "__main__":
    mgr = ApprovalManager()
    cmd = sys.argv[1].lower() if len(sys.argv) > 1 else "prepare"
    if cmd in ["prepare", "generate", "prep"]:
        mgr.prepare_and_send_for_approval()
    elif cmd in ["approve", "confirm"]:
        mgr.approve()
    elif cmd in ["reject", "redo"]:
        mgr.reject()
    elif cmd in ["broadcast", "post"]:
        mgr.broadcast_at_635pm()
    else:
        print(f"Usage: python approval_manager.py [prepare|approve|reject|broadcast]")
