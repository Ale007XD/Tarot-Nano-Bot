"""Internationalization — static UI texts.

Default language: English (en).
LLM interpretations use prompt-level language injection (see programs/).
"""

from __future__ import annotations

_TEXTS: dict[str, dict[str, str]] = {
    "en": {
        # start
        "welcome": (
            "🔮 Welcome to Destiny Oracle\n\n"
            "Draw your tarot card and reveal\n"
            "what fate prepared for you today."
        ),
        "btn_draw": "🔮 Draw My Card",
        "btn_buy": "⭐ Get Full Reading for 69 Stars",
        "btn_buy_price": "⭐ Get Full Reading ({price} Stars)",
        "btn_free_reading": "🎁 Use Free Full Reading ({count} left)",
        "btn_share": "🔮 Share My Reading",
        # card of the day
        "card_of_day_title": "🔮 *Your Card of the Day*",
        "card_of_day_upsell": (
            "This is only *part* of the Universe's message.\n\n"
            "To reveal the *full picture* (past • present • future"
            " + deep interpretation) — tap the button below."
        ),
        "card_of_day_upsell_free": (
            "This is only *part* of the message.\n\n"
            "You have {count} free 3-card reading (*Past • Present • Future* + "
            "your personal question) ready — tap the button below to use it!"
        ),
        # invoice
        "invoice_title": "🔮 Destiny Oracle — Full Reading",
        "invoice_description": (
            "3-card spread (Past • Present • Future) tailored to your topic or personal question"
        ),
        "invoice_price_label": "Full Reading (3 cards)",
        # full reading
        "full_reading_title": "🔮 *Full Reading*",
        "full_reading_paid_title": "🔮 *Payment confirmed! Full Reading*",
        "btn_topic_love": "❤️ Love",
        "btn_topic_career": "💼 Career",
        "btn_topic_choice": "⚖️ Choice",
        "btn_topic_general": "🔮 General",
        "btn_topic_custom": "✍️ Ask My Question",
        "btn_topic_skip": "⏭ General Outlook",
        "btn_topic_cancel": "❌ Cancel",
        "migration_notice": (
            "🔮 *We've moved!*\n\n"
            "This bot is no longer updated. We continue in the new bot: *{new_bot}*\n\n"
            "Tap the button below — your readings, Card of the Day and everything "
            "else are already there."
        ),
        "btn_migration_open": "🚀 Open the new bot",
        # inline mode (@<bot> in any chat)
        "inline_pick_title": "🃏 Card of Fate #{slot}",
        "inline_pick_description": "The deck is already shuffling — reveal yours in the bot",
        "inline_msg": '<b>🃏 Card of Fate</b>\n\n<a href="{url}">Tap to reveal yours</a>',
        "inline_arcana_title": "✨ Major Arcana 2027",
        "inline_arcana_description": "Your personal card of the year — free in the bot",
        "inline_arcana_msg": '<b>✨ Major Arcana 2027</b>\n\n<a href="{url}">Reveal your year card</a>',
        "inline_switch_pm": "🚀 Open the bot",
        "topic_picker_title": (
            "🔮 What would you like to explore in your Full Reading?\n\n"
            "Pick a topic in one tap or ask your own question:"
        ),
        "topic_custom_prompt": (
            "✍️ Send your question in one message (up to 300 characters).\n\n"
            'Example: "What should I focus on in my work this month?"'
        ),
        "topic_custom_empty": "❗ Please send your question as text (or tap General Outlook).",
        "topic_cancelled": "Reading setup cancelled. Run /full_reading anytime.",
        "reading_question_header": "❓ Question: {question}",
        "reading_topic_header": "🎯 Topic: {topic}",
        "btn_all_spreads": "🃏 Other spreads (Yes/No, Choice, Love)",
        "spreads_menu_title": (
            "🔮 Choose a Tarot spread format:\n\n"
            "• ⚡ Yes / No (1 card) — quick answer\n"
            "• 🔮 Past • Present • Future (3 cards)\n"
            "• ⚖️ Choice A vs B (3 cards) — compare 2 options\n"
            "• ❤️ Deep Love (5 cards) — premium Stars spread"
        ),
        "btn_spread_skip": "▶️ Start without question",
        "spread_free_title": "{emoji} *{title}*",
        "spread_paid_title": "{emoji} *Payment confirmed! {title}*",
        # errors
        "err_card_unavailable": "⚠️ Card of the Day is unavailable. Please try again later.",
        "err_card_extract": "⚠️ Could not extract card from trace.",
        "err_card_failed": "⚠️ Failed to draw card. Please try again later.",
        "err_reading_unavailable": "⚠️ Reading unavailable. Please try again later.",
        "err_reading_extract": "⚠️ Could not extract reading from trace.",
        "err_reading_failed": "⚠️ Failed to start reading. Please try again later.",
        "err_payment_parse": "🚨 Payment parsing error. Please contact /paysupport.",
        "err_payment_no_pending": (
            "⚠️ Payment received, but no active reading found. Please contact /paysupport."
        ),
        "err_payment_resume": ("🚨 Error resuming reading after payment. Please contact support."),
        "err_payment_incomplete": (
            "⚠️ Payment received, but reading did not complete. Please contact support."
        ),
        "terms_text": (
            "📄 Terms of Service\n\n"
            "• The bot sells digital Tarot readings written by AI, for reflection and entertainment. "
            "They are not medical, legal, financial or psychological advice and predict nothing "
            "for certain.\n"
            "• Prices are in Telegram Stars and shown before payment. A reading is delivered right "
            "after payment.\n"
            "• If we fail to deliver, you get your Stars back or a free full reading for the "
            "cheaper formats.\n"
            "• Payment questions and refund requests: /paysupport. Telegram support cannot help "
            "with purchases made in this bot.\n"
            "• We store your questions, reading history and, for the 2027 forecast, your birth day "
            "and month. Text needed to write a reading is sent to third-party AI providers."
        ),
        "terms_accept_btn": "✅ I have read and agree",
        "terms_accepted": "Accepted",
        "terms_accepted_retry": "✅ Terms accepted. Tap the purchase button again.",
        "terms_required_precheckout": "Please accept the terms first: send /terms to the bot.",
        "err_payment_refunded": (
            "⚠️ We could not deliver your reading, so your Stars have been refunded.\n"
            "Payment ID: {charge_id}"
        ),
        "err_payment_compensated": (
            "⚠️ Payment received, but a temporary generation error occurred.\n\n"
            "🎁 We automatically credited +1 free full reading to your balance — "
            "run /full_reading to get your reading without paying again.\n\n"
            "Payment ID: {charge_id}\n"
            "Support & refunds: /paysupport"
        ),
        "err_payment_failed_with_id": (
            "⚠️ Payment received, but the reading could not complete due to a technical error.\n\n"
            "Payment ID: {charge_id}\n"
            "Please contact support via /paysupport."
        ),
        # paysupport
        "paysupport_header": (
            "⭐ Destiny Oracle — Telegram Stars Payment Support\n\n"
            "• Readings are digital services delivered immediately after payment.\n"
            "• If delivery fails after paying, pricier formats are refunded automatically; "
            "for the others +1 full reading is credited (/full_reading). Terms: /terms\n"
            "• For help or a Stars refund, include your User ID and Payment ID below."
        ),
        "paysupport_contact_line": "Support contact: {contact}",
        "paysupport_contact_fallback": (
            "Support contact: please message the bot owner via the bot's profile "
            "with your User ID and Payment ID."
        ),
        "paysupport_no_payments": "Recent Stars payments: none found yet.",
        "paysupport_recent_title": "Your recent Stars payments:",
        # history
        "history_empty": (
            "🔮 *Your reading history is empty.*\n\nDraw your first card to begin your journey!"
        ),
        "history_title": "📜 *Reading History*\n\n",
        "history_paid_marker": "👑 [Paid]",
        "history_free_marker": "🆓 [Free]",
        # referral
        "invite_text": (
            "🔮 Invite friends and get +1 free full reading once each friend draws their first card!\n\n"
            "Your invite link:\n{link}"
        ),
        "invite_stats": (
            "\n\n📊 Your referral stats: {invited} invited • "
            "{activated} activated (+{activated} free readings)"
        ),
        "referral_reward_notify": (
            "🎁 Your invited friend just drew their first card — "
            "+1 free full reading has been added to your balance!"
        ),
        # showcase: /my_traces
        "traces_empty": (
            "\U0001f52e *No readings yet.*\n\n"
            "Draw your first card to create your first governed trace!"
        ),
        "traces_title": "\U0001f517 *Your Governed Traces*\n",
        "traces_no_hash": "_(no hash \u2014 pre-governance reading)_",
        "traces_verify_hint": (
            "\U0001f4a1 Each reading is backed by a deterministic FSM trace.\n"
            "Use /verify `<hash>` to prove any reading is authentic."
        ),
        # showcase: /verify
        "verify_usage": "Usage: `/verify <trace_hash>`\n\nCopy the hash from /my\\_traces.",
        "verify_invalid_hash": "\u2757 Hash too short. Copy the full hash from /my\\_traces.",
        "verify_not_found": (
            "\u274c *Not found.*\n\n"
            "No reading matches this hash. "
            "The hash may be incorrect or the reading was removed."
        ),
        "verify_ok": "\u2705 *Reading verified.*",
        "verify_yours": "\U0001f52e This reading belongs to you.",
        "verify_other": "\U0001f464 This reading belongs to another user.",
        # retention: streaks & daily reminders
        "streak_progress": "🔥 Streak: {streak}d in a row ({left}d until +1 free reading)",
        "streak_reward_unlocked": "🎉 {streak}-day streak! +1 free reading added to your balance.",
        "btn_reminder_cta": "🔔 Daily Card Reminder",
        "btn_reminder_enable": "🔔 Enable daily reminder",
        "btn_reminder_disable": "🔕 Turn off reminders",
        "btn_reminder_draw_now": "🔮 Draw My Card of the Day",
        "btn_reminder_settings": "⚙️ Change time / turn off",
        "reminder_status_on": "ON ✅",
        "reminder_status_off": "OFF (opt-in)",
        "reminder_panel": (
            "🔔 Daily Card of the Day Reminder\n\n"
            "• Status: {status}\n"
            "• Time: {time_str} ({tz_str})\n\n"
            "🔥 Your Streak: {streak}d (best: {best}d)\n"
            "🎁 Every {reward_days} days in a row -> +1 free full reading ({left}d left)\n\n"
            "Pick a time and timezone below, or send /reminder HH:MM "
            "(e.g. /reminder 09:00) or /reminder off."
        ),
        "reminder_invalid_time": (
            "❗ Use /reminder HH:MM (e.g. /reminder 09:00), /reminder on, or /reminder off."
        ),
        "reminder_push_plain": (
            "🌅 Your Card of the Day is ready! Tap below to reveal today's guidance."
        ),
        "reminder_push_streak": (
            "🌅 Your Card of the Day is ready!\n\n"
            "🔥 Active streak: {streak}d in a row ({left}d left until +1 free reading) "
            "— keep it going today!"
        ),
        # bundles & promo codes
        "btn_packs_menu": "📦 Reading Packs (save up to 30%)",
        "packs_menu_title": (
            "📦 Reading Packs (Telegram Stars)\n\n"
            "• Your current balance: {balance} reading(s)\n"
            "• Pack credits work for Yes / No, Past • Present • Future, and Choice A vs B\n"
            "• Credits never expire (Deep Love 5-card spread is purchased separately)\n\n"
            "Choose a pack below:"
        ),
        "bundle_paid_success": (
            "✅ Payment confirmed! {title}\n\n"
            "🎁 Added +{credits} readings to your balance.\n"
            "🔮 Current balance: {balance} reading(s).\n\n"
            "Use them anytime via /spreads or /full_reading!"
        ),
        "btn_use_spreads": "🃏 Open Spreads Menu",
        "btn_start_classic": "🔮 Full Reading (3 cards)",
        "promo_usage": "🎟 Send a promo code to activate free readings:\n/promo YOURCODE",
        "promo_redeemed": (
            "🎉 Promo code {code} activated!\n\n"
            "🎁 Added +{credits} free reading(s) to your balance.\n"
            "🔮 Current balance: {balance} reading(s)."
        ),
        "promo_err_invalid": "❗ Invalid promo code format (use 3–32 letters/digits).",
        "promo_err_not_found": "❌ Promo code not found. Double-check spelling and try again.",
        "promo_err_inactive": "⛔ This promo code is no longer active.",
        "promo_err_expired": "⏰ This promo code has expired.",
        "promo_err_already_used": "ℹ️ You have already activated this promo code.",
        "promo_err_exhausted": "⛔ All activations for this promo code have been claimed.",
        # follow-up clarifier card & quality feedback
        "btn_followup_cta": "✨ Clarifying Card (+1 card · {price}★)",
        "btn_followup_skip": "▶️ Draw now ({price}★)",
        "followup_prompt": (
            "✨ Clarifying Tarot Card ({price}★)\n\n"
            "Send a follow-up question about your reading (up to 300 characters) — "
            'for example, "What should I focus on next week?" — '
            "or tap below to draw a clarifying card right away:"
        ),
        "followup_cancelled": "Clarifying card cancelled.",
        "followup_not_found": "⚠️ Original reading not found. Please start a new spread via /spreads.",
        "followup_paid_title": "✨ *Payment confirmed! Clarifying Card*",
        "btn_fb_up": "👍 Helpful",
        "btn_fb_down": "👎 Off-target",
        "fb_thanks_up": "Thanks! Glad this reading resonated ✨",
        "fb_thanks_down": "Thanks for the feedback — we use it to improve readings.",
        "fb_not_found": "Reading not found.",
        "btn_fb_reason_generic": "💧 Too generic",
        "btn_fb_reason_offtopic": "🎯 Missed my question",
        "btn_fb_reason_other": "📝 Other",
        "fb_reason_thanks": "Noted, thank you.",
        "err_request_in_progress": (
            "⏳ Your reading is already being prepared — please wait a few seconds."
        ),
        "err_rate_limited": "⏳ Too many reading requests. Please try again in {seconds}s.",
        # language switcher & story cards (Sprint 13)
        "lang_menu_title": (
            "🌐 *Choose your language*\n\n"
            "Current language: {current}\n"
            "Your choice applies across all spreads, cards, and daily reminders."
        ),
        "lang_saved": "✅ Language switched to *English*. It will stay active across restarts.",
        "lang_invalid": "Unsupported language selection.",
        "btn_lang_ru": "🇷🇺 Русский",
        "btn_lang_en": "🇬🇧 English",
        "btn_story_card": "📸 Story Card (9:16)",
        "btn_story_share": "📲 Invite a friend for a reading",
        "story_card_caption": (
            "📸 *Your Card of the Day story is ready!*\n\n"
            "Save and share it on Instagram / Telegram Stories ✨"
        ),
        "story_card_need_draw": (
            "🔮 Draw your Card of the Day first (/draw), then tap Story Card to generate the image."
        ),
        "story_card_error": "Could not build the Story Card right now. Please try again.",
        # seasonal 2027 arcana, channel pick 1-2-3, public seal view & affiliate club (Sprint 14)
        "btn_arcana_2027": "✨ My 2027 Arcana + Forecast",
        "btn_arcana_2027_buy": "⭐ Full 2027 Forecast ({price} Stars)",
        "btn_arcana_2027_share": "📲 Share My 2027 Arcana",
        "arcana_2027_prompt": (
            "✨ *My 2027 Major Arcana*\n\n"
            "Send your birth day and month as DD.MM (for example, 14.03 or 05.11).\n"
            "Your birth year is never stored or needed for the Major Arcana draw."
        ),
        "arcana_2027_invalid_dob": (
            "❗ Could not recognize that date. Please send day and month as DD.MM, e.g. `14.03`."
        ),
        "arcana_2027_cancelled": "2027 Arcana draw cancelled. Run /arcana2027 anytime.",
        "arcana_2027_caption": (
            "✨ *Your 2027 Major Arcana ({dob}): {card}*\n"
            "🔐 Deck Seal: #{seal}\n\n"
            "{teaser}\n\n"
            "Unlock the full 4-sphere 2027 forecast (Love, Career, Growth & Turning Point)? 👇"
        ),
        "arcana_2027_upsell_text": (
            "⭐ *Full 2027 Forecast (4 cards + Year Anchor)* is {price} Stars — one-time, zero subscriptions."
        ),
        "year_2027_paid_title": "✨ *Payment confirmed! Personal 2027 Forecast ({dob})*",
        "year_2027_anchor_line": "🔑 2027 Year Anchor: {card}",
        "pick_card_header": ("🃏 *Picked Card #{slot}: {card}*\n🔐 Reading Seal: #{seal}"),
        "pick_card_cta_hint": "Ready for a reading on your own question or your 2027 Arcana? 👇",
        "btn_pick_full": "🔮 Reading on My Question ({label})",
        "reading_seal_line": "🔐 Fair Deck Seal: #{seal}",
        "btn_share_view": "🔐 Share Verified Deck Seal",
        "public_view_card": (
            "🔐 *Verified Fair Deck Receipt*\n\n"
            "• Spread: {spread}\n"
            "• SHA-256 Seal: #{seal}\n"
            "• Date: {date}\n\n"
            "🃏 *Drawn Cards:*\n{cards}\n\n"
            "_Private question and full interpretation are hidden for privacy._"
        ),
        "public_view_not_found": (
            "🔍 Verified reading receipt not found for that code. Draw your own spread below:"
        ),
        "invite_affiliate_block": (
            "\n\n⭐ *Ambassador Club (Telegram Affiliate):*\n"
            "Run a channel or blog? Join this bot's official Telegram Affiliate Program from its profile and earn Stars automatically on every reader payment."
        ),
        # Sprint 15: Pair reading, Gift cards, Two-sided referral, Day-3 clarifier, Check-in, 48h, Weekly, Teaser
        "btn_pair_menu": "💞 Pair Reading 'Mirror of Bond' (Free)",
        "pair_mode_prompt": (
            "💞 *Mirror of Bond — Dual-Player Reading*\n\n"
            "You draw 2 cards first, then send an invite link to your partner, friend, or colleague. "
            "Once they draw their 2 cards, both of you receive a shared synthesis.\n\n"
            "Choose connection mode:"
        ),
        "btn_pair_love": "❤️ Love / Romance",
        "btn_pair_friends": "🤝 Friendship",
        "btn_pair_work": "💼 Work / Collaboration",
        "pair_topic_prompt": (
            "✍️ Optional: send a shared question or your name/context (up to 300 chars), "
            "or skip to draw right away:"
        ),
        "btn_pair_skip": "⚡ Skip & Draw My 2 Cards",
        "pair_cancelled": "Pair reading cancelled. Open /pair anytime.",
        "pair_creator_ready": (
            "💞 *Your Half of the Mirror Is Drawn ({mode})*\n\n"
            "{cards}\n\n"
            "{teaser}\n\n"
            "Send this invite link to your second player — as soon as they draw their 2 cards, "
            "you will both receive the shared synthesis! 👇"
        ),
        "btn_pair_share": "📲 Send Link to Partner / Friend",
        "pair_invite_card": (
            "💞 *{creator}* invited you to a Dual-Player Tarot Reading ({mode})\n\n"
            "Their 2 cards are already drawn:\n{cards}\n\n"
            "Tap below to draw your 2 cards and reveal what mirrors between you 👇"
        ),
        "btn_pair_join": "🃏 Draw My 2 Cards & Unlock Synthesis",
        "pair_self_join_hint": (
            "⏳ This invite link is waiting for your partner or friend to open it and draw their 2 cards:"
        ),
        "pair_not_found": "🔍 That pair reading link was not found. Start a new one anytime with /pair.",
        "pair_already_done": (
            "💞 That pair reading already has two participants. Start your own Mirror of Bond with /pair!"
        ),
        "pair_synthesis_header": (
            "💞 *Mirror of Bond ({mode})*\n"
            "{creator_name} & {partner_name}\n\n"
            "🃏 {creator_name}:\n{cards_a}\n\n"
            "🃏 {partner_name}:\n{cards_b}"
        ),
        "pair_creator_notify": ("🎉 *{partner_name}* drew their 2 cards in Mirror of Bond!\n\n"),
        "btn_pair_deep_buy": "🔮 Unlock Deep Analysis & 3-Month Risks ({price}★ for Both)",
        "pair_deep_header": (
            "✨ *Deep Mirror of Bond Unlocked ({mode})*\n{creator_name} & {partner_name}"
        ),
        "pair_deep_partner_notify": (
            "✨ *{buyer_name}* unlocked the Deep Mirror of Bond analysis for both of you!"
        ),
        "pair_deep_already_unlocked": "✨ Deep analysis for this pair reading is already unlocked!",
        "btn_gift_menu": "🎁 Draw Support Card for a Friend",
        "gift_occasion_prompt": (
            "🎁 *Draw a Support Card for a Friend*\n\n"
            "Send a warm Tarot card and blessing in one tap, or gift a full 3-card reading certificate.\n\n"
            "Pick an occasion:"
        ),
        "btn_gift_support": "🫂 Warm Support",
        "btn_gift_exam": "🎯 Courage Before a Step",
        "btn_gift_new_year": "✨ New Year Blessing",
        "btn_gift_smile": "🌷 Just to Smile",
        "gift_recipient_prompt": ("✍️ Write your friend's name (e.g. Anna) or tap Skip below:"),
        "btn_gift_skip_name": "⚡ Skip Name",
        "gift_cancelled": "Gift card creation cancelled. Open /gift anytime.",
        "gift_ready_free": (
            "🎁 *Support Card for {recipient} Is Ready!*\n"
            "Occasion: {occasion}\n"
            "🃏 Card: {card}\n\n"
            "{message}\n\n"
            "Send the gift link below to your friend, or upgrade it into a full gifted 3-card reading:"
        ),
        "gift_ready_paid": (
            "🎁 *Gift Certificate Purchased ({recipient})!*\n"
            "Includes +1 free 3-card reading when your friend opens the link.\n"
            "🃏 Card: {card}\n\n"
            "{message}\n\n"
            "Forward the button below to your friend 👇"
        ),
        "btn_gift_share": "📲 Send Gift Card to Friend",
        "btn_gift_buy_cert": "⭐ Upgrade: Gift Full Reading (+1 Bonus, {price}★)",
        "gift_received_header": (
            "🎁 *Tarot Gift from {sender} for {recipient}*\n"
            "Occasion: {occasion}\n"
            "🃏 Your Card: {card}"
        ),
        "gift_received_bonus": (
            "\n\n🎉 Bonus gift: +1 free full reading has been credited to your balance!"
        ),
        "gift_sender_preview_note": (
            "\n\n_Creator preview: forward this link to your friend so they can claim it._"
        ),
        "gift_already_claimed": "🎁 This gift card has already been claimed. Draw your own spread below:",
        "gift_not_found": "🔍 Gift card not found or expired. Draw your own daily card below:",
        "referral_invited_bonus_note": (
            "🎁 Invite bonus activated: +1 free clarifying card added to your next full reading!"
        ),
        "streak_day3_bonus": "✨ Day-3 streak bonus unlocked: +1 free clarifying card!",
        "followup_free_prompt": (
            "🎁 *Free Clarifying Card Available!*\n\n"
            "Write a short follow-up question (up to 300 chars) or draw without a question — free of charge:"
        ),
        "btn_followup_free_skip": "🎁 Draw Free Clarifier Now",
        "followup_free_title": "🎁 *Free Clarifying Card*",
        "evening_checkin_push": (
            "🌙 *Evening Reflection*\n\nHow did today's Card of the Day ({card}) play out?"
        ),
        "btn_checkin_hit": "🎯 Spot On",
        "btn_checkin_partial": "🤔 Partly",
        "btn_checkin_miss": "🤷 Off Track",
        "checkin_reply_hit": (
            "🎯 Noted! Seeing how the card mirrors your day deepens intuition. Share your Story Card or explore tomorrow's question:"
        ),
        "checkin_reply_partial": (
            "🤔 Noted! Sometimes a card's nuance unfolds over two days — a full 3-card spread can clarify any lingering tension."
        ),
        "checkin_reply_miss": (
            "🤷 Honest feedback recorded — Tarot works best when tied to a specific personal question."
        ),
        "reengage_push_text": (
            "🔮 Missed checking in? A fresh Card of the Day is waiting to help clear your mind for what matters next."
        ),
        "btn_reengage_open": "🃏 Open Today's Card",
        "btn_weekly_wrapped": "🌀 My 7-Day Tarot Wrapped",
        "weekly_need_more_cards": (
            "🌀 *7-Day Tarot Wrapped*\n\n"
            "Draw Card of the Day on at least {min_cards} days to unlock your personal weekly archetype & poster.\n"
            "Current progress: {count}/{min_cards} cards."
        ),
        "weekly_caption": (
            "🌀 *Your Tarot Wrapped ({week})*\n"
            "Dominant Archetype: {archetype} ({count} cards)\n\n"
            "{summary}"
        ),
        "btn_weekly_share": "📲 Share My Tarot Wrapped",
        "teaser_paywall_header": ("🔮 *Your {count} Cards Are Drawn — Preview Before Unlocking*"),
        "teaser_first_glimpse": "✨ First-Card Signal ({card}): {glimpse}",
        "teaser_paywall_footer": (
            "👇 Unlock the full personalized reading via the invoice below, or invite 1 friend to earn +1 free spread:"
        ),
        "btn_teaser_invite": "🎁 Get +1 Free Spread by Inviting a Friend",
        # Sprint 18: 30-sec Stars guide & post-purchase bundle upsell
        "btn_stars_guide": "❓ How to Buy Stars in 30 Sec",
        "btn_stars_guide_packs": "📦 View Discounted Packs",
        "stars_guide_text": (
            "⭐ *How to Top Up Telegram Stars in 30 Seconds*\n\n"
            "1. Tap the payment button right in the invoice — Telegram lets you buy Stars instantly "
            "via Apple Pay / Google Pay or your bank card.\n"
            "2. Want zero app-store markup? Open @PremiumBot or fragment.com — Stars arrive "
            "immediately on your Telegram balance.\n"
            "3. Unused Stars stay safely on your Telegram account for future readings.\n\n"
            "No hidden subscriptions or auto-renewals — you pay only when you want a reading."
        ),
        "post_purchase_upsell_text": (
            "💡 *Tip for Your Next Question:*\n\n"
            "If you have leftover Stars on your Telegram balance, a reading pack saves up to {disc10}%:\n"
            "• 3 readings — {price3}★ (-{disc3}%)\n"
            "• 10 readings — {price10}★ (-{disc10}%)\n\n"
            "Credits never expire, work for Yes/No, 3-Card & Choice A/B spreads, and have zero auto-renewals."
        ),
        "btn_upsell_pack_3": "📦 3 Readings Pack — {price}★ (-{disc}%)",
        "btn_upsell_pack_10": "💎 10 Readings Pack — {price}★ (-{disc}%)",
    },
    "ru": {
        # start
        "welcome": (
            "🔮 Добро пожаловать в Destiny Oracle\n\n"
            "Вытяните карту таро и узнайте,\n"
            "что судьба приготовила вам сегодня."
        ),
        "btn_draw": "🔮 Вытянуть мою карту",
        "btn_buy": "⭐ Получить полный расклад за 69 Stars",
        "btn_buy_price": "⭐ Полный расклад ({price} Stars)",
        "btn_free_reading": "🎁 Бесплатный полный расклад ({count} шт.)",
        "btn_share": "🔮 Поделиться гаданием",
        # card of the day
        "card_of_day_title": "🔮 *Ваша карта дня*",
        "card_of_day_upsell": (
            "Это только *часть* послания Вселенной.\n\n"
            "Чтобы узнать *полную картину* (прошлое • настоящее • будущее"
            " + глубокая интерпретация) — нажмите кнопку ниже."
        ),
        "card_of_day_upsell_free": (
            "Это только *часть* послания.\n\n"
            "У вас уже есть {count} бесплатный полный расклад из 3 карт "
            "(*Прошлое • Настоящее • Будущее* + ваш вопрос) — нажмите кнопку ниже, чтобы забрать его!"
        ),
        # invoice
        "invoice_title": "🔮 Destiny Oracle — Полный расклад",
        "invoice_description": (
            "Расклад из 3 карт (Прошлое • Настоящее • Будущее) под вашу тему или личный вопрос"
        ),
        "invoice_price_label": "Полный расклад (3 карты)",
        # full reading
        "full_reading_title": "🔮 *Полный расклад*",
        "full_reading_paid_title": "🔮 *Оплата подтверждена! Полный расклад*",
        "btn_topic_love": "❤️ Любовь",
        "btn_topic_career": "💼 Карьера",
        "btn_topic_choice": "⚖️ Выбор",
        "btn_topic_general": "🔮 Общий",
        "btn_topic_custom": "✍️ Задать свой вопрос",
        "btn_topic_skip": "⏭ Общий прогноз",
        "btn_topic_cancel": "❌ Отмена",
        "migration_notice": (
            "🔮 *Мы переехали!*\n\n"
            "Этот бот больше не обновляется. Мы продолжаем работу в новом боте: *{new_bot}*\n\n"
            "Жмите кнопку ниже — расклады, карта дня и всё остальное уже там."
        ),
        "btn_migration_open": "🚀 Открыть новый бот",
        # инлайн-режим (@<бот> в любом чате)
        "inline_pick_title": "🃏 Карта судьбы №{slot}",
        "inline_pick_description": "Колода уже тасуется — открой свою в боте",
        "inline_msg": '<b>🃏 Карта судьбы</b>\n\n<a href="{url}">Открыть свою карту</a>',
        "inline_arcana_title": "✨ Аркан 2027 года",
        "inline_arcana_description": "Личная карта года — бесплатно в боте",
        "inline_arcana_msg": '<b>✨ Аркан 2027 года</b>\n\n<a href="{url}">Открыть карту года</a>',
        "inline_switch_pm": "🚀 Открыть бота",
        "topic_picker_title": (
            "🔮 На что делаем полный расклад?\n\n"
            "Выберите тему в одно нажатие или задайте свой вопрос:"
        ),
        "topic_custom_prompt": (
            "✍️ Напишите ваш вопрос одним сообщением (до 300 символов).\n\n"
            "Например: «На что обратить внимание в работе в этом месяце?»"
        ),
        "topic_custom_empty": (
            "❗ Пожалуйста, напишите вопрос обычным текстом (или выберите общий прогноз)."
        ),
        "topic_cancelled": (
            "Выбор отменён. Вернуться к раскладу можно в любой момент через /full_reading."
        ),
        "reading_question_header": "❓ Запрос: {question}",
        "reading_topic_header": "🎯 Тема: {topic}",
        "btn_all_spreads": "🃏 Все расклады (Да/Нет, Выбор, Любовь)",
        "spreads_menu_title": (
            "🔮 Выберите формат расклада:\n\n"
            "• ⚡ Да / Нет (1 карта) — быстрый ответ\n"
            "• 🔮 Прошлое • Настоящее • Будущее (3 карты)\n"
            "• ⚖️ Выбор А или Б (3 карты) — сравнение вариантов\n"
            "• ❤️ Глубокий разбор любви (5 карт) — премиум за Stars"
        ),
        "btn_spread_skip": "▶️ Начать без вопроса",
        "spread_free_title": "{emoji} *{title}*",
        "spread_paid_title": "{emoji} *Оплата подтверждена! {title}*",
        # errors
        "err_card_unavailable": "⚠️ Карта дня недоступна. Попробуйте позже.",
        "err_card_extract": "⚠️ Не удалось извлечь карту из трейса.",
        "err_card_failed": "⚠️ Ошибка при вытягивании карты. Попробуйте позже.",
        "err_reading_unavailable": "⚠️ Расклад недоступен. Попробуйте позже.",
        "err_reading_extract": "⚠️ Не удалось извлечь расклад из трейса.",
        "err_reading_failed": "⚠️ Ошибка при запуске расклада. Попробуйте позже.",
        "err_payment_parse": "🚨 Ошибка разбора платежа. Обратитесь в /paysupport.",
        "err_payment_no_pending": (
            "⚠️ Оплата получена, но активный расклад не найден. Обратитесь в /paysupport."
        ),
        "err_payment_resume": (
            "🚨 Ошибка при продолжении расклада после оплаты. Обратитесь в поддержку."
        ),
        "err_payment_incomplete": (
            "⚠️ Оплата получена, но расклад не завершился корректно. Обратитесь в поддержку."
        ),
        "terms_text": (
            "📄 Условия сервиса\n\n"
            "• Бот продаёт цифровые расклады Таро, которые пишет ИИ, для размышления и "
            "развлечения. Это не медицинская, юридическая, финансовая или психологическая "
            "консультация и не достоверный прогноз.\n"
            "• Цены указаны в Telegram Stars и видны до оплаты. Расклад выдаётся сразу после "
            "оплаты.\n"
            "• Если расклад не доставлен, мы вернём Stars, а для недорогих форматов можем "
            "начислить бесплатный полный расклад.\n"
            "• Вопросы по оплате и возврат: /paysupport. Поддержка Telegram не помогает с "
            "покупками в этом боте.\n"
            "• Мы храним ваши вопросы, историю раскладов и, для прогноза на 2027 год, день и "
            "месяц рождения. Текст, нужный для расклада, передаётся сторонним ИИ-провайдерам."
        ),
        "terms_accept_btn": "✅ Прочитал(а) и согласен(на)",
        "terms_accepted": "Принято",
        "terms_accepted_retry": "✅ Условия приняты. Нажмите кнопку покупки ещё раз.",
        "terms_required_precheckout": "Сначала примите условия: отправьте боту /terms.",
        "err_payment_refunded": (
            "⚠️ Расклад доставить не удалось, поэтому мы вернули ваши Stars.\n"
            "ID платежа: {charge_id}"
        ),
        "err_payment_compensated": (
            "⚠️ Оплата получена, но при генерации расклада произошёл временный сбой.\n\n"
            "🎁 Мы автоматически начислили +1 бесплатный полный расклад на ваш баланс — "
            "нажмите /full_reading, чтобы получить расклад без повторной оплаты.\n\n"
            "ID платежа: {charge_id}\n"
            "Поддержка и возврат: /paysupport"
        ),
        "err_payment_failed_with_id": (
            "⚠️ Оплата получена, но расклад не удалось завершить из-за технической ошибки.\n\n"
            "ID платежа: {charge_id}\n"
            "Пожалуйста, обратитесь в поддержку: /paysupport."
        ),
        # paysupport
        "paysupport_header": (
            "⭐ Destiny Oracle — Поддержка по оплате Telegram Stars\n\n"
            "• Расклады — цифровой сервис, который предоставляется сразу после оплаты.\n"
            "• При сбое после оплаты за дорогие форматы Stars возвращаются автоматически, "
            "за остальные начисляется +1 расклад (/full_reading). Условия: /terms\n"
            "• Для помощи или возврата Stars укажите ваш User ID и ID платежа ниже."
        ),
        "paysupport_contact_line": "Контакт поддержки: {contact}",
        "paysupport_contact_fallback": (
            "Контакт поддержки: напишите владельцу бота через описание профиля бота, "
            "указав ваш User ID и ID платежа."
        ),
        "paysupport_no_payments": "Недавние платежи Stars: пока не найдены.",
        "paysupport_recent_title": "Ваши последние платежи Stars:",
        # history
        "history_empty": (
            "🔮 *Ваша история раскладов пуста.*\n\nВытяните первую карту, чтобы начать!"
        ),
        "history_title": "📜 *История раскладов*\n\n",
        "history_paid_marker": "👑 [Оплачено]",
        "history_free_marker": "🆓 [Бесплатно]",
        # referral
        "invite_text": (
            "🔮 Приглашайте друзей и получайте +1 бесплатный полный расклад, "
            "как только друг вытянет свою первую карту!\n\n"
            "Ваша реферальная ссылка:\n{link}"
        ),
        "invite_stats": (
            "\n\n📊 Ваша статистика: приглашено {invited} • "
            "активировано {activated} (+{activated} раскл.)"
        ),
        "referral_reward_notify": (
            "🎁 Ваш приглашённый друг только что вытянул первую карту — "
            "вам начислен +1 бесплатный полный расклад!"
        ),
        # showcase: /my_traces
        "traces_empty": (
            "\U0001f52e *\u0420\u0430\u0441\u043a\u043b\u0430\u0434\u043e\u0432 \u043f\u043e\u043a\u0430 \u043d\u0435\u0442.*\n\n"
            "\u0412\u044b\u0442\u044f\u043d\u0438\u0442\u0435 \u043f\u0435\u0440\u0432\u0443\u044e \u043a\u0430\u0440\u0442\u0443, \u0447\u0442\u043e\u0431\u044b \u0441\u043e\u0437\u0434\u0430\u0442\u044c \u0432\u0430\u0448 \u043f\u0435\u0440\u0432\u044b\u0439 \u0443\u043f\u0440\u0430\u0432\u043b\u044f\u0435\u043c\u044b\u0439 \u0442\u0440\u0435\u0439\u0441!"
        ),
        "traces_title": "\U0001f517 *\u0412\u0430\u0448\u0438 \u0433\u043e\u0432\u0435\u0440\u043d\u0430\u043d\u0441-\u0442\u0440\u0435\u0439\u0441\u044b*\n",
        "traces_no_hash": "_(\u0445\u044d\u0448 \u043e\u0442\u0441\u0443\u0442\u0441\u0442\u0432\u0443\u0435\u0442 \u2014 \u0441\u0442\u0430\u0440\u044b\u0439 \u0440\u0430\u0441\u043a\u043b\u0430\u0434)_",
        "traces_verify_hint": (
            "\U0001f4a1 \u041a\u0430\u0436\u0434\u044b\u0439 \u0440\u0430\u0441\u043a\u043b\u0430\u0434 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0451\u043d \u0434\u0435\u0442\u0435\u0440\u043c\u0438\u043d\u0438\u0440\u043e\u0432\u0430\u043d\u043d\u044b\u043c FSM-\u0442\u0440\u0435\u0439\u0441\u043e\u043c.\n"
            "\u0418\u0441\u043f\u043e\u043b\u044c\u0437\u0443\u0439\u0442\u0435 /verify `<hash>` \u0434\u043b\u044f \u043f\u0440\u043e\u0432\u0435\u0440\u043a\u0438 \u043f\u043e\u0434\u043b\u0438\u043d\u043d\u043e\u0441\u0442\u0438."
        ),
        "verify_usage": "\u0424\u043e\u0440\u043c\u0430\u0442: `/verify <trace_hash>`\n\n\u0421\u043a\u043e\u043f\u0438\u0440\u0443\u0439\u0442\u0435 \u0445\u044d\u0448 \u0438\u0437 /my\\_traces.",
        "verify_invalid_hash": "\u2757 \u0425\u044d\u0448 \u0441\u043b\u0438\u0448\u043a\u043e\u043c \u043a\u043e\u0440\u043e\u0442\u043a\u0438\u0439. \u0421\u043a\u043e\u043f\u0438\u0440\u0443\u0439\u0442\u0435 \u043f\u043e\u043b\u043d\u044b\u0439 \u0445\u044d\u0448 \u0438\u0437 /my\\_traces.",
        "verify_not_found": (
            "\u274c *\u041d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u043e.*\n\n"
            "\u041d\u0438 \u043e\u0434\u0438\u043d \u0440\u0430\u0441\u043a\u043b\u0430\u0434 \u043d\u0435 \u0441\u043e\u043e\u0442\u0432\u0435\u0442\u0441\u0442\u0432\u0443\u0435\u0442 \u044d\u0442\u043e\u043c\u0443 \u0445\u044d\u0448\u0443."
        ),
        "verify_ok": "\u2705 *\u0420\u0430\u0441\u043a\u043b\u0430\u0434 \u043f\u043e\u0434\u0442\u0432\u0435\u0440\u0436\u0434\u0451\u043d.*",
        "verify_yours": "\U0001f52e \u042d\u0442\u043e \u0432\u0430\u0448 \u0440\u0430\u0441\u043a\u043b\u0430\u0434.",
        "verify_other": "\U0001f464 \u042d\u0442\u043e \u0440\u0430\u0441\u043a\u043b\u0430\u0434 \u0434\u0440\u0443\u0433\u043e\u0433\u043e \u043f\u043e\u043b\u044c\u0437\u043e\u0432\u0430\u0442\u0435\u043b\u044f.",
        # retention: streaks & daily reminders
        "streak_progress": "🔥 Серия: {streak} дн. подряд (до +1 бесплатного расклада: {left} дн.)",
        "streak_reward_unlocked": "🎉 Серия {streak} дн.! Начислен +1 бесплатный расклад на ваш баланс.",
        "btn_reminder_cta": "🔔 Ежедневное напоминание",
        "btn_reminder_enable": "🔔 Включить напоминания",
        "btn_reminder_disable": "🔕 Отключить напоминания",
        "btn_reminder_draw_now": "🔮 Вытянуть карту дня",
        "btn_reminder_settings": "⚙️ Настроить / отключить",
        "reminder_status_on": "Включено ✅",
        "reminder_status_off": "Выключено",
        "reminder_panel": (
            "🔔 Ежедневное напоминание «Карта дня»\n\n"
            "• Статус: {status}\n"
            "• Время: {time_str} ({tz_str})\n\n"
            "🔥 Ваша серия: {streak} дн. (рекорд: {best} дн.)\n"
            "🎁 Каждые {reward_days} дней подряд -> +1 бесплатный полный расклад "
            "(осталось {left} дн.)\n\n"
            "Выберите время и часовой пояс ниже, либо напишите /reminder ЧЧ:ММ "
            "(например /reminder 09:00) или /reminder off."
        ),
        "reminder_invalid_time": (
            "❗ Используйте /reminder ЧЧ:ММ (например /reminder 09:00), "
            "/reminder on или /reminder off."
        ),
        "reminder_push_plain": (
            "🌅 Ваша Карта дня уже готова! Нажмите кнопку ниже, чтобы узнать подсказку на сегодня."
        ),
        "reminder_push_streak": (
            "🌅 Ваша Карта дня уже готова!\n\n"
            "🔥 Ваша серия: {streak} дн. подряд (до +1 бесплатного расклада: {left} дн.) "
            "— не прерывайте её сегодня!"
        ),
        # bundles & promo codes
        "btn_packs_menu": "📦 Пакеты раскладов (выгода до 30%)",
        "packs_menu_title": (
            "📦 Пакеты раскладов (Telegram Stars)\n\n"
            "• Ваш текущий баланс: {balance} раскл.\n"
            "• Расклады из пакета подходят для Да / Нет, Прошлое • Настоящее • Будущее "
            "и Выбор А / Б\n"
            "• Баланс не сгорает (премиум-разбор любви на 5 карт оплачивается отдельно)\n\n"
            "Выберите пакет ниже:"
        ),
        "bundle_paid_success": (
            "✅ Оплата подтверждена! {title}\n\n"
            "🎁 На баланс начислено +{credits} раскл.\n"
            "🔮 Текущий баланс: {balance} раскл.\n\n"
            "Используйте их в любое время через /spreads или /full_reading!"
        ),
        "btn_use_spreads": "🃏 Выбрать расклад",
        "btn_start_classic": "🔮 Полный расклад (3 карты)",
        "promo_usage": ("🎟 Отправьте промокод, чтобы получить бесплатные расклады:\n/promo ВАШКОД"),
        "promo_redeemed": (
            "🎉 Промокод {code} активирован!\n\n"
            "🎁 Начислено +{credits} раскл. на ваш баланс.\n"
            "🔮 Текущий баланс: {balance} раскл."
        ),
        "promo_err_invalid": "❗ Неверный формат промокода (3–32 латинские буквы или цифры).",
        "promo_err_not_found": "❌ Промокод не найден. Проверьте написание и попробуйте снова.",
        "promo_err_inactive": "⛔ Этот промокод больше не активен.",
        "promo_err_expired": "⏰ Срок действия промокода истёк.",
        "promo_err_already_used": "ℹ️ Вы уже активировали этот промокод.",
        "promo_err_exhausted": "⛔ Лимит активаций по этому промокоду исчерпан.",
        # follow-up clarifier card & quality feedback
        "btn_followup_cta": "✨ Доп. карта-уточнение ({price}★)",
        "btn_followup_skip": "▶️ Без вопроса ({price}★)",
        "followup_prompt": (
            "✨ Дополнительная карта-уточнение ({price}★)\n\n"
            "Напишите уточняющий вопрос к этому раскладу (до 300 символов) — "
            "например, «На чём мне сосредоточиться в ближайшую неделю?» — "
            "или нажмите кнопку ниже, чтобы вытянуть карту сразу:"
        ),
        "followup_cancelled": "Дополнительная карта-уточнение отменена.",
        "followup_not_found": "⚠️ Исходный расклад не найден. Вы можете сделать новый расклад через /spreads.",
        "followup_paid_title": "✨ *Оплата подтверждена! Доп. карта-уточнение*",
        "btn_fb_up": "👍 Полезно",
        "btn_fb_down": "👎 Неточно",
        "fb_thanks_up": "Спасибо! Рады, что расклад оказался полезным ✨",
        "fb_thanks_down": "Спасибо за обратную связь — она помогает делать расклады точнее.",
        "fb_not_found": "Расклад не найден.",
        "btn_fb_reason_generic": "💧 Слишком общо",
        "btn_fb_reason_offtopic": "🎯 Не про мой вопрос",
        "btn_fb_reason_other": "📝 Другое",
        "fb_reason_thanks": "Записали, спасибо.",
        "err_request_in_progress": "⏳ Ваш расклад уже готовится — пожалуйста, подождите несколько секунд.",
        "err_rate_limited": "⏳ Слишком много запросов на расклад. Попробуйте снова через {seconds} сек.",
        # language switcher & story cards (Sprint 13)
        "lang_menu_title": (
            "🌐 *Выбор языка интерфейса*\n\n"
            "Текущий язык: {current}\n"
            "Выбранный язык сохраняется для всех раскладов, карт и ежедневных напоминаний."
        ),
        "lang_saved": (
            "✅ Язык переключён на *Русский*. Настройка сохранится даже после перезапуска бота."
        ),
        "lang_invalid": "Неподдерживаемый выбор языка.",
        "btn_lang_ru": "🇷🇺 Русский",
        "btn_lang_en": "🇬🇧 English",
        "btn_story_card": "📸 Карточка для сторис",
        "btn_story_share": "📲 Поделиться с другом",
        "story_card_caption": (
            "📸 *Карточка дня для сторис готова!*\n\n"
            "Сохраняйте и делитесь в Instagram / Telegram Stories ✨"
        ),
        "story_card_need_draw": (
            "🔮 Сначала вытяните Карту дня (/draw), "
            "и сразу после этого можно создать картинку для сторис."
        ),
        "story_card_error": "Не удалось собрать карточку для сторис. Попробуйте ещё раз чуть позже.",
        # seasonal 2027 arcana, channel pick 1-2-3, public seal view & affiliate club (Sprint 14)
        "btn_arcana_2027": "✨ Мой Аркан 2027 + Прогноз",
        "btn_arcana_2027_buy": "⭐ Полный прогноз на 2027 ({price} Stars)",
        "btn_arcana_2027_share": "📲 Поделиться Арканом 2027",
        "arcana_2027_prompt": (
            "✨ *Мой Аркан 2027 года*\n\n"
            "Введите ваш день и месяц рождения в формате ДД.ММ (например, 14.03 или 05.11).\n"
            "Год не сохраняется — он не нужен для расчёта Старшего Аркана."
        ),
        "arcana_2027_invalid_dob": (
            "❗ Не удалось распознать дату. Напишите день и месяц в формате ДД.ММ, например `14.03`."
        ),
        "arcana_2027_cancelled": "Расчёт Аркана 2027 отменён. Вы можете вернуться к нему в любой момент через /arcana2027.",
        "arcana_2027_caption": (
            "✨ *Ваш Аркан 2027 года ({dob}): {card}*\n"
            "🔐 Код честности: #{seal}\n\n"
            "{teaser}\n\n"
            "Хотите разбор 4 сфер на весь 2027 год (Любовь, Деньги, Внутренний рост и Главный поворот)? 👇"
        ),
        "arcana_2027_upsell_text": (
            "⭐ *Полный прогноз на 2027 год (4 карты + ваш Аркан года)* стоит {price} Stars — без автосписаний и скрытых подписок."
        ),
        "year_2027_paid_title": "✨ *Оплата подтверждена! Личный прогноз на 2027 год ({dob})*",
        "year_2027_anchor_line": "🔑 Ведущий Аркан года: {card}",
        "pick_card_header": ("🃏 *Выбранная карта #{slot}: {card}*\n🔐 Код расклада: #{seal}"),
        "pick_card_cta_hint": "Хотите глубокий разбор вашей личной ситуации или расчёт Аркана 2027? 👇",
        "btn_pick_full": "🔮 Разбор моего вопроса ({label})",
        "reading_seal_line": "🔐 Печать честной колоды: #{seal}",
        "btn_share_view": "🔐 Показать подруге код этого расклада",
        "public_view_card": (
            "🔐 *Подтверждение честности расклада*\n\n"
            "• Формат: {spread}\n"
            "• Печать SHA-256: #{seal}\n"
            "• Дата: {date}\n\n"
            "🃏 *Выпавшие карты:*\n{cards}\n\n"
            "_Личный вопрос и текст толкования скрыты в целях приватности._"
        ),
        "public_view_not_found": (
            "🔍 Публичный чек по этому коду не найден. Вы можете вытянуть свой расклад прямо сейчас:"
        ),
        "invite_affiliate_block": (
            "\n\n⭐ *Клуб амбассадоров (Telegram Affiliate):*\n"
            "Ведёте канал или блог? Подключите официальную партнёрку в профиле этого бота и получайте процент Stars с каждой оплаты ваших читателей автоматически."
        ),
        # Sprint 15: Pair reading, Gift cards, Two-sided referral, Day-3 clarifier, Check-in, 48h, Weekly, Teaser
        "btn_pair_menu": "💞 Парный расклад «Зеркало связи» (Бесплатно)",
        "pair_mode_prompt": (
            "💞 *Зеркало связи — совместный расклад для двоих*\n\n"
            "Сначала вы тянете 2 карты со своего телефона, затем отправляете ссылку партнёру, "
            "подруге или коллеге. Когда второй человек откроет ссылку и вытянет свои 2 карты — "
            "общий разбор синергии откроется обоим.\n\n"
            "Выберите формат связи:"
        ),
        "btn_pair_love": "❤️ Любовь / пара",
        "btn_pair_friends": "🤝 Дружба",
        "btn_pair_work": "💼 Работа / партнёрство",
        "pair_topic_prompt": (
            "✍️ По желанию напишите общий вопрос или ваш контекст (до 300 символов) "
            "или сразу вытяните свои 2 карты:"
        ),
        "btn_pair_skip": "⚡ Пропустить и вытянуть 2 карты",
        "pair_cancelled": "Парный расклад отменён. Вы можете запустить его в любой момент через /pair.",
        "pair_creator_ready": (
            "💞 *Ваша половина зеркала готова ({mode})*\n\n"
            "{cards}\n\n"
            "{teaser}\n\n"
            "Отправьте приглашение второму человеку — как только он вытянет свои 2 карты, "
            "общая картина раскроется вам обоим! 👇"
        ),
        "btn_pair_share": "📲 Отправить ссылку партнёру / подруге",
        "pair_invite_card": (
            "💞 *{creator}* приглашает вас в парный Таро-расклад ({mode})\n\n"
            "Первые 2 карты уже вытянуты:\n{cards}\n\n"
            "Нажмите ниже, чтобы вытянуть свои 2 карты и увидеть вашу общую динамику 👇"
        ),
        "btn_pair_join": "🃏 Вытянуть мои 2 карты и открыть разбор",
        "pair_self_join_hint": (
            "⏳ Эта ссылка ждёт второго участника. Перешлите её партнёру или подруге:"
        ),
        "pair_not_found": "🔍 Парный расклад по этой ссылке не найден. Создайте новый через /pair.",
        "pair_already_done": (
            "💞 В этом парном раскладе уже приняли участие оба игрока. Вы можете создать свой через /pair!"
        ),
        "pair_synthesis_header": (
            "💞 *Зеркало связи ({mode})*\n"
            "{creator_name} и {partner_name}\n\n"
            "🃏 {creator_name}:\n{cards_a}\n\n"
            "🃏 {partner_name}:\n{cards_b}"
        ),
        "pair_creator_notify": (
            "🎉 *{partner_name}* вытянул(а) свои 2 карты в «Зеркале связи»!\n\n"
        ),
        "btn_pair_deep_buy": "🔮 Открыть глубокий разбор и риски на 3 мес ({price}★ обоим)",
        "pair_deep_header": (
            "✨ *Глубокий разбор пары открыт ({mode})*\n{creator_name} и {partner_name}"
        ),
        "pair_deep_partner_notify": (
            "✨ *{buyer_name}* открыл(а) расширенный разбор пары для вас обоих!"
        ),
        "pair_deep_already_unlocked": "✨ Расширенный разбор этого парного расклада уже открыт!",
        "btn_gift_menu": "🎁 Вытянуть карту поддержки другу",
        "gift_occasion_prompt": (
            "🎁 *Карта поддержки другу*\n\n"
            "Подарите близкому человеку тёплое послание по карте Таро бесплатно в 1 клик "
            "или оформите подарочный сертификат на полный расклад из 3 карт.\n\n"
            "Выберите повод:"
        ),
        "btn_gift_support": "🫂 Поддержка рядом",
        "btn_gift_exam": "🎯 Удача перед важным шагом",
        "btn_gift_new_year": "✨ Новогоднее напутствие",
        "btn_gift_smile": "🌷 Просто порадовать",
        "gift_recipient_prompt": ("✍️ Напишите имя друга (например, Аня) или нажмите «Пропустить»:"),
        "btn_gift_skip_name": "⚡ Пропустить имя",
        "gift_cancelled": "Создание подарочной карты отменено. Команда /gift всегда под рукой.",
        "gift_ready_free": (
            "🎁 *Карта поддержки для «{recipient}» готова!*\n"
            "Повод: {occasion}\n"
            "🃏 Карта: {card}\n\n"
            "{message}\n\n"
            "Перешлите карту другу по кнопке ниже или подарите к ней полный расклад из 3 карт:"
        ),
        "gift_ready_paid": (
            "🎁 *Подарочный сертификат для «{recipient}» оплачен!*\n"
            "Когда друг откроет ссылку, он получит карту и +1 бесплатный полный расклад.\n"
            "🃏 Карта: {card}\n\n"
            "{message}\n\n"
            "Перешлите подарок другу по кнопке ниже 👇"
        ),
        "btn_gift_share": "📲 Отправить открытку другу",
        "btn_gift_buy_cert": "⭐ Подарить ещё и полный расклад (+1 бонус, {price}★)",
        "gift_received_header": (
            "🎁 *Подарок по Таро от {sender} для {recipient}*\n"
            "Повод: {occasion}\n"
            "🃏 Ваша карта: {card}"
        ),
        "gift_received_bonus": (
            "\n\n🎉 Подарочный сертификат активирован: на ваш баланс начислен +1 бесплатный полный расклад!"
        ),
        "gift_sender_preview_note": (
            "\n\n_Предпросмотр отправителя: перешлите эту ссылку другу, чтобы он забрал открытку._"
        ),
        "gift_already_claimed": "🎁 Этот подарок уже был открыт. Вытяните собственный расклад ниже:",
        "gift_not_found": "🔍 Подарочная открытка не найдена. Вытяните свою карту дня ниже:",
        "referral_invited_bonus_note": (
            "🎁 Бонус по приглашению: вам начислена +1 бесплатная уточняющая карта к полному раскладу!"
        ),
        "streak_day3_bonus": "✨ Награда за серию 3 дня: +1 бесплатная уточняющая карта!",
        "followup_free_prompt": (
            "🎁 *У вас есть бесплатная уточняющая карта!*\n\n"
            "Напишите вопрос к предыдущему раскладу (до 300 символов) или нажмите кнопку ниже — бесплатно:"
        ),
        "btn_followup_free_skip": "🎁 Вытянуть уточняющую карту бесплатно",
        "followup_free_title": "🎁 *Бесплатная уточняющая карта*",
        "evening_checkin_push": (
            "🌙 *Вечерняя сверка дня*\n\nКак сегодня проигралась ваша Карта дня ({card})?"
        ),
        "btn_checkin_hit": "🎯 В точку",
        "btn_checkin_partial": "🤔 Частично",
        "btn_checkin_miss": "🤷 Мимо",
        "checkin_reply_hit": (
            "🎯 Зафиксировали совпадение! Такой дневник тренирует точность взгляда. "
            "Можно сохранить карточку дня для сторис или задать личный вопрос картам:"
        ),
        "checkin_reply_partial": (
            "🤔 Принято! Иногда карта раскрывается за пару дней — "
            "расклад на 3 карты помогает точнее увидеть скрытый поворот."
        ),
        "checkin_reply_miss": (
            "🤷 Спасибо за честную отметку — Таро точнее всего работает в связке с конкретным личным вопросом."
        ),
        "reengage_push_text": (
            "🔮 Давно не сверялись с картами? Свежая Карта дня уже ждёт — поможет спокойно навести фокус."
        ),
        "btn_reengage_open": "🃏 Открыть Карту дня",
        "btn_weekly_wrapped": "🌀 Мой итог недели (7 карт)",
        "weekly_need_more_cards": (
            "🌀 *Итог недели (Таро-Wrapped)*\n\n"
            "Откройте Карту дня минимум в {min_cards} разных дня, чтобы собрать ваш архетип недели и постер.\n"
            "Сейчас собрано: {count}/{min_cards} карт."
        ),
        "weekly_caption": (
            "🌀 *Ваш итог недели ({week})*\n"
            "Ведущий архетип: {archetype} ({count} карт)\n\n"
            "{summary}"
        ),
        "btn_weekly_share": "📲 Поделиться итогом недели",
        "teaser_paywall_header": ("🔮 *Ваши {count} карт уже вытянуты — превью до разблокировки*"),
        "teaser_first_glimpse": "✨ Сигнал 1-й карты ({card}): {glimpse}",
        "teaser_paywall_footer": (
            "👇 Откройте полный персональный разбор всех карт через инвойс ниже "
            "или пригласите 1 друга, чтобы получить +1 расклад бесплатно:"
        ),
        "btn_teaser_invite": "🎁 Пригласить друга и получить +1 расклад",
        # Sprint 18: 30-sec Stars guide & post-purchase bundle upsell
        "btn_stars_guide": "❓ Как купить Stars за 30 сек",
        "btn_stars_guide_packs": "📦 Пакеты раскладов со скидкой",
        "stars_guide_text": (
            "⭐ *Как купить Telegram Stars за 30 секунд*\n\n"
            "1. Нажмите кнопку оплаты прямо в счёте — Telegram предложит мгновенно пополнить Stars "
            "через Apple Pay / Google Pay или банковскую карту.\n"
            "2. Без комиссии магазинов приложений: через @PremiumBot или fragment.com — "
            "звёзды сразу появятся на вашем балансе Telegram.\n"
            "3. Неиспользованные Stars остаются на вашем аккаунте Telegram и не сгорают.\n\n"
            "Никаких скрытых подписок и автосписаний — вы платите только за нужные расклады."
        ),
        "post_purchase_upsell_text": (
            "💡 *Совет для следующего вопроса:*\n\n"
            "Если на балансе Telegram осталась сдача в Stars, пакет раскладов экономит до {disc10}%:\n"
            "• 3 расклада — {price3}★ (-{disc3}%)\n"
            "• 10 раскладов — {price10}★ (-{disc10}%)\n\n"
            "Кредиты не сгорают, подходят для Да/Нет, 3 карт и Выбора А/Б — без подписок и автосписаний."
        ),
        "btn_upsell_pack_3": "📦 Пакет 3 расклада — {price}★ (-{disc}%)",
        "btn_upsell_pack_10": "💎 Пакет 10 раскладов — {price}★ (-{disc}%)",
    },
}

_DEFAULT_LANG = "en"
_SUPPORTED = set(_TEXTS.keys())
SUPPORTED_LANGUAGES: tuple[str, ...] = ("ru", "en")

# Process-local cache of persisted manual language overrides: user_id -> "ru" | "en".
# Hydrated on startup via database.load_user_languages_from_db() and updated live by /lang.
_USER_LANG_CACHE: dict[int, str] = {}


def normalize_lang_code(code: str | None) -> str | None:
    """Normalize a language code ('ru', 'en-US', etc.) to 'ru' or 'en', or None."""
    if not code:
        return None
    short = code.strip()[:2].lower()
    return short if short in _SUPPORTED else None


def set_cached_user_lang(user_id: int, lang: str | None) -> None:
    """Set or clear an explicit manual language override in the in-memory cache."""
    if user_id <= 0:
        return
    normalized = normalize_lang_code(lang)
    if normalized is None:
        _USER_LANG_CACHE.pop(user_id, None)
    else:
        _USER_LANG_CACHE[user_id] = normalized


def get_cached_user_lang(user_id: int) -> str | None:
    """Return cached manual language override for user_id, or None."""
    return _USER_LANG_CACHE.get(user_id)


def load_user_lang_cache(mapping: dict[int, str]) -> int:
    """Replace the in-memory manual language cache from persisted DB rows."""
    _USER_LANG_CACHE.clear()
    loaded = 0
    for uid, code in mapping.items():
        normalized = normalize_lang_code(code)
        if uid > 0 and normalized is not None:
            _USER_LANG_CACHE[int(uid)] = normalized
            loaded += 1
    return loaded


def clear_user_lang_cache() -> None:
    """Clear all entries from the in-memory manual language cache (used in tests)."""
    _USER_LANG_CACHE.clear()


def t(key: str, lang: str | None = None, **kwargs: str) -> str:
    """Return localised text for key. Falls back to English."""
    code = (lang or _DEFAULT_LANG)[:2].lower()
    if code not in _SUPPORTED:
        code = _DEFAULT_LANG
    text = _TEXTS[code].get(key) or _TEXTS[_DEFAULT_LANG].get(key, key)
    return text.format(**kwargs) if kwargs else text


def lang_from_user(user: object) -> str:
    """Extract effective language code for an aiogram User, honoring /lang overrides first."""
    raw_id: object = getattr(user, "id", None)
    if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0:
        override = _USER_LANG_CACHE.get(raw_id)
        if override is not None:
            return override
    raw_code: object = getattr(user, "language_code", None)
    if isinstance(raw_code, str) and raw_code.strip():
        return raw_code.strip()[:2].lower()
    return _DEFAULT_LANG
