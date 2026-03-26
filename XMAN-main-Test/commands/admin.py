"""
Admin Panel - Stats, Broadcast, Ban, Redeem Codes Management
"""

import asyncio
from aiogram import Router, Bot, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command, CommandObject
from aiogram.enums import ParseMode

import database.db as db
from config import OWNER_IDS, PLAN_PRICES
from functions.emojis import EMOJI, EMOJI_PLAIN
from functions.stripe_tls import set_bypass_config, get_bypass_config

router = Router()


def admin_only(func):
    """Decorator to restrict commands to admins only"""
    async def wrapper(message: Message, *args, **kwargs):
        if message.from_user.id not in OWNER_IDS and not await db.is_admin(message.from_user.id):
            return await message.answer(f"{EMOJI['blocked']} <b>Admin only command.</b>", parse_mode=ParseMode.HTML)
        return await func(message, *args, **kwargs)
    return wrapper


# ============ STATS COMMANDS ============

@router.message(Command("stats", prefix="/."))
@admin_only
async def cmd_stats(msg: Message):
    """Global bot statistics"""
    stats = await db.get_global_stats()
    text = (
        f"「 {EMOJI['stats']} <b>GLOBAL STATS</b> 」\n\n"
        f"👥 Users: <code>{stats['users']}</code>\n"
        f"🚫 Banned: <code>{stats['banned']}</code>\n"
        f"📊 Total Hits: <code>{stats['checks']}</code>\n"
        f"✅ Charged: <code>{stats['charged']}</code>\n"
        f"🔥 Live (CVC): <code>{stats['live']}</code>\n"
        f"🎫 Active Codes: <code>{stats['active_codes']}</code>\n\n"
        f"<i>Last updated: {asyncio.get_event_loop().time():.0f}s since boot</i>"
    )
    await msg.answer(text, parse_mode=ParseMode.HTML)


@router.message(Command("users", prefix="/."))
@admin_only
async def cmd_users(msg: Message):
    """List all users with their stats"""
    users = await db.get_all_users_with_hits()
    
    if not users:
        return await msg.answer("No users found.")
    
    lines = []
    for u in users[:25]:
        uid = u.get('user_id')
        name = u.get('first_name') or u.get('username') or str(uid)
        plan = u.get('plan_type', 'free')
        hits = u.get('total_hits', 0)
        charged = u.get('charged_hits', 0)
        is_banned = "🚫" if u.get('is_banned') else ""
        
        lines.append(f"<code>{uid}</code> | {name[:20]} | {plan} | {charged}/{hits} {is_banned}")
    
    text = f"「 {EMOJI['users']} <b>USERS LIST</b> 」\n\n" + "\n".join(lines)
    
    if len(users) > 25:
        text += f"\n\n<i>... and {len(users)-25} more users</i>"
    
    await msg.answer(text[:4096], parse_mode=ParseMode.HTML)


@router.message(Command("userinfo", prefix="/."))
@admin_only
async def cmd_userinfo(msg: Message, command: CommandObject):
    """Get detailed info about a specific user"""
    args = (command.args or "").strip()
    if not args:
        return await msg.answer("Usage: <code>/userinfo user_id</code>", parse_mode=ParseMode.HTML)
    
    try:
        uid = int(args.split()[0])
    except ValueError:
        return await msg.answer("Invalid user_id")
    
    user = await db.get_user_info(uid)
    if not user:
        return await msg.answer(f"User <code>{uid}</code> not found.", parse_mode=ParseMode.HTML)
    
    plan = await db.get_user_plan(uid)
    stats = await db.get_user_hit_stats(uid)
    logs = await db.get_user_logs(uid, limit=5)
    
    name = user.get('first_name') or user.get('username') or str(uid)
    join_date = user.get('join_date', 'Unknown')
    is_banned = "🚫 BANNED" if user.get('is_banned') else "✅ Active"
    proxy_mode = user.get('proxy_mode', 'system')
    
    plan_text = f"{plan['label']}" if plan['unlimited'] else "Free"
    if plan.get('expiry'):
        plan_text += f" (Exp: {plan['expiry']})"
    
    text = (
        f"「 {EMOJI['search']} <b>USER INFO</b> 」\n\n"
        f"ID: <code>{uid}</code>\n"
        f"Name: <b>{name}</b>\n"
        f"Join Date: <code>{join_date}</code>\n"
        f"Status: {is_banned}\n"
        f"Proxy Mode: <code>{proxy_mode}</code>\n\n"
        f"<b>Plan:</b> {plan_text}\n"
        f"<b>Hits:</b> Total {stats['total']} | Charged {stats['charged']}\n\n"
        f"<b>Recent Hits:</b>\n"
    )
    
    if logs:
        for log in logs[:3]:
            merchant = log.get('merchant', '?')
            amount = log.get('amount', '?')
            status = log.get('status', '?')
            text += f"  • {merchant} - {amount} [{status}]\n"
    else:
        text += "<i>No hits yet</i>"
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔨 Ban", callback_data=f"admin_ban_{uid}"),
         InlineKeyboardButton(text="🔓 Unban", callback_data=f"admin_unban_{uid}")],
        [InlineKeyboardButton(text="📊 Full Stats", callback_data=f"admin_stats_{uid}")],
        [InlineKeyboardButton(text="❌ Close", callback_data="admin_close")]
    ])
    
    await msg.answer(text, parse_mode=ParseMode.HTML, reply_markup=kb)


@router.callback_query(F.data.startswith("admin_ban_"))
async def cb_admin_ban(query: CallbackQuery):
    """Ban user from callback"""
    uid = int(query.data.split("_")[2])
    await db.ban_user(uid)
    await query.answer(f"Banned {uid}")
    await query.message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.startswith("admin_unban_"))
async def cb_admin_unban(query: CallbackQuery):
    """Unban user from callback"""
    uid = int(query.data.split("_")[2])
    await db.unban_user(uid)
    await query.answer(f"Unbanned {uid}")
    await query.message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.startswith("admin_stats_"))
async def cb_admin_stats(query: CallbackQuery):
    """Show full stats for user"""
    uid = int(query.data.split("_")[2])
    logs = await db.get_user_logs(uid, limit=50)
    
    if not logs:
        await query.answer("No hit history")
        return
    
    lines = []
    for log in logs[:20]:
        merchant = log.get('merchant', '?')[:20]
        amount = log.get('amount', '?')
        status = log.get('status', '?')
        lines.append(f"{status} | {merchant} | {amount}")
    
    text = f"「 USER {uid} HITS 」\n\n" + "\n".join(lines)
    await query.message.answer(text[:4000], parse_mode=ParseMode.HTML)
    await query.answer()


@router.callback_query(F.data == "admin_close")
async def cb_admin_close(query: CallbackQuery):
    """Close admin panel message"""
    await query.message.delete()
    await query.answer()


# ============ BAN/UNBAN COMMANDS ============

@router.message(Command("ban", prefix="/."))
@admin_only
async def cmd_ban(msg: Message, command: CommandObject):
    """Ban a user"""
    args = (command.args or "").strip()
    if not args:
        return await msg.answer("Usage: <code>/ban user_id [reason]</code>", parse_mode=ParseMode.HTML)
    
    parts = args.split(maxsplit=1)
    try:
        uid = int(parts[0])
        reason = parts[1] if len(parts) > 1 else "No reason"
    except ValueError:
        return await msg.answer("Invalid user_id")
    
    await db.ban_user(uid)
    await msg.answer(f"{EMOJI['ban']} <b>User Banned</b>\n\nID: <code>{uid}</code>\nReason: {reason}", parse_mode=ParseMode.HTML)
    
    # Try to notify user
    try:
        await msg.bot.send_message(uid, f"{EMOJI['ban']} <b>You have been banned.</b>\nReason: {reason}", parse_mode=ParseMode.HTML)
    except Exception:
        pass


@router.message(Command("unban", prefix="/."))
@admin_only
async def cmd_unban(msg: Message, command: CommandObject):
    """Unban a user"""
    args = (command.args or "").strip()
    if not args:
        return await msg.answer("Usage: <code>/unban user_id</code>", parse_mode=ParseMode.HTML)
    
    try:
        uid = int(args.split()[0])
    except ValueError:
        return await msg.answer("Invalid user_id")
    
    await db.unban_user(uid)
    await msg.answer(f"{EMOJI['charged']} <b>User Unbanned</b>\n\nID: <code>{uid}</code>", parse_mode=ParseMode.HTML)
    
    try:
        await msg.bot.send_message(uid, f"{EMOJI['charged']} <b>You have been unbanned.</b>", parse_mode=ParseMode.HTML)
    except Exception:
        pass


# ============ PLAN MANAGEMENT ============

@router.message(Command("giveplan", prefix="/."))
@admin_only
async def cmd_giveplan(msg: Message, command: CommandObject):
    """Give premium plan to user"""
    args = (command.args or "").strip().split()
    
    if len(args) < 3:
        return await msg.answer(
            "Usage: <code>/giveplan user_id plan_type days [hits_per_day]</code>\n\n"
            "Plan types: 1d, 3d, 7d, 14d, 30d, 60d, 90d, 180d, 365d\n"
            "hits_per_day: 0 = unlimited",
            parse_mode=ParseMode.HTML
        )
    
    try:
        uid = int(args[0])
        plan_type = args[1]
        days = int(args[2])
        hits_per_day = int(args[3]) if len(args) > 3 else 0
    except ValueError:
        return await msg.answer("Invalid parameters")
    
    if plan_type not in PLAN_PRICES:
        return await msg.answer(f"Invalid plan type. Available: {', '.join(PLAN_PRICES.keys())}")
    
    await db.set_user_plan(uid, plan_type, days, hits_per_day)
    
    plan_label = PLAN_PRICES[plan_type]['label']
    hpd_text = "Unlimited" if hits_per_day == 0 else f"{hits_per_day}/day"
    
    await msg.answer(
        f"{EMOJI['charged']} <b>Plan Granted</b>\n\n"
        f"User: <code>{uid}</code>\n"
        f"Plan: <b>{plan_label}</b>\n"
        f"Duration: {days} days\n"
        f"Hits: {hpd_text}",
        parse_mode=ParseMode.HTML
    )
    
    try:
        await msg.bot.send_message(
            uid,
            f"{EMOJI['crown']} <b>Premium Plan Activated!</b>\n\n"
            f"Plan: <b>{plan_label}</b>\n"
            f"Duration: {days} days\n"
            f"Hits: {hpd_text}\n\n"
            f"Thank you for using {msg.bot.first_name}!",
            parse_mode=ParseMode.HTML
        )
    except Exception:
        pass


@router.message(Command("removeplan", prefix="/."))
@admin_only
async def cmd_removeplan(msg: Message, command: CommandObject):
    """Remove premium plan from user"""
    args = (command.args or "").strip()
    if not args:
        return await msg.answer("Usage: <code>/removeplan user_id</code>", parse_mode=ParseMode.HTML)
    
    try:
        uid = int(args.split()[0])
    except ValueError:
        return await msg.answer("Invalid user_id")
    
    await db.set_user_plan(uid, "free", 0, 0)
    await msg.answer(f"{EMOJI['trash']} Plan removed for <code>{uid}</code>", parse_mode=ParseMode.HTML)


# ============ BROADCAST ============

@router.message(Command("broadcast", prefix="/."))
@admin_only
async def cmd_broadcast(msg: Message, command: CommandObject):
    """Broadcast message to all users"""
    text = (command.args or "").strip()
    if not text:
        return await msg.answer(
            "Usage: <code>/broadcast message</code>\n\n"
            "Send message to all bot users.\n"
            "HTML formatting supported.",
            parse_mode=ParseMode.HTML
        )
    
    users = await db.get_all_user_ids()
    status_msg = await msg.answer(f"{EMOJI['hitting']} Broadcasting to {len(users)} users...", parse_mode=ParseMode.HTML)
    
    success = 0
    failed = 0
    
    for i, uid in enumerate(users):
        try:
            await msg.bot.send_message(uid, text, parse_mode=ParseMode.HTML)
            success += 1
        except Exception:
            failed += 1
        
        # Rate limit: 30 messages per second
        if i % 30 == 0:
            await asyncio.sleep(1)
    
    await status_msg.edit_text(
        f"{EMOJI['broadcast']} <b>Broadcast Complete</b>\n\n"
        f"Total: {len(users)}\n"
        f"Success: {success}\n"
        f"Failed: {failed}",
        parse_mode=ParseMode.HTML
    )


@router.message(Command("broadcast_pic", prefix="/."))
@admin_only
async def cmd_broadcast_pic(msg: Message, command: CommandObject):
    """Broadcast photo to all users"""
    if not msg.reply_to_message or not msg.reply_to_message.photo:
        return await msg.answer("Reply to a photo with <code>/broadcast_pic caption</code>", parse_mode=ParseMode.HTML)
    
    caption = (command.args or "").strip()
    photo = msg.reply_to_message.photo[-1].file_id
    
    users = await db.get_all_user_ids()
    status_msg = await msg.answer(f"{EMOJI['hitting']} Broadcasting photo to {len(users)} users...", parse_mode=ParseMode.HTML)
    
    success = 0
    failed = 0
    
    for i, uid in enumerate(users):
        try:
            await msg.bot.send_photo(uid, photo, caption=caption, parse_mode=ParseMode.HTML)
            success += 1
        except Exception:
            failed += 1
        
        if i % 30 == 0:
            await asyncio.sleep(1)
    
    await status_msg.edit_text(
        f"{EMOJI['broadcast']} <b>Broadcast Complete</b>\n\n"
        f"Total: {len(users)}\n"
        f"Success: {success}\n"
        f"Failed: {failed}",
        parse_mode=ParseMode.HTML
    )


# ============ REDEEM CODES ============

@router.message(Command("mkcode", prefix="/."))
@admin_only
async def cmd_mkcode(msg: Message, command: CommandObject):
    """Create a redeem code"""
    args = (command.args or "").strip().split()
    
    if len(args) < 4:
        return await msg.answer(
            "Usage: <code>/mkcode plan_type days hits_per_day max_uses</code>\n\n"
            "Example: <code>/mkcode 30d 30 100 10</code>\n"
            "hits_per_day: 0 = unlimited\n"
            "max_uses: number of times code can be redeemed",
            parse_mode=ParseMode.HTML
        )
    
    try:
        plan_type = args[0]
        days = int(args[1])
        hits_per_day = int(args[2])
        max_uses = int(args[3])
    except ValueError:
        return await msg.answer("Invalid parameters")
    
    if plan_type not in PLAN_PRICES:
        return await msg.answer(f"Invalid plan. Available: {', '.join(PLAN_PRICES.keys())}")
    
    code = await db.create_redeem_code(plan_type, days, hits_per_day, max_uses, msg.from_user.id)
    
    plan_label = PLAN_PRICES[plan_type]['label']
    hpd_text = "Unlimited" if hits_per_day == 0 else f"{hits_per_day}/day"
    
    await msg.answer(
        f"{EMOJI['ticket']} <b>Redeem Code Created</b>\n\n"
        f"Code: <code>{code}</code>\n"
        f"Plan: {plan_label}\n"
        f"Duration: {days} days\n"
        f"Hits: {hpd_text}\n"
        f"Uses: {max_uses}\n\n"
        f"<i>Share this code with users!</i>",
        parse_mode=ParseMode.HTML
    )


@router.message(Command("codes", prefix="/."))
@admin_only
async def cmd_codes(msg: Message):
    """List all active redeem codes"""
    codes = await db.get_active_codes()
    
    if not codes:
        return await msg.answer("No active codes.", parse_mode=ParseMode.HTML)
    
    lines = []
    for c in codes:
        plan = c['plan_type']
        used = c['used_count']
        max_uses = c['max_uses']
        lines.append(f"<code>{c['code']}</code> | {plan} | {used}/{max_uses}")
    
    text = f"「 {EMOJI['ticket']} <b>ACTIVE CODES</b> 」\n\n" + "\n".join(lines)
    await msg.answer(text, parse_mode=ParseMode.HTML)


@router.message(Command("revoke", prefix="/."))
@admin_only
async def cmd_revoke(msg: Message, command: CommandObject):
    """Revoke a redeem code"""
    code = (command.args or "").strip()
    if not code:
        return await msg.answer("Usage: <code>/revoke CODE</code>", parse_mode=ParseMode.HTML)
    
    if await db.revoke_code(code):
        await msg.answer(f"{EMOJI['trash']} Revoked code: <code>{code}</code>", parse_mode=ParseMode.HTML)
    else:
        await msg.answer(f"{EMOJI['declined']} Code not found.", parse_mode=ParseMode.HTML)


# ============ SYSTEM SETTINGS ============

@router.message(Command("setproxy", prefix="/."))
@admin_only
async def cmd_setproxy(msg: Message, command: CommandObject):
    """Set system-wide proxy"""
    proxy = (command.args or "").strip()
    if not proxy:
        return await msg.answer("Usage: <code>/setproxy host:port:user:pass</code>", parse_mode=ParseMode.HTML)
    
    await db.set_setting("system_proxy", proxy)
    await msg.answer(f"{EMOJI['plug']} System proxy set to: <code>{proxy}</code>", parse_mode=ParseMode.HTML)


@router.message(Command("setchannel", prefix="/."))
@admin_only
async def cmd_setchannel(msg: Message, command: CommandObject):
    """Set public notification channel"""
    ch = (command.args or "").strip()
    if not ch:
        return await msg.answer("Usage: <code>/setchannel channel_id or @username</code>", parse_mode=ParseMode.HTML)
    
    await db.set_setting("public_channel", ch)
    await msg.answer(f"{EMOJI['link']} Public channel set to: {ch}", parse_mode=ParseMode.HTML)


@router.message(Command("resetstats", prefix="/."))
@admin_only
async def cmd_resetstats(msg: Message):
    """Reset all hit statistics"""
    await db.reset_global_stats()
    await msg.answer(f"{EMOJI['trash']} All hit statistics have been reset.", parse_mode=ParseMode.HTML)


@router.message(Command("cleardaily", prefix="/."))
@admin_only
async def cmd_cleardaily(msg: Message):
    """Clear daily hit cache"""
    await db.clear_daily_cache()
    await msg.answer(f"{EMOJI['trash']} Daily hit cache cleared.", parse_mode=ParseMode.HTML)


# ============ ADMIN MANAGEMENT ============

@router.message(Command("addadmin", prefix="/."))
@admin_only
async def cmd_addadmin(msg: Message, command: CommandObject):
    """Add a new admin"""
    args = (command.args or "").strip()
    if not args:
        return await msg.answer("Usage: <code>/addadmin user_id</code>", parse_mode=ParseMode.HTML)
    
    try:
        uid = int(args.split()[0])
    except ValueError:
        return await msg.answer("Invalid user_id")
    
    await db.add_admin(uid)
    await msg.answer(f"{EMOJI['crown']} Admin added: <code>{uid}</code>", parse_mode=ParseMode.HTML)
    
    try:
        await msg.bot.send_message(uid, f"{EMOJI['crown']} You have been added as an admin!", parse_mode=ParseMode.HTML)
    except Exception:
        pass


@router.message(Command("rmadmin", prefix="/."))
@admin_only
async def cmd_rmadmin(msg: Message, command: CommandObject):
    """Remove an admin"""
    args = (command.args or "").strip()
    if not args:
        return await msg.answer("Usage: <code>/rmadmin user_id</code>", parse_mode=ParseMode.HTML)
    
    try:
        uid = int(args.split()[0])
    except ValueError:
        return await msg.answer("Invalid user_id")
    
    await db.remove_admin(uid)
    await msg.answer(f"{EMOJI['trash']} Admin removed: <code>{uid}</code>", parse_mode=ParseMode.HTML)


@router.message(Command("admins", prefix="/."))
@admin_only
async def cmd_admins(msg: Message):
    """List all admins"""
    admins = await db.get_all_admins()
    owners = OWNER_IDS
    
    lines = []
    for uid in owners:
        lines.append(f"👑 <code>{uid}</code> (Owner)")
    for uid in admins:
        if uid not in owners:
            lines.append(f"🛡️ <code>{uid}</code>")
    
    if not lines:
        lines = ["<i>No admins configured</i>"]
    
    text = f"「 {EMOJI['crown']} <b>ADMINS LIST</b> 」\n\n" + "\n".join(lines)
    await msg.answer(text, parse_mode=ParseMode.HTML)


# ============ 3DS BYPASS CONTROL ============

@router.message(Command("bypass", prefix="/."))
@admin_only
async def cmd_bypass(msg: Message, command: CommandObject):
    """Configure 3DS bypass system"""
    args = (command.args or "").strip().lower()
    
    if not args:
        config = get_bypass_config()
        status = "✅ ENABLED" if config['enabled'] else "❌ DISABLED"
        await msg.answer(
            f"「 {EMOJI['lock']} <b>3DS BYPASS CONFIG</b> 」\n\n"
            f"Status: {status}\n"
            f"Strength: <b>{config['strength'].upper()}</b>\n"
            f"Available: {'✅' if config['available'] else '❌'}\n\n"
            f"<b>Commands:</b>\n"
            f"<code>/bypass on</code> - Enable bypass\n"
            f"<code>/bypass off</code> - Disable bypass\n"
            f"<code>/bypass strength light</code> - Light bypass (40%)\n"
            f"<code>/bypass strength medium</code> - Medium bypass (65%)\n"
            f"<code>/bypass strength maximum</code> - Maximum bypass (80%)\n"
            f"<code>/bypass strength extreme</code> - Extreme bypass (90%)\n\n"
            f"<i>Higher strength = more parameters = better success rate</i>",
            parse_mode=ParseMode.HTML
        )
        return
    
    if args == "on":
        set_bypass_config(enabled=True)
        await msg.answer(f"{EMOJI['charged']} <b>3DS Bypass ENABLED</b>", parse_mode=ParseMode.HTML)
    elif args == "off":
        set_bypass_config(enabled=False)
        await msg.answer(f"{EMOJI['declined']} <b>3DS Bypass DISABLED</b>", parse_mode=ParseMode.HTML)
    elif args.startswith("strength"):
        parts = args.split()
        if len(parts) >= 2 and parts[1] in ["light", "medium", "maximum", "extreme"]:
            set_bypass_config(enabled=True, strength=parts[1])
            await msg.answer(
                f"{EMOJI['charged']} <b>Bypass strength set to: {parts[1].upper()}</b>\n\n"
                f"Expected success rate:\n"
                f"• Light: 40%\n"
                f"• Medium: 65%\n"
                f"• Maximum: 80%\n"
                f"• Extreme: 90%",
                parse_mode=ParseMode.HTML
            )
        else:
            await msg.answer("Invalid strength. Use: light, medium, maximum, extreme", parse_mode=ParseMode.HTML)
    else:
        await msg.answer("Invalid command. Use /bypass for help", parse_mode=ParseMode.HTML)


# ============ UTILITY ============

@router.message(Command("exec", prefix="/."))
@admin_only
async def cmd_exec(msg: Message, command: CommandObject):
    """Execute Python code (dangerous - admin only)"""
    code = (command.args or "").strip()
    if not code:
        return await msg.answer("Usage: <code>/exec python_code</code>", parse_mode=ParseMode.HTML)
    
    try:
        # Create a safe namespace
        namespace = {
            'msg': msg,
            'bot': msg.bot,
            'db': db,
            '__builtins__': __builtins__
        }
        
        # Execute code
        exec(code, namespace)
        await msg.answer(f"{EMOJI['charged']} Code executed successfully.", parse_mode=ParseMode.HTML)
    except Exception as e:
        await msg.answer(f"{EMOJI['declined']} Error: {str(e)[:200]}", parse_mode=ParseMode.HTML)


# ============ ERROR HANDLER ============

@router.message(Command("errorlog", prefix="/."))
@admin_only
async def cmd_errorlog(msg: Message):
    """Get last error log"""
    try:
        with open("logs/bot.log", "r") as f:
            lines = f.readlines()[-50:]
        text = "".join(lines[-30:])
        if len(text) > 4000:
            text = text[-4000:]
        await msg.answer(f"<b>Last 30 log lines:</b>\n\n<code>{text}</code>", parse_mode=ParseMode.HTML)
    except Exception as e:
        await msg.answer(f"Error reading log: {e}", parse_mode=ParseMode.HTML)