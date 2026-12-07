"""Connect YOUR Telegram account once, so finished videos go to your group in full quality (up to 2 GB).
No bot is needed for this.

1. Open https://my.telegram.org -> API development tools -> create an app (any name).
   Copy "App api_id" and "App api_hash".
2. Run Telegram_login.bat (or: python studio\\tg_login.py) and answer the questions:
   api_id, api_hash, phone number, the login code Telegram sends to your app (and 2FA password if set).
3. Pick the group (and, in a group with topics, the topic) where the videos should go.
   Enter = Saved Messages. To choose another group later: python studio\\tg_login.py --group

The session is saved to cache\\tg_user.session (never commit or share it: it is a login to your account).
telegram.json keeps api_id, api_hash, target_chat and target_topic (it is gitignored).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG_FILE = ROOT / "telegram.json"
SESSION = ROOT / "cache" / "tg_user"


def ask(prompt):
    return input(prompt).strip()


def pick_target(client, cfg):
    from telethon.tl.functions.messages import GetForumTopicsRequest
    groups = [d for d in client.get_dialogs(limit=300) if d.is_group or d.is_channel]
    print("\nVideolar qayerga yuborilsin? / Куда отправлять видео?")
    print("  0. Saved Messages (Избранное)")
    for i, d in enumerate(groups, 1):
        kind = "forum" if getattr(d.entity, "forum", False) else ("kanal" if d.is_channel and not d.is_group else "guruh")
        print(f"  {i}. {d.name}  [{kind}]")
    n = ask("Raqam / номер (Enter = 0): ")
    if not n or n == "0":
        cfg["target_chat"] = "me"
        cfg.pop("target_topic", None)
        return "me", None
    d = groups[int(n) - 1]
    cfg["target_chat"] = d.id
    cfg.pop("target_topic", None)
    if getattr(d.entity, "forum", False):
        res = client(GetForumTopicsRequest(peer=d.entity, offset_date=None, offset_id=0, offset_topic=0, limit=100))
        topics = [t for t in res.topics if getattr(t, "title", None)]
        print("\nMavzu / тема:")
        for i, t in enumerate(topics, 1):
            print(f"  {i}. {t.title}")
        n = ask("Raqam / номер (Enter = General): ")
        if n:
            cfg["target_topic"] = topics[int(n) - 1].id
    return d.entity, cfg.get("target_topic")


def main():
    from telethon.sync import TelegramClient

    cfg = json.loads(CFG_FILE.read_text(encoding="utf-8")) if CFG_FILE.exists() else {}
    if not cfg.get("api_id") or "--new" in sys.argv:
        print("my.telegram.org -> API development tools sahifasidagi qiymatlar / значения со страницы my.telegram.org:")
        cfg["api_id"] = int(ask("api_id: "))
        cfg["api_hash"] = ask("api_hash: ")
        CFG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    SESSION.parent.mkdir(exist_ok=True)
    client = TelegramClient(str(SESSION), cfg["api_id"], cfg["api_hash"])
    client.start()  # asks for phone number, login code and 2FA password in this window
    me = client.get_me()
    print(f"\nTayyor / Готово: {me.first_name} (id {me.id})")
    if cfg.get("owner_id") and me.id != int(cfg["owner_id"]):
        print("Diqqat: bu akkaunt telegram.json dagi owner_id bilan bir xil emas.")
    if "--group" in sys.argv or "target_chat" not in cfg:
        target, topic = pick_target(client, cfg)
        CFG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    else:
        target, topic = client.get_input_entity(cfg["target_chat"]), cfg.get("target_topic")
    client.send_message(target, "✅ Highlight Studio: tayyor videolar shu yerga keladi / готовые видео будут приходить сюда.",
                        reply_to=topic)
    client.disconnect()
    print("Sinov xabari yuborildi / тестовое сообщение отправлено. Oynani yopishingiz mumkin.")


if __name__ == "__main__":
    main()
