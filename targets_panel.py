"""
targets_panel.py  -  LEECH GROUPS & RENAME BOTS, one settings page for each   (plugs into pro_commands.py)

    p:leech              the list of groups and bots
    p:lg:<id>            one leech group               p:rb:<id>    one rename bot
    lr:<l|r>:<id>:<op>   the buttons on those pages

Each one has its own command, its own picture (thumbnail) and its own way of receiving that picture, plus
name, order (leech groups are tried top to bottom), on/off and delete. The same things work as commands:

    /leech_cmd <n> <command> [flag]            /rename_cmd <n> <DIRECT or command>
    /leech_pic <n>   (reply to a photo)        /rename_pic <n>   (reply to a photo)        add "off" to remove
"""
import html

from pyrogram import filters
from pyrogram.enums import ParseMode

import pro_commands as pc
import ui
from config import Config
from database import db
from rename_flow import OUTPUT_DOCUMENT, OUTPUT_VIDEO
from ui import board, bq, btn, grid, home_row, radio_btn, short, toggle_btn
from worker import DIRECT_WORDS, worker

PAGE = {"l": "lg", "r": "rb"}
WORD = {"l": "leech group", "r": "rename bot"}
ICON = {"l": "⚡", "r": "🤖"}
MODE_BUTTON = {"photo": "Photo only", "reply": "Photo + command", "off": "Off"}
MAX_BUTTONS = 40                    # per list (Telegram allows 100 buttons on one message)


def esc(value) -> str:
    return html.escape(str(value), quote=False)


# =============================================================================
# TEXT PIECES
# =============================================================================
def entry_title(kind: str, item: dict) -> str:
    if item.get("name"):
        return item["name"]
    return item.get("username", "") if kind == "r" else str(item.get("group_id", ""))


def command_text(kind: str, item: dict) -> str:
    if kind == "l":
        return " ".join(x for x in (item.get("command", ""), item.get("flag", "")) if x)
    return item.get("command", "DIRECT")


def enabled(item: dict) -> bool:
    return item.get("enabled", True)


def mark(item: dict) -> str:
    if not enabled(item):
        return "⏸"
    return "🖼" if item.get("pic_msg_id") else "⚙️"


def line(kind: str, number: int, item: dict) -> str:
    pic = " 🖼" if item.get("pic_msg_id") else ""
    state = "" if enabled(item) else " (off)"
    if kind == "l":
        name = f" <i>{esc(short(item['name'], 16))}</i>" if item.get("name") else ""
        return f"• <b>L{number}</b>{pic} <code>{esc(short(command_text(kind, item), 24))}</code>{name}{state}"
    return (f"• <b>R{number}</b>{pic} <code>{esc(short(item.get('username', ''), 22))}</code> "
            f"<code>{esc(short(command_text(kind, item), 10))}</code>{state}")


def how_text(kind: str, item: dict) -> str:
    """How the picture reaches this group / bot, in one line."""
    mode = db.pic_mode(item, kind)
    if mode == "off":
        return "off - no picture is sent"
    place = worker.picture_place(item, kind)
    target = "the group" if isinstance(place, int) else f"<code>{esc(place)}</code>"
    if mode == "reply":
        return f"photo, then <code>{esc(worker.picture_command(item, kind))}</code> → {target}"
    return f"photo → {target}"


# =============================================================================
# THE LIST PANEL  (Leech & Rename)
# =============================================================================
def p_leech():
    groups, bots = db.get_leech_list(), db.get_rename_list()
    out_mode = db.get_rename_output()
    room = 12                                                   # list lines that fit a photo caption
    shown_g = min(len(groups), max(room - len(bots), room // 2))
    shown_b = min(len(bots), room - shown_g)

    def block(kind, items, shown, head, empty):
        lines = [line(kind, i, it) for i, it in enumerate(items[:shown], 1)]
        if len(items) > shown:
            lines.append(f"… and {len(items) - shown} more (see the buttons)")
        return bq(head + "\n" + ("\n".join(lines) if lines else empty))

    text = [
        # first on purpose: if the text ever has to be shortened, whole blocks are dropped from the END
        bq(f"🎬 <b>Output type:</b> <code>{esc(out_mode)}</code> - when a Rename / Leech bot asks "
           "<i>Document or Video?</i> the 2nd ID taps this one"),
        block("l", groups, shown_g, "⚡ <b>Leech groups</b> (tried top to bottom)", "none yet - tap ➕ Leech Group"),
        block("r", bots, shown_b, "🤖 <b>Rename bots</b> (work in parallel)", "none yet - tap ➕ Rename Bot"),
    ]

    def open_buttons(kind, items):
        return [btn(f"{mark(it)} {kind.upper()}{i}", f"p:{PAGE[kind]}:{db.target_id(it)}",
                    "blue" if enabled(it) else "red", 4)
                for i, it in enumerate(items[:MAX_BUTTONS], 1)]

    markup = board(
        *grid(open_buttons("l", groups), 4),
        *grid(open_buttons("r", bots), 4),
        [btn("➕ Leech Group", "i:cmd:add_leech", "green"), btn("➕ Rename Bot", "i:cmd:add_rename", "green")],
        [radio_btn("🎬 Video", out_mode == OUTPUT_VIDEO, f"c:outmode:{OUTPUT_VIDEO}"),
         radio_btn("📄 Document", out_mode == OUTPUT_DOCUMENT, f"c:outmode:{OUTPUT_DOCUMENT}")],
        home_row(),
    )
    return "leech", text, markup


# =============================================================================
# ONE GROUP / ONE BOT
# =============================================================================
def target_page(kind: str, tid: str = ""):
    index, item = db.get_target(kind, tid)
    if item is None:
        return p_leech()
    total = len(db.get_targets(kind))
    number = index + 1
    mode = db.pic_mode(item, kind)
    has_pic = bool(item.get("pic_msg_id"))
    who = (f"👥 <b>Group:</b> <code>{item['group_id']}</code>" if kind == "l"
           else f"🤖 <b>Bot:</b> <code>{esc(item['username'])}</code>")
    order = f"{number} of {total}" + (" (tried top to bottom)" if kind == "l" else "")
    text = [
        bq(f"{ICON[kind]} <b>{kind.upper()}{number} • {esc(short(entry_title(kind, item), 30))}</b>"),
        bq(f"╭ {who}\n"
           f"├ 💬 <b>Command:</b> <code>{esc(command_text(kind, item))}</code>\n"
           f"├ 🖼 <b>Picture:</b> {'saved ✅' if has_pic else 'not set'}\n"
           f"├ 📮 <b>Method:</b> {how_text(kind, item)}\n"
           f"├ 🔢 <b>Order:</b> {order}\n"
           f"╰ ⏯ <b>Status:</b> {'ON ✅' if enabled(item) else 'OFF ⏸ (skipped)'}"),
        bq("🎴 An anime's own poster (/set_thumb) is used first. This picture is used for the others."),
    ]

    def b(label, op, color="blue", cols=2):
        return btn(label, f"lr:{kind}:{tid}:{op}", color, cols)

    command_row = [b("⌨️ Pic Command", "piccmd")]
    if kind == "l":
        place = worker.picture_place(item, kind)
        command_row.append(b(f"🎯 To: {'Group' if isinstance(place, int) else 'Bot DM'}", "to"))
    send_row = [b("🚀 Send Now", "send", "green", 2) if has_pic else b("🚀 Send Picture Now", "send", "green", 1)]
    if has_pic:
        send_row.append(b("👁 View Pic", "view"))

    markup = board(
        [b("✏️ Command", "cmd"), b("🏷 Name", "name")],
        [b("🖼 Set Picture", "pic", "green"), b("🗑 Remove Pic", "picdel", "red")] if has_pic
        else [b("🖼 Set Picture", "pic", "green", 1)],
        [b(f"📮 Method: {MODE_BUTTON[mode]}", "mode", "red" if mode == "off" else "green", 1)],
        command_row,
        send_row,
        [b("⬆️ Move Up", "up"), b("⬇️ Move Down", "down")],
        [toggle_btn("⏯ Enabled", enabled(item), f"lr:{kind}:{tid}:on"), b("🗑 Delete", "del", "red")],
        home_row("p:leech"),
    )
    return "leech", text, markup


def open_button(kind: str, tid: str):
    return board([btn("⚙️ Open Settings", f"p:{PAGE[kind]}:{tid}", "green", 1)])


def listing(kind: str):
    """(text, keyboard) for /leech_list and /rename_list."""
    items = db.get_targets(kind)
    add = "add_leech" if kind == "l" else "add_rename"
    if not items:
        text = bq(f"📭 <b>No {WORD[kind]} yet.</b> Use <code>/{add}</code> or the Leech & Rename panel.")
        return text, board([btn("⚡ Leech & Rename", "p:leech", "green", 1)])
    head = "Leech groups (tried top to bottom)" if kind == "l" else "Rename bots (work in parallel)"
    cmd = "leech" if kind == "l" else "rename"
    output = (bq(f"🎬 <b>Output button:</b> <code>{esc(db.get_rename_output())}</code> "
                 "(Document / Video - change: <code>/rename_mode</code>)") if kind == "r" else "")
    text = "\n".join(part for part in [
        bq(f"{ICON[kind]} <b>{head}: {len(items)}</b>"),
        bq("\n".join(line(kind, i, it) for i, it in enumerate(items, 1))),
        output,
        bq(f"Tap a number to set its command and picture.\n"
           f"Commands: <code>/{cmd}_cmd</code> <code>/{cmd}_pic</code> <code>/del_{cmd}</code>"),
    ] if part)
    buttons = [btn(f"{mark(it)} {kind.upper()}{i}", f"p:{PAGE[kind]}:{db.target_id(it)}", "blue", 4)
               for i, it in enumerate(items[:MAX_BUTTONS], 1)]
    return text, board(*grid(buttons, 4), [btn("⚡ Leech & Rename", "p:leech", "green", 1)])


# =============================================================================
# CHANGES
# =============================================================================
GONE = bq("⚠️ That entry was removed.")


def _key(p: dict):
    kind, _, tid = str(p.get("key", "")).partition(":")
    return kind, tid


async def apply_command(p: dict, raw: str):
    kind, tid = _key(p)
    _, item = db.get_target(kind, tid)
    if item is None:
        return True, GONE
    value = (raw or "").strip()
    if kind == "l":
        words = value.split()
        if not words or not words[0].startswith("/"):
            return False, bq("❌ A leech command starts with <code>/</code>, e.g. <code>/leech@YourBot -n</code>")
        await db.update_target(kind, tid, command=words[0], flag=" ".join(words[1:]))
    else:
        if value.upper() in DIRECT_WORDS:
            value = value.upper()
        elif not value.startswith("/"):
            return False, bq("❌ Send <code>DIRECT</code> (the bot renames by itself or with buttons) "
                             "or a command like <code>/rename</code>.")
        await db.update_target(kind, tid, command=value)
    worker.reset_thumb_cache()
    return True, bq(f"✅ <b>Command saved:</b> <code>{esc(command_text(kind, item))}</code>")


async def apply_name(p: dict, raw: str):
    kind, tid = _key(p)
    value = (raw or "").strip()
    ok = await db.update_target(kind, tid, name=None if value in ("", "-") else value[:40])
    return True, bq("✅ <b>Name saved.</b>") if ok else GONE


async def apply_pic_command(p: dict, raw: str):
    kind, tid = _key(p)
    value = (raw or "").strip()
    if not value.startswith("/"):
        return False, bq("❌ The picture command starts with <code>/</code>, e.g. <code>/t</code> or <code>/setthumb</code>")
    if not await db.update_target(kind, tid, pic_cmd=value, pic_mode="reply"):
        return True, GONE
    worker.reset_thumb_cache()
    _, item = db.get_target(kind, tid)
    then = "Tap <b>🚀 Send Now</b> to try it." if item.get("pic_msg_id") else "Now tap <b>🖼 Set Picture</b>."
    return True, bq(f"✅ <b>Saved:</b> <code>{esc(value)}</code>\n📮 {how_text(kind, item)}\n{then}")


async def save_picture(client, photo_msg, kind: str, tid: str):
    """Stores a photo (in the DB channel) as the picture of one group / bot. Returns (ok, html)."""
    _, item = db.get_target(kind, tid)
    if item is None:
        return True, GONE
    if not Config.DB_CHANNEL_ID:
        return True, bq("❌ <b>DB_CHANNEL_ID</b> is not set, so pictures cannot be stored.")
    try:
        copied = await client.copy_message(
            chat_id=Config.DB_CHANNEL_ID, from_chat_id=photo_msg.chat.id, message_id=photo_msg.id
        )
    except Exception as e:
        return False, bq(f"❌ Could not save the photo in the DB channel: <code>{esc(e)}</code>\n"
                         "The bot must be an admin there.")
    fields = {"pic_msg_id": int(copied.id), "pic_file_id": photo_msg.photo.file_id}
    if db.pic_mode(item, kind) == "off":                       # a new picture should actually be used
        fields["pic_mode"] = "reply" if kind == "l" else "photo"
    await db.update_target(kind, tid, **fields)
    worker.reset_thumb_cache()
    return True, bq(f"✅ <b>Picture saved for</b> <code>{esc(entry_title(kind, item))}</code>\n"
                    f"📮 {how_text(kind, item)}\n"
                    "Tap <b>🚀 Send Now</b> on its page to try it.")


async def apply_picture_photo(client, message, p: dict):
    kind, tid = _key(p)
    return await save_picture(client, message, kind, tid)


async def _remove_picture(kind: str, tid: str):
    await db.update_target(kind, tid, pic_msg_id=None, pic_file_id=None)
    worker.reset_thumb_cache()


async def _view_picture(client, chat_id: int, kind: str, item: dict):
    caption = f"🖼 Picture of the {WORD[kind]} <code>{esc(entry_title(kind, item))}</code>"
    try:
        await client.send_photo(chat_id, item["pic_file_id"], caption=bq(caption), parse_mode=ParseMode.HTML)
    except Exception:
        await client.copy_message(chat_id=chat_id, from_chat_id=Config.DB_CHANNEL_ID, message_id=item["pic_msg_id"])


# =============================================================================
# BUTTONS
# =============================================================================
INPUT_FOR = {"name": "tname", "piccmd": "tpcmd", "pic": "tpic"}


async def route(client, query, parts):
    """lr:<l|r>:<id>:<op>  ->  toast text ('' = silent), None = not ours."""
    kind, tid, op = (list(parts) + ["", "", ""])[:3]
    if kind not in PAGE:
        return None
    page = f"p:{PAGE[kind]}:{tid}"
    _, item = db.get_target(kind, tid)
    if item is None:
        await pc._render(client, query, "p:leech")
        return "⚠️ That entry was removed"
    if op == "cmd":
        await pc._begin(client, query, "tcmd_l" if kind == "l" else "tcmd_r", key=f"{kind}:{tid}")
        return ""
    if op in INPUT_FOR:
        await pc._begin(client, query, INPUT_FOR[op], key=f"{kind}:{tid}")
        return ""

    toast = ""
    if op == "mode":
        new = pc._cycle(db.PIC_MODES, db.pic_mode(item, kind))
        await db.update_target(kind, tid, pic_mode=new)
        worker.reset_thumb_cache()
        toast = f"📮 Method: {MODE_BUTTON[new]}"
    elif op == "to" and kind == "l":
        if not worker.leech_bot_of(item):
            return "!The leech command has no @bot, so the picture can only go to the group. Tap Command, e.g. /leech@YourBot"
        new = "bot" if isinstance(worker.picture_place(item, kind), int) else "group"
        await db.update_target(kind, tid, pic_to=new)
        worker.reset_thumb_cache()
        toast = "🎯 The picture goes to the " + ("bot's DM" if new == "bot" else "group")
    elif op == "picdel":
        await _remove_picture(kind, tid)
        toast = "🗑 Picture removed"
    elif op == "view":
        if not item.get("pic_msg_id"):
            return "⚠️ No picture saved"
        await _view_picture(client, query.message.chat.id, kind, item)
        return ""
    elif op == "send":
        if worker.user_app is None:
            return "!❌ The 2nd ID (userbot) is not connected"
        ok, why = await worker.prepare_picture(item, kind, force=True)
        if ok is None:
            return "!Nothing to send: set a picture first (🖼 Set Picture) and keep the method on"
        return "!✅ Picture sent. Check that the bot saved it." if ok else f"!❌ {why}"[:190]
    elif op in ("up", "down"):
        moved = await db.move_target(kind, tid, -1 if op == "up" else 1)
        toast = "↕️ Moved" if moved else "It is already at the " + ("top" if op == "up" else "bottom")
    elif op == "on":
        now_on = not enabled(item)
        await db.update_target(kind, tid, enabled=None if now_on else False)
        toast = "✅ Switched on" if now_on else "⏸ Switched off: it will be skipped"
    elif op == "del":
        hint = pc._confirm(pc._uid(query), f"lr:{kind}:{tid}")
        if hint:
            return hint
        await db.del_target(kind, tid)
        await pc._render(client, query, "p:leech")
        return "🗑 Removed"
    else:
        return None
    await pc._render(client, query, page)
    return toast


# =============================================================================
# COMMANDS
# =============================================================================
def number_to_id(kind: str, text: str):
    digits = str(text).strip().lstrip("#").upper().lstrip("LR")
    items = db.get_targets(kind)
    if not digits.isdigit() or not 1 <= int(digits) <= len(items):
        return None
    return db.target_id(items[int(digits) - 1])


def _words(message, maxsplit: int = -1) -> list:
    return (message.text or message.caption or "").split(maxsplit=maxsplit)


async def command_cmd(client, message, kind: str):
    name = "leech_cmd" if kind == "l" else "rename_cmd"
    example = "/leech_cmd 1 /leech@YourBot -n" if kind == "l" else "/rename_cmd 1 DIRECT"
    parts = _words(message, maxsplit=2)
    if len(parts) < 3:
        text, markup = listing(kind)
        return await ui.reply(message, bq(f"✏️ <b>Usage:</b> <code>/{name} number command</code>\n"
                                          f"Example: <code>{example}</code>") + "\n" + text, markup)
    tid = number_to_id(kind, parts[1])
    if not tid:
        return await ui.reply(message, bq(f"❌ No {WORD[kind]} number <code>{esc(parts[1])}</code>."), listing(kind)[1])
    ok, reply = await apply_command({"key": f"{kind}:{tid}"}, parts[2])
    await ui.reply(message, reply, open_button(kind, tid))


async def picture_cmd(client, message, kind: str):
    name = "leech_pic" if kind == "l" else "rename_pic"
    parts = _words(message)
    if len(parts) < 2:
        text, markup = listing(kind)
        return await ui.reply(message, bq(f"🖼 Reply to a photo with <code>/{name} number</code> "
                                          f"(<code>/{name} 1 off</code> removes it).") + "\n" + text, markup)
    tid = number_to_id(kind, parts[1])
    if not tid:
        return await ui.reply(message, bq(f"❌ No {WORD[kind]} number <code>{esc(parts[1])}</code>."), listing(kind)[1])
    if len(parts) > 2 and parts[2].lower() in ("off", "remove", "delete", "-"):
        await _remove_picture(kind, tid)
        return await ui.reply(message, bq("🗑 <b>Picture removed.</b>"), open_button(kind, tid))
    source = message if getattr(message, "photo", None) else getattr(message, "reply_to_message", None)
    if not getattr(source, "photo", None):
        return await ui.reply(message, bq(f"📷 Reply to a <b>photo</b> with <code>/{name} {esc(parts[1])}</code>, "
                                          "or tap 🖼 Set Picture on its page."), open_button(kind, tid))
    ok, reply = await save_picture(client, source, kind, tid)
    await ui.reply(message, reply, open_button(kind, tid))


def install(bot_app, owner_filter):
    @bot_app.on_message(filters.command("leech_cmd") & owner_filter)
    async def leech_cmd_cmd(client, message):
        await command_cmd(client, message, "l")

    @bot_app.on_message(filters.command("rename_cmd") & owner_filter)
    async def rename_cmd_cmd(client, message):
        await command_cmd(client, message, "r")

    @bot_app.on_message(filters.command("leech_pic") & owner_filter)
    async def leech_pic_cmd(client, message):
        await picture_cmd(client, message, "l")

    @bot_app.on_message(filters.command("rename_pic") & owner_filter)
    async def rename_pic_cmd(client, message):
        await picture_cmd(client, message, "r")


# =============================================================================
# PLUG IN
# =============================================================================
def _prompt_head(p: dict) -> str:
    kind, tid = _key(p)
    _, item = db.get_target(kind, tid)
    return f"{ICON.get(kind, '⚙️')} <b>{esc(short(entry_title(kind, item), 30))}</b>" if item else ""


pc.ROUTES["lr"] = route
pc.PANELS["lg"] = lambda tid="": target_page("l", tid)
pc.PANELS["rb"] = lambda tid="": target_page("r", tid)
pc.PANEL_BANNER["lg"] = pc.PANEL_BANNER["rb"] = "leech"
pc.PROMPTS.update({
    "tcmd_l": ("✏️ Send the <b>leech command</b> for this group (flags after it).\n"
               "Examples: <code>/leech@YourBot -n</code> or <code>/l@OtherBot</code>"),
    "tcmd_r": ("✏️ Send <code>DIRECT</code> (the bot renames by itself or with buttons) "
               "or the rename command, e.g. <code>/rename</code>"),
    "tname": "🏷 Send a short name for this one (shown in the lists). Send <code>-</code> to remove the name.",
    "tpcmd": ("⌨️ Send the command that saves a thumbnail there, e.g. <code>/t</code> or <code>/setthumb</code>.\n"
              "The 2nd ID sends the photo first, then replies to it with this command."),
    "tpic": "🖼 Send the <b>picture</b> (a photo) for this one.",
})
pc.PROMPT_HEADS.update({k: _prompt_head for k in ("tcmd_l", "tcmd_r", "tname", "tpcmd", "tpic")})
pc.APPLIERS.update({"tcmd_l": apply_command, "tcmd_r": apply_command, "tname": apply_name, "tpcmd": apply_pic_command})
pc.PHOTO_APPLIERS["tpic"] = apply_picture_photo
