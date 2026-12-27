"""
quick_add.py  -  ADD A CHANNEL IN ONE GO:  source -> target -> save   (plugs into pro_commands.py)

    /add                                step by step: the source channel, then the target channel
    /add <source> <target> [name]       straight to the check screen
    the "➕ Add Channel" button          the same

For each step forward any post of the channel, or send its @username / link / ID. The name, season and mode are
filled in automatically (from the channel name and its latest posts) and can be changed before saving.
"""
import asyncio
import html
import re
import time
import unicodedata

from pyrogram import filters

import fancy
import pro_commands as pc
import ui
from database import db
from ui import board, bq, btn, short
from worker import worker

DRAFTS = {}                          # owner id -> what has been collected so far
DRAFT_TTL = 1800
_TURN = {}                           # owner id -> lock: answers that arrive together are read one after the other
MODES =("rename_only", "leech_rename", "leech_only")
MODE_TEXT = {"rename_only": "rename & upload", "leech_rename": "leech → rename → upload", "leech_only": "leech & upload"}
_HELPERS = {}                        # "join" / "resolve": handed over by commands.py


def configure(join, resolve):
    """join(text) -> (chat_id, title, status): the 2nd ID joins a source. resolve(text) -> chat_id for a target."""
    _HELPERS.update(join=join, resolve=resolve)


def esc(value) -> str:
    return html.escape(str(value), quote=False)


# =============================================================================
# FILLING IN THE DETAILS
# =============================================================================
_UNSTYLE = str.maketrans({small: plain for plain, small in fancy.SMALL_CAPS.items() if small != plain})
_FILLER = re.compile(r"(?i)\bin\s+(?=(?:hindi|english|tamil|telugu)\b)|\ball\s+(?=(?:episodes?|seasons?)\b)")
_NOISE = re.compile(
    r"(?i)(?<![a-z0-9])(?:(?:dual|multi)[\s._-]*audio|web[\s._-]*(?:dl|rip)|season[\s._-]*\d{1,2}|s\d{1,2}(?:[\s._-]*e\d{1,4})?|"
    r"(?:episode|ep|e)[\s._-]*\d{1,4}(?:v\d)?|hindi|english|tamil|telugu|japanese|dubbed|dub|subbed|sub|esubs?|official|"
    r"uncensored|anime|channel|uploads?|episodes?|series|latest|complete|batch|ongoing|hd|fhd|uhd|4k|"
    r"(?:2160|1440|1080|720|540|480|360)p|x26[45]|h\.?26[45]|hevc|10[\s-]*bit|bluray)(?![a-z0-9])"
)
_SEASON = re.compile(r"(?i)(?:\bseason[\s._-]*|(?<![a-z0-9])s)0*([1-9]\d?)(?=[\s._-]*e\d|(?![a-z0-9]))")


def _plain_text(text: str) -> str:
    """Fancy fonts and small caps -> normal letters."""
    return unicodedata.normalize("NFKC", str(text or "")).translate(_UNSTYLE)


def clean_title(raw: str) -> str:
    """'Solo Leveling S2 [Hindi Dubbed] | @Uploads' -> 'Solo Leveling' ('' when nothing useful is left)."""
    text = _plain_text(raw).strip().split("\n")[0]
    text = re.sub(r"(?i)https?://\S+|t\.me/\S+|@\w+", " ", text)
    text = re.sub(r"(?i)\.(mkv|mp4|avi|zip)\b", " ", text)
    text = re.sub(r"[\[\(\{【《<][^\]\)\}】》>]*[\]\)\}】》>]", " ", text)
    parts = []
    for part in re.split(r"[|•~»➤·]|\s[-–—]\s", text):
        if " " not in part.strip():                          # a file name written with dots / underscores
            part = part.replace(".", " ").replace("_", " ")
        part = _NOISE.sub(" ", _FILLER.sub(" ", part.replace("_", " ")))
        part = "".join(c if c.isalnum() or c in " '!?:&.,+-" else " " for c in part)
        part = " ".join(part.split()).strip(" -.,:&+")
        if any(c.isalpha() for c in part):
            parts.append(part)
    best = max(parts, key=len, default="")
    if best.isupper() or best.islower():
        best = best.title()
    return best[:80]


def season_of(text: str):
    """'S02' from 'Season 2' / 'S2' / 'S02E05', None when the text says nothing."""
    found = _SEASON.search(_plain_text(text))
    return f"S{int(found.group(1)):02d}" if found else None


def guess_details(source_title: str, posts: list, media: int, links: int) -> dict:
    """posts = file names / texts of the latest posts, newest first."""
    title = clean_title(source_title)
    if not title:
        title = next((t for t in (clean_title(p) for p in posts) if t), "")
    season = next((s for s in (season_of(p) for p in posts) if s), None) or season_of(source_title) or "S01"
    mode = "rename_only"
    if links > media:                                        # the source posts links, so they must be leeched
        mode = "leech_rename" if db.get_rename_list() else "leech_only"
    return {"title": title or source_title.strip()[:80] or "New Anime", "season": season, "mode": mode}


async def scan_source(chat_id: int, limit: int = 20):
    """The latest posts of the source -> (names, number of video files, number of link posts)."""
    posts, counts = [], [0, 0]

    async def read():
        async for msg in worker.user_app.get_chat_history(chat_id, limit=limit):
            file = getattr(msg, "video", None) or getattr(msg, "document", None)
            text = str(getattr(msg, "caption", None) or getattr(msg, "text", None) or "")
            if file:
                counts[0] += 1
                posts.append(f"{getattr(file, 'file_name', '') or ''} {text}".strip())
            elif "magnet:" in text or re.search(r"https?://(?!t\.me)\S+", text):
                counts[1] += 1
                posts.append(text)

    try:
        await asyncio.wait_for(read(), 20)
    except Exception as e:
        print(f"[Quick Add] Could not read the latest posts of {chat_id}: {e}")
    return posts, counts[0], counts[1]


async def can_post(target_id: int) -> bool:
    """Is the bot an admin that may post in the target?"""
    try:
        member = await worker.bot_app.get_chat_member(target_id, "me")
    except Exception:
        return False
    status = str(getattr(member, "status", "")).upper()
    if "OWNER" in status or "CREATOR" in status:
        return True
    rights = getattr(member, "privileges", None)
    return "ADMINISTRATOR" in status and getattr(rights, "can_post_messages", None) is not False


def forwarded_chat(message):
    """(chat id, title, username) of the channel a forwarded post came from, or None."""
    chat = getattr(message, "forward_from_chat", None)
    if chat is None:
        origin = getattr(message, "forward_origin", None)
        chat = getattr(origin, "chat", None) or getattr(origin, "sender_chat", None)
    if chat is None:
        return None
    return chat.id, getattr(chat, "title", None) or str(chat.id), getattr(chat, "username", None)


# =============================================================================
# SCREENS
# =============================================================================
PROMPT = {
    "qa_source": ("➕ <b>Add channel - step 1 of 2</b>\n"
                  "📥 Which channel do the <b>episodes come from</b> (source)?\n"
                  "• forward any post from it, or\n"
                  "• send its @username / link / ID\n"
                  "<i>Private channel: send its invite link (t.me/+…).</i>"),
    "qa_target": ("📤 <b>Step 2 of 2</b>\n"
                  "Which channel should the bot <b>upload to</b> (target)?\n"
                  "• forward any post from it, or\n"
                  "• send its @username / ID\n"
                  "<i>Make the bot an admin there first.</i>"),
    "qa_name": "✏️ Send the <b>name</b> of this anime (used in file names and posts).",
    "qa_season": "🔢 Send the <b>season</b>, e.g. <code>S02</code> or <code>2</code>.",
}


def _cancel_markup(step: str):
    if step in ("qa_name", "qa_season"):
        return board([btn("🔙 Back", "qa:back", "blue", 1)])
    return board([btn("❌ Cancel", "qa:cancel", "red", 1)])


async def ask(client, target, uid: int, step: str, note: str = ""):
    """Shows the question of one step and waits for the answer."""
    text = [bq(PROMPT[step] + (f"\n\n{note}" if note else ""))]
    pc.PENDING[uid] = {"kind": step, "key": None, "field": None, "cmd": None, "back": "p:home",
                       "ts": time.time(), "msg": None}
    shown = await ui.show(client, target, ("addch", text, _cancel_markup(step)))
    if shown is not None:
        pc._remember(shown, "x:prompt")


def confirm_panel(draft: dict):
    mode = draft["mode"]
    notes = []
    if db.get_anime(draft["source_id"]):
        notes.append("⚠️ This source is already added: saving updates it.")
    if not draft["bot_ok"]:
        notes.append("⚠️ The bot is <b>not an admin</b> in the target yet: add it, then tap Check Again.")
    if mode != "leech_only" and not db.get_rename_list():
        notes.append("⚠️ No rename bot yet: add one in ⚡ Leech & Rename.")
    if mode != "rename_only" and not db.get_leech_list():
        notes.append("⚠️ No leech group yet: add one in ⚡ Leech & Rename.")
    text = [
        bq(f"╭ 📥 <b>From:</b> {esc(short(draft['source_title'], 30))}\n"
           f"├ 📤 <b>To:</b> {esc(short(draft['target_title'], 30))} {'✅' if draft['bot_ok'] else '❌'}\n"
           f"├ 🎬 <b>Name:</b> <code>{esc(draft['title'])}</code>\n"
           f"├ 🔢 <b>Season:</b> <code>{esc(draft['season'])}</code>\n"
           f"╰ ⚙️ <b>Mode:</b> {MODE_TEXT[mode]}"),
    ]
    if notes:
        text.append(bq("\n".join(notes)))
    rows = [
        [btn("✅ Save Channel", "qa:save", "green", 1)],
        [btn("✏️ Name", "qa:name", "blue"), btn("🔢 Season", "qa:season", "blue")],
        [btn("⚙️ Change Mode", "qa:mode", "blue"), btn("❌ Cancel", "qa:cancel", "red")],
    ]
    if not draft["bot_ok"]:
        rows.insert(1, [btn("🔁 Check Again", "qa:check", "red", 1)])
    return "addch", text, board(*rows)


def done_panel(key: int):
    info = db.get_anime(key)
    text = [
        bq("✅ <b>Channel added!</b>\nNew episodes of the source now go to the target automatically."),
        bq(f"╭ 🎬 <b>Name:</b> <code>{esc(info['title'])}</code> <code>{esc(info['season'])}</code>\n"
           f"╰ ⚙️ <b>Mode:</b> {MODE_TEXT.get(info['mode'], esc(info['mode']))}"),
        bq("Optional: give it a picture for the main channel post and a thumbnail."),
    ]
    markup = board(
        [btn("🖼 Post Picture", f"i:pic:{key}", "blue"), btn("🎴 Thumbnail", f"i:thumb:{key}", "blue")],
        [btn("➕ Add Another", "qa:start", "green"), btn("⚙️ This Anime", f"p:anime:{key}", "blue")],
        [btn("🏠 Home", "p:home", "blue", 1)],
    )
    return "anime", text, markup


async def show_confirm(client, target, uid: int, draft: dict):
    pc.PENDING.pop(uid, None)
    if "title" not in draft:
        old = db.get_anime(draft["source_id"]) or {}
        posts, media, links = await scan_source(draft["source_id"])
        guess = guess_details(draft["source_title"], posts, media, links)
        draft["title"] = draft.pop("wanted_title", "") or old.get("title") or guess["title"]
        draft["season"] = old.get("season") or guess["season"]
        draft["mode"] = old.get("mode") or guess["mode"]
    if DRAFTS.get(uid) is draft:                              # not cancelled while we were reading the source
        await ui.show(client, target, confirm_panel(draft))


# =============================================================================
# THE TWO CHANNELS
# =============================================================================
async def _delete_quietly(message):
    try:
        await message.delete()
    except Exception:
        pass


async def take_source(message, draft: dict, ref: str) -> bool:
    wait = await ui.reply(message, bq("⏳ <b>The 2nd ID is opening the source channel...</b>"))
    try:
        source_id, title, _status = await _HELPERS["join"](ref)
    except Exception as e:                      # the message of this error is already formatted for Telegram
        await _delete_quietly(wait)
        await ui.reply(message, bq(f"❌ <b>Source:</b> {e}\n<i>Private channel: send its invite link (t.me/+…).</i>"))
        return False
    await _delete_quietly(wait)
    draft.update(source_id=int(source_id), source_title=str(title or source_id))
    return True


async def take_target(message, draft: dict, ref: str, title: str = "") -> bool:
    if "t.me/+" in ref or "joinchat/" in ref:
        await ui.reply(message, bq("❌ A bot cannot open invite links. <b>Forward a post</b> from the target channel, "
                                   "or send its ID / @username."))
        return False
    try:
        target_id = int(await _HELPERS["resolve"](ref))
    except Exception as e:
        await ui.reply(message, bq(f"❌ <b>Target:</b> <code>{esc(e)}</code>\n"
                                   "Make the bot an admin there, then forward a post from it."))
        return False
    if target_id == draft.get("source_id"):
        await ui.reply(message, bq("❌ Source and target are the same channel. Send the <b>target</b> channel."))
        return False
    if not title:
        try:
            title = (await worker.bot_app.get_chat(target_id)).title
        except Exception:
            title = str(target_id)
    draft.update(target_id=target_id, target_title=str(title or target_id), bot_ok=await can_post(target_id))
    return True


def _ref(message):
    """What the owner sent for a channel: (text the helpers understand, title if known)."""
    forwarded = forwarded_chat(message)
    if forwarded:
        chat_id, title, username = forwarded
        return (f"@{username}" if username else str(chat_id)), title
    words = str(getattr(message, "text", None) or getattr(message, "caption", None) or "").split()
    return (words[0] if words else ""), ""


async def on_input(client, message, uid: int, step: str):
    draft = DRAFTS.get(uid)
    if draft is None:
        pc.PENDING.pop(uid, None)
        return await ui.reply(message, bq("⌛ <b>Timed out.</b> Tap ➕ Add Channel again."))
    draft["ts"] = time.time()
    text = " ".join(str(getattr(message, "text", None) or "").split())
    if step == "qa_name":
        if not text:
            return await ui.reply(message, bq("✏️ Send the name as text."))
        draft["title"] = text[:80]
        return await show_confirm(client, message, uid, draft)
    if step == "qa_season":
        found = re.fullmatch(r"(?i)(?:season|s)?\s*0*([1-9]\d?)", text)
        if not found:
            return await ui.reply(message, bq("❌ Send it like <code>S02</code> or <code>2</code>."))
        draft["season"] = f"S{int(found.group(1)):02d}"
        return await show_confirm(client, message, uid, draft)

    ref, title = _ref(message)
    if not ref:
        return await ui.reply(message, bq("📨 Forward a post from the channel, or send its @username / link / ID."))
    if step == "qa_source":
        if not await take_source(message, draft, ref):
            return None                                       # still waiting for the source
        if "target_id" not in draft and DRAFTS.get(uid) is draft:
            return await ask(client, message, uid, "qa_target",
                             f"✅ Source: <b>{esc(short(draft['source_title'], 30))}</b>")
    elif not await take_target(message, draft, ref, title):
        return None                                           # still waiting for the target
    if DRAFTS.get(uid) is draft:                              # Cancel may have been tapped meanwhile
        return await show_confirm(client, message, uid, draft)


# =============================================================================
# BUTTONS AND COMMAND
# =============================================================================
async def route(client, query, parts):
    """qa:<start|cancel|back|name|season|mode|check|save>  ->  toast ('' = silent), None = not ours."""
    op = parts[0] if parts else ""
    uid = pc._uid(query)
    if op == "start":
        DRAFTS[uid] = {"ts": time.time()}
        await ask(client, query, uid, "qa_source")
        return ""
    if op == "cancel":
        DRAFTS.pop(uid, None)
        pc.PENDING.pop(uid, None)
        await pc._render(client, query, "p:home")
        return "Cancelled"
    draft = DRAFTS.get(uid)
    if op == "save" and draft and draft.get("saved"):
        return "✅ Already saved"                                # a double tap
    if not draft or "mode" not in draft or time.time() - draft["ts"] > DRAFT_TTL:
        await pc._render(client, query, "p:home")
        return "⌛ That screen has expired. Tap ➕ Add Channel again."
    draft["ts"] = time.time()
    if op in ("name", "season"):
        await ask(client, query, uid, f"qa_{op}")
        return ""
    if op == "save":
        await db.add_anime(draft["source_id"], draft["target_id"], draft["season"], draft["mode"], draft["title"])
        DRAFTS[uid] = {"saved": True, "ts": time.time()}
        pc.PENDING.pop(uid, None)
        await ui.show(client, query, done_panel(draft["source_id"]))
        return "✅ Channel added"
    toast = ""
    if op == "mode":
        draft["mode"] = pc._cycle(MODES, draft["mode"])
        toast = f"⚙️ Mode: {MODE_TEXT[draft['mode']]}"
    elif op == "check":
        draft["bot_ok"] = await can_post(draft["target_id"])
        toast = "✅ The bot can post there" if draft["bot_ok"] else "!⚠️ The bot is still not an admin there"
    elif op != "back":
        return None
    await show_confirm(client, query, uid, draft)
    return toast


async def add_cmd(client, message):
    """/add  |  /add <source> <target> [name]"""
    uid = pc._uid(message)
    pc.PENDING.pop(uid, None)
    words = str(message.text or "").split(maxsplit=3)
    draft = DRAFTS[uid] = {"ts": time.time()}
    if len(words) < 2:
        return await ask(client, message, uid, "qa_source")
    if not await take_source(message, draft, words[1]):
        return await ask(client, message, uid, "qa_source")
    if len(words) < 3:
        return await ask(client, message, uid, "qa_target", f"✅ Source: <b>{esc(short(draft['source_title'], 30))}</b>")
    if len(words) > 3:
        draft["wanted_title"] = " ".join(words[3].split())[:80]
    if not await take_target(message, draft, words[2]):
        return await ask(client, message, uid, "qa_target")
    return await show_confirm(client, message, uid, draft)


def _waiting(uid: int):
    """The open question of the add flow, or None."""
    pending = pc.PENDING.get(uid)
    return pending if pending and str(pending.get("kind", "")).startswith("qa_") else None


async def _answer(client, message, uid: int):
    pending = _waiting(uid)
    if not pending:
        return                                                # answered in the meantime
    if time.time() - pending["ts"] > pc.PENDING_TTL:
        pc.PENDING.pop(uid, None)
        return await ui.reply(message, bq("⌛ <b>Timed out.</b> Tap ➕ Add Channel again."))
    draft, album = DRAFTS.get(uid), getattr(message, "media_group_id", None)
    if draft and album:
        if draft.get("album") == album:
            return                                            # another part of a post that was already read
        draft["album"] = album
    pending["ts"] = time.time()
    try:
        await on_input(client, message, uid, pending["kind"])
    except Exception as e:
        print(f"[Quick Add Error] {e}")
        await ui.reply(message, bq(f"❌ <b>Error:</b> <code>{esc(e)}</code>\nSend it again, or tap Cancel."))


def install(bot_app, owner_filter):
    bot_app.on_message(filters.command("add") & filters.private & owner_filter)(add_cmd)

    # group -2: before the other "waiting for your message" handlers, so a forwarded video is not taken by them
    @bot_app.on_message(filters.private & owner_filter, group=-2)
    async def quick_add_input(client, message):
        uid = pc._uid(message)
        if not _waiting(uid):
            return
        if str(getattr(message, "text", None) or "").startswith("/") and not forwarded_chat(message):
            return                                            # commands keep working
        async with _TURN.setdefault(uid, asyncio.Lock()):     # an album or two quick messages arrive together
            await _answer(client, message, uid)
        message.stop_propagation()


pc.ROUTES["qa"] = route
