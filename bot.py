import asyncio
import html
import logging
import os
import tempfile
import urllib.parse
import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, CommandObject
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile

# ================= CONFIGURATION =================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9222896429:AAFbg6gaRPL20pIJW9PUj_QQ2L-C8i_EZdo")
ADMIN_ID = 8865667140

# Storage channel where uploaded files are saved (bot must be Admin with Post Messages)
DB_CHANNEL_ID = -1005939444003

# Channel where generated short links are auto-posted (defaults to DB_CHANNEL_ID if None)
SHARE_CHANNEL_ID = -1005939444003

# Channel users MUST join before receiving files (bot must be Admin in this exact channel)
FORCE_CHANNEL_ID = -1004413276693
FORCE_CHANNEL_LINK = "https://t.me/pgsaminpnl"

# Your MAIN channel link for the normal /start welcome message button
MAIN_CHANNEL_LINK = "https://t.me/pgsaminpnl"

# Set True only if you want ADMIN_ID to skip force-join check during testing
BYPASS_FORCE_SUB_FOR_ADMIN = False

# Always show Join + Verify prompt first when coming from a file link (even if already joined)
ALWAYS_SHOW_JOIN_PROMPT_FIRST = True

BOT_USERNAME = "pgsaminfilestore_bot"  # Without '@'

# EarnLinks API settings
EARNLINKS_API_KEY = os.environ.get("EARNLINKS_API_KEY", "12d83d1be58eaf6e6e8067e842aa81271d52a715")
EARNLINKS_API_URL = "https://earnlinks.in/api"

LOGO_PATH = "logo.jpg"  # Fallback image if user has no profile photo

# Optional: put your Telegram Premium custom emoji IDs here if you have them
PREMIUM_EMOJI_IDS = {
    "crown": "",
    "diamond": "",
    "sparkle": "",
    "bolt": "",
    "fire": "",
    "rocket": "",
}
# =================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


def em(key: str, fallback: str) -> str:
    """Return custom emoji tag if configured, otherwise fallback emoji."""
    eid = PREMIUM_EMOJI_IDS.get(key, "").strip()
    if eid.isdigit():
        return f'<tg-emoji emoji-id="{eid}">{fallback}</tg-emoji>'
    return fallback


async def is_user_joined(user_id: int) -> bool:
    """Check whether user is an active member/admin/creator of FORCE_CHANNEL_ID."""
    if BYPASS_FORCE_SUB_FOR_ADMIN and user_id == ADMIN_ID:
        logging.info("Force-sub bypassed for ADMIN_ID %s", user_id)
        return True
    if not FORCE_CHANNEL_ID:
        return True
    try:
        member = await bot.get_chat_member(chat_id=FORCE_CHANNEL_ID, user_id=user_id)
        status = getattr(member, "status", "")
        is_member_flag = getattr(member, "is_member", True)
        logging.info(
            "Force-sub check -> user_id=%s channel_id=%s status=%s is_member=%s",
            user_id,
            FORCE_CHANNEL_ID,
            status,
            is_member_flag,
        )
        if status in {"administrator", "creator"}:
            return True
        if status == "member" and is_member_flag is not False:
            return True
        return False
    except Exception as exc:
        logging.error(
            "Force-sub check failed for user %s on FORCE_CHANNEL_ID %s: %s",
            user_id,
            FORCE_CHANNEL_ID,
            exc,
        )
        return False


def build_force_join_keyboard(payload: str) -> InlineKeyboardMarkup:
    """Top row: Join Channel button | Bottom row: Verify button."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💎 Join Channel ✨", url=FORCE_CHANNEL_LINK)],
            [InlineKeyboardButton(text="⚡ Verify 👑", callback_data=f"verify:{payload}")],
        ]
    )


async def send_force_join_prompt(chat_id: int, payload: str) -> None:
    """Send Join Channel + Verify prompt."""
    force_text = (
        f"{em('crown', '👑')} <b>JOIN CHANNEL REQUIRED TO GET FILE</b> {em('diamond', '💎')}\n\n"
        f"{em('sparkle', '✨')} <b>CHANNEL JOIN KORUN:</b>\n"
        "<b>FILE PETE HOLE AGE AMADER CHANNEL E JOIN KORUN, TARPOR NICHER VERIFY BUTTON E CLICK KORUN. "
        "CHANNEL JOIN NA KORLE FILE DEWA HOBE NA.</b>\n\n"
        f"{em('fire', '🔥')} <b>HINGLISH:</b>\n"
        "<b>PEHLE CHANNEL JOIN KAREIN, USKE BAAD NICHE VERIFY BUTTON PAR CLICK KAREIN. "
        "CHANNEL JOIN KIYE BINA FILE NAHI MILEGI.</b>"
    )
    await bot.send_message(
        chat_id=chat_id,
        text=force_text,
        reply_markup=build_force_join_keyboard(payload),
        parse_mode="HTML",
    )


async def get_user_dp_or_logo(user_id: int) -> tuple[FSInputFile | str, str | None]:
    """Download user's current profile photo (DP) to a temp file; fallback to LOGO_PATH."""
    tmp_path = None
    try:
        photos = await bot.get_user_profile_photos(user_id=user_id, limit=1)
        if photos.total_count > 0 and photos.photos:
            sizes = photos.photos[0]
            best_photo = sizes[-1]
            tg_file = await bot.get_file(best_photo.file_id)
            fd, tmp_path = tempfile.mkstemp(suffix=".jpg", prefix=f"dp_{user_id}_")
            os.close(fd)
            await bot.download_file(tg_file.file_path, destination=tmp_path)
            return FSInputFile(tmp_path), tmp_path
    except Exception as exc:
        logging.warning("Could not fetch profile photo for user %s: %s", user_id, exc)

    if os.path.exists(LOGO_PATH):
        return FSInputFile(LOGO_PATH), None
    return LOGO_PATH, None


async def deliver_file_by_payload(chat_id: int, payload: str) -> bool:
    """Deliver stored file matching payload like 'file_123'."""
    try:
        message_id = int(payload.split("_", 1)[1])
        status_msg = await bot.send_message(
            chat_id=chat_id,
            text=f"{em('bolt', '⚡')} <b>PREPARING YOUR FILE... PLEASE WAIT.</b> {em('sparkle', '✨')}",
            parse_mode="HTML",
        )

        await bot.copy_message(
            chat_id=chat_id,
            from_chat_id=DB_CHANNEL_ID,
            message_id=message_id,
            caption=f"{em('diamond', '💎')} <b>HERE IS YOUR REQUESTED FILE.</b> {em('fire', '🔥')}",
            parse_mode="HTML",
        )
        try:
            await status_msg.delete()
        except Exception:
            pass
        return True
    except (ValueError, IndexError):
        await bot.send_message(
            chat_id=chat_id,
            text="⚠️ <b>INVALID FILE LINK FORMAT.</b>",
            parse_mode="HTML",
        )
        return False
    except Exception as exc:
        logging.error("Failed to deliver file payload %s: %s", payload, exc)
        await bot.send_message(
            chat_id=chat_id,
            text="❌ <b>FILE NOT FOUND OR HAS BEEN REMOVED.</b>",
            parse_mode="HTML",
        )
        return False


async def shorten_with_earnlinks(long_url: str) -> str | None:
    """Shorten URL via earnlinks.in API. Returns short URL or None if unavailable."""
    if not EARNLINKS_API_KEY or EARNLINKS_API_KEY == "YOUR_EARNLINKS_API_KEY":
        return None

    encoded_url = urllib.parse.quote(long_url, safe="")
    request_url = f"{EARNLINKS_API_URL}?api={EARNLINKS_API_KEY}&url={encoded_url}"

    timeout = aiohttp.ClientTimeout(total=15)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(request_url) as resp:
                if resp.status != 200:
                    logging.warning("EarnLinks API HTTP status: %s", resp.status)
                    return None

                text_body = (await resp.text()).strip()
                try:
                    data = await resp.json(content_type=None)
                    if isinstance(data, dict):
                        for key in ("shortenedUrl", "short_url", "url", "link"):
                            val = data.get(key)
                            if isinstance(val, str) and val.startswith("http"):
                                return val.strip()
                except Exception:
                    pass

                if text_body.startswith("http"):
                    return text_body
                logging.warning("Unexpected EarnLinks API response: %s", text_body[:200])
                return None
    except Exception as exc:
        logging.warning("EarnLinks API request failed: %s", exc)
        return None


async def post_link_to_channel(
    channel_id: int,
    share_link: str,
    file_name: str | None = None,
) -> tuple[bool, str | None]:
    """Post share link to channel with HTML first and plain-text fallback."""
    safe_link = html.escape(share_link)
    safe_name = html.escape(file_name) if file_name else ""
    file_line = f"<b>FILE:</b> <code>{safe_name}</code>\n" if safe_name else ""

    html_text = (
        f"{em('crown', '👑')} <b>NEW FILE AVAILABLE!</b> {em('diamond', '💎')}\n\n"
        f"{file_line}"
        f"{em('rocket', '🚀')} <b>GET FILE LINK:</b> {safe_link}\n\n"
        f"{em('sparkle', '✨')} Open the link, complete steps, and start the bot to receive the file."
    )

    plain_lines = [
        "👑 NEW FILE AVAILABLE! 💎",
        "",
    ]
    if file_name:
        plain_lines.append(f"FILE: {file_name}")
    plain_lines.extend([
        f"🚀 GET FILE LINK: {share_link}",
        "",
        "✨ Open the link, complete steps, and start the bot to receive the file.",
    ])
    plain_text = "\n".join(plain_lines)

    try:
        await bot.send_message(
            chat_id=channel_id,
            text=html_text,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
        return True, None
    except Exception as html_exc:
        logging.warning("HTML channel post failed (%s), retrying plain text...", html_exc)
        try:
            await bot.send_message(
                chat_id=channel_id,
                text=plain_text,
                parse_mode=None,
                disable_web_page_preview=True,
            )
            return True, None
        except Exception as plain_exc:
            err_msg = str(plain_exc)
            logging.error("Failed to post link to channel %s: %s", channel_id, err_msg)
            return False, err_msg


@dp.message(CommandStart())
async def start_handler(message: types.Message, command: CommandObject):
    payload = command.args
    logging.info(
        "Start command -> user_id=%s username=%s payload=%r full_text=%r",
        message.from_user.id,
        message.from_user.username,
        payload,
        message.text,
    )

    # File deep-link flow: always show Join + Verify prompt first when enabled
    if payload and payload.startswith("file_"):
        if ALWAYS_SHOW_JOIN_PROMPT_FIRST:
            await send_force_join_prompt(chat_id=message.chat.id, payload=payload)
            return

        joined = await is_user_joined(message.from_user.id)
        if not joined:
            await send_force_join_prompt(chat_id=message.chat.id, payload=payload)
            return

        await deliver_file_by_payload(chat_id=message.chat.id, payload=payload)
        return

    # Direct /start without short-link payload: show user's DP (or logo) + Hinglish & Bengali text
    safe_name = html.escape(message.from_user.first_name or "User")
    welcome_caption = (
        f"{em('crown', '👑')} <b>HELLO {safe_name}!</b> {em('sparkle', '✨')}\n\n"
        f"{em('diamond', '💎')} <b>HINGLISH:</b>\n"
        "Is bot me aapka swagat hai! Direct /start karne se koi file nahi milegi. "
        "File pane ke liye hamare channel ke short link par click karein aur steps complete karein.\n\n"
        f"{em('fire', '🔥')} <b>BENGALI:</b>\n"
        "Amader bot e apnake shagotom! Ekhane sorasori start dile kono file pawa jabe na. "
        "File pete amader channel e dewa short link e click korun ebong step gulo somponno korun."
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💎 Join Channel ✨", url=MAIN_CHANNEL_LINK)]
        ]
    )

    photo_input, temp_file = await get_user_dp_or_logo(message.from_user.id)
    try:
        await message.answer_photo(
            photo=photo_input,
            caption=welcome_caption,
            reply_markup=keyboard,
            parse_mode="HTML",
        )
    finally:
        if temp_file and os.path.exists(temp_file):
            try:
                os.remove(temp_file)
            except Exception:
                pass


@dp.callback_query(F.data.startswith("verify:"))
async def verify_callback_handler(callback: types.CallbackQuery):
    payload = callback.data.split(":", 1)[1]
    joined = await is_user_joined(callback.from_user.id)

    if not joined:
        await callback.answer(
            "💎 Channel join korun! Pehle channel join karein, phir Verify dabayein.",
            show_alert=True,
        )
        return

    await callback.answer("👑 Verified! Sending your file...", show_alert=False)
    try:
        await callback.message.delete()
    except Exception:
        pass

    if payload.startswith("file_"):
        await deliver_file_by_payload(chat_id=callback.message.chat.id, payload=payload)


@dp.message(F.from_user.id == ADMIN_ID, F.content_type.in_({"document", "video", "audio", "photo"}))
async def handle_admin_file(message: types.Message):
    clean_username = BOT_USERNAME.lstrip("@")
    copied_msg = await message.copy_to(chat_id=DB_CHANNEL_ID)
    deep_link = f"https://t.me/{clean_username}?start=file_{copied_msg.message_id}"

    short_link = await shorten_with_earnlinks(deep_link)
    final_share_link = short_link if short_link else deep_link

    uploaded_file_name = message.document.file_name if message.document else None
    target_channel_id = SHARE_CHANNEL_ID if SHARE_CHANNEL_ID else DB_CHANNEL_ID

    channel_posted = False
    channel_err = None
    if target_channel_id:
        channel_posted, channel_err = await post_link_to_channel(
            channel_id=target_channel_id,
            share_link=final_share_link,
            file_name=uploaded_file_name,
        )

    if short_link:
        status_line = f"{em('bolt', '⚡')} Short Link (EarnLinks API): Ready"
    else:
        status_line = "⚠️ Short Link (EarnLinks API): Unavailable (using direct bot link)"

    if channel_posted:
        post_status = f"{em('diamond', '💎')} Sent to channel: Yes"
    elif channel_err:
        post_status = f"⚠️ Sent to channel: No ({html.escape(channel_err[:100])})"
    else:
        post_status = "⚠️ Sent to channel: No"

    response_text = (
        f"{em('crown', '👑')} <b>FILE SAVED SUCCESSFULLY!</b> {em('sparkle', '✨')}\n\n"
        f"{status_line}\n"
        f"{post_status}\n\n"
        f"{em('rocket', '🚀')} <b>SHARE LINK:</b>\n<code>{html.escape(final_share_link)}</code>\n\n"
        f"🔗 <b>DIRECT BOT LINK:</b>\n<code>{html.escape(deep_link)}</code>"
    )
    await message.reply(response_text, parse_mode="HTML")


async def health_check(request: web.Request) -> web.Response:
    return web.Response(text="OK", status=200)


async def start_web_server() -> None:
    app = web.Application()
    app.router.add_get("/", health_check)
    app.router.add_get("/health", health_check)

    runner = web.AppRunner(app)
    await runner.setup()

    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, host="0.0.0.0", port=port)
    await site.start()
    logging.info("HTTP health server listening on 0.0.0.0:%s", port)


async def main():
    logging.info("Bot started polling...")
    await asyncio.gather(
        start_web_server(),
        dp.start_polling(bot),
    )


if __name__ == "__main__":
    asyncio.run(main())
