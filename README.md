# csdemo — CS2 highlight video studio

> 🇺🇿 O'zbekcha asosiy, pastda qisqa 🇬🇧 English summary bor.

CS2 demo (`.dem`) faylidan sizning eng yaxshi lahzalaringizni (Ace, 4K, 3K, clutch, pistol raund)
avtomatik topadi, CS2'ni **HLAE** orqali ochib o'yinchi ko'zidan yozib oladi va **ffmpeg** (NVIDIA NVENC)
bilan tayyor highlight video va montaj yig'adi: musiqa, sarlavha, o'yinchi kartasi, slow-motion,
osmon/smoke rangi, x-ray, skinlar va h.k. Hammasi o'z kompyuteringizda, brauzerdagi mahalliy sahifa
(**Highlight Studio**, `http://localhost:8765`) orqali boshqariladi.

> ⚠️ **Loyiha hali ishlab chiqilmoqda (work in progress).** Asosiy yo'l (demo → yozish → video) ishlaydi,
> lekin ba'zi kamchiliklar va cheklovlar bor (pastdagi "Ma'lum kamchiliklar" bo'limiga qarang).
> Bir kishining kompyuteri uchun yozilgan, shuning uchun boshqa kompyuterda biroz sozlash kerak bo'lishi mumkin.

---

## Imkoniyatlar

- **Matchlar ro'yxati**: `demos\`, CS2 `replays\`, `Downloads` papkalaridagi demolar; Faceit / Premier /
  Matchmaking va xarita bo'yicha filtr; demo yuklash; fon rejimida tahlil. `.dem.zst` ham avtomatik ochiladi.
- **Avto highlightlar**: Ace / 4K / 3K / clutch / pistol raund kartochkalari yoki killarni qo'lda tanlash
  (har bir kill uchun slowmo, silkinish effekti).
- **Video sozlamalari**: 720p/1080p/1440p, 60/120 FPS, gorizontal yoki vertikal (Shorts/Reels),
  HUD rejimlari (to'liq / faqat killfeed / yo'q), x-ray, ovozli chat, musiqa (`music\` papkasi),
  osmon rangi (`mirv_sky`), smoke rangi (`mirv_colors`), Steam avatarli o'yinchi kartasi, o'z brendingiz
  (`branding\`), kinematik intro, dushman ko'zidan (enemy POV) ko'rsatish, kill orasidagi bo'sh joylarni kesish.
- **Skinlar** (ixtiyoriy, DemoTools2 bilan): pichoq, qo'lqop va qurol skinlarini tanlash sahifasi.
- **Kliplar** sahifasi: tayyor videolar, rasmchalar, teglar bo'yicha filtr.
- **Navbat (batch)**: bir yo'la ko'p demodan video qilish (`studio\batch.py --watch`), progress sahifada.
- **Faceit**: match tarixini sinxronlash (Faceit API kaliti bilan).
- **Match statistikasi** (match sahifasidagi tablar): jadval (K/D/A, K/D, KPR, ADR, HS%, KAST va HLTV 2.0 ga
  yaqin reyting; otishma, klatch/kirish, taktika ustunlari), **2D replay** (raund bo'yicha, o'yinchilar, granatalar,
  bomba, killar), raundlar (sabab, xarid turi, pul), killar, klatchlar, duellar, birinchi killar, issiqlik xaritasi.
  Hammasi demodan hisoblanadi; radar rasmlari CS2'ning o'z fayllaridan (`pak01_dir.vpk`) olinadi, hech narsa yuklab
  olinmaydi. Super montaj killarida ham "2D" tugmasi bor.
- **Super montaj**: 18 ta shablon (qo'shiq + momentlar). Har bir momentning qoidasi bor (masalan "AWP yoki
  SSG headshot"), barcha matchlaringizdan mos kill topilib, "eng yaxshi / yaxshi / maqbul" deb baholanadi va
  kill aynan qo'shiqning urg'usiga tushadigan qilib qirqiladi. Qo'shiqni `music\` ga shablon nomi bilan qo'ying
  (masalan `Billie Jean.mp3`); ritm qo'shiqdan avtomatik topiladi, qo'lda ham tuzatsa bo'ladi.
  Shablonlar: `templates\templates.json`, qoidalar: `studio\montage.py` (`RULES`).
- **Til: o'zbekcha yoki ruscha.** Chap pastdagi `UZ | RU` tugmasi (yoki Sozlamalar → Til). Sahifa ham,
  video ichidagi sarlavhalar ham tanlangan tilda bo'ladi. Ace hamma tilda shunchaki **ACE** deb yoziladi.
- **Telegram'ga avtomatik yuborish**: tayyor videolar o'z akkauntingiz orqali guruhingizga to'liq sifatda
  ketadi. Bot shart emas (pastdagi "Telegram'ga yuborish" bo'limi).
- Eski oddiy CLI skriptlar ham bor: `find_highlights.py` → `make_hlae_cfg.py` → `render.py`.

---

## Talablar

| Nima | Versiya (sinalgan) | Qayerdan |
|---|---|---|
| **Windows 10/11** (64-bit) | Windows 11 | — (HLAE faqat Windows'da ishlaydi) |
| **NVIDIA GPU** (NVENC) | RTX 4060 | Kodlash `h264_nvenc` bilan. AMD/Intel uchun pastdagi eslatmaga qarang |
| **Steam + Counter-Strike 2** | — | https://store.steampowered.com/about/ , CS2: https://store.steampowered.com/app/730/ |
| **Python** | 3.13 (3.11+ bo'lsa bo'ladi) | https://www.python.org/downloads/windows/ (o'rnatishda "Add to PATH" ni belgilang) |
| Python kutubxonalari | demoparser2 0.42, Pillow 13, zstandard 0.25 | `pip install -r requirements.txt` |
| **ffmpeg** (NVENC bilan, "full" build) | 9.1 (gyan.dev) | `winget install Gyan.FFmpeg` yoki https://www.gyan.dev/ffmpeg/builds/ |
| **HLAE** (Half-Life Advanced Effects) | 2.193.2 | https://github.com/advancedfx/advancedfx/releases (rasmiy sayt: https://www.advancedfx.org/) |
| CS Demo Manager (ixtiyoriy) | 3.21.1 | https://cs-demo-manager.com/ — demolarni ko'rish/yuklab olish uchun qulay |
| DemoTools2 (ixtiyoriy, skinlar uchun) | V2.1 | https://github.com/janglijoshi/DemoTools2/releases (`DemoTools2.dll` ni `tools\DemoTools2\` ga qo'ying) |
| Brauzer | istalgan zamonaviy | Highlight Studio sahifasi uchun |

Kompyuter: 16 GB+ RAM, SSD tavsiya etiladi. Xom yozuvlar juda ko'p joy egallaydi
(`recordings\` bir necha o'n GB bo'lishi mumkin), shuning uchun bo'sh disk joyi kerak.

Interfeys tili: **o'zbekcha**.

---

## O'rnatish (qadamma-qadam)

1. **Steam va CS2** ni o'rnating, Steam'ga kiring. CS2'ni kamida bir marta oddiy ishga tushiring.
2. **Python** ni o'rnating (PATH ga qo'shilgan bo'lsin). Tekshirish: `python --version`.
3. **ffmpeg**:
   ```powershell
   winget install Gyan.FFmpeg
   ```
   Yangi terminal ochib tekshiring: `ffmpeg -version`.
4. **Repo'ni yuklab oling**:
   ```powershell
   git clone https://github.com/Muhammadrizo04/cs_demo.git
   cd cs_demo
   ```
5. **Python kutubxonalari**:
   ```powershell
   pip install -r requirements.txt
   ```
6. **HLAE**: releases sahifasidan `hlae_x_y_z.zip` ni yuklab, ichidagini `tools\hlae\` papkasiga oching
   (shunda `tools\hlae\HLAE.exe` va `tools\hlae\x64\AfxHookSource2.dll` bo'lishi kerak).
   ffmpeg birinchi yozishda `tools\hlae\ffmpeg\bin\` ga avtomatik nusxalanadi.
7. **(Ixtiyoriy) DemoTools2**: https://github.com/janglijoshi/DemoTools2/releases dan `DemoTools2.dll` (V2.1) ni yuklab, `tools\DemoTools2\` ga qo'ying. Sozlamalarda "Skinlar"
   yoqilsa, CS2'ga `mirv_loadlibrary` orqali yuklanadi. Kerak bo'lmasa, bu qadamni tashlab keting.
8. **O'z sozlamalaringiz**: `config.example.json` ni `config.json` ga nusxalang va to'ldiring
   (pastdagi bo'limga qarang):
   ```powershell
   copy config.example.json config.json
   notepad config.json
   ```
9. **(Ixtiyoriy) Faceit**: https://developers.faceit.com/ da ilova yaratib, server-side API kalitini oling va
   `faceit_key.txt` fayliga (loyiha ildiziga) bitta qator qilib yozing. Bu fayl git'ga tushmaydi.
10. **Ishga tushirish**: `Studio.bat` ni ikki marta bosing → brauzerda http://localhost:8765 ochiladi.
    To'xtatish: `Studio_stop.bat`.

---

## ⚙️ O'zingizga moslash: nimani o'zgartirish kerak

Repo'da hech qanday shaxsiy ma'lumot yo'q. Ishlatish uchun quyidagilarni **o'zingiznikiga** o'zgartiring:

### 1. `config.json` (asosiy joy)

```json
{
  "steamid64": "7656119XXXXXXXXXX",
  "player_name": "SizningNikingiz",
  "faceit_nick": "SizningFaceitNikingiz",
  "brand_name": "SIZNING BRENDINGIZ",
  "cs2_dir": "",
  "extra_demo_dirs": ["E:\\MeningDemolarim"]
}
```

| Kalit | Nima | Qayerdan olish |
|---|---|---|
| `steamid64` | **Eng muhimi.** Videolar shu ID'ning killari bo'yicha qilinadi | 17 xonali raqam, `7656119...`. Steam profilingiz → URL'da, yoki https://steamid.io/ ga profil havolasini qo'ying |
| `player_name` | O'yindagi nikingiz (sarlavha va karta uchun) | — |
| `faceit_nick` | Faceit niki (faqat Faceit match ro'yxati uchun) | faceit.com profilingiz |
| `brand_name` | O'yinchi kartasi / watermarkdagi yozuv | istalgan matn |
| `cs2_dir` | CS2 papkasi. **Bo'sh qoldirsangiz avtomatik topiladi** (Steam kutubxonalaridan) | Masalan `D:\\SteamLibrary\\steamapps\\common\\Counter-Strike Global Offensive` (JSON'da `\\` ikki marta) |
| `extra_demo_dirs` | Demolar qidiriladigan qo'shimcha papkalar | `demos\`, CS2 `replays\` va `Downloads` baribir qidiriladi |

### 2. Highlight Studio → "Sozlamalar" sahifasi
Birinchi ishga tushirishda qiymatlar `config.json` dan olinadi, keyin sahifada o'zgartirsangiz
`studio_settings.json` ga saqlanadi (bu fayl ham git'ga tushmaydi). U yerda SteamID64, brend nomi, logo,
musiqa, sifat va boshqalarni o'zgartirish mumkin. **Eslatma:** `studio_settings.json` mavjud bo'lsa,
undagi `my_steamid` `config.json` dagidan ustun turadi.

### 3. Boshqa shaxsiy narsalar
- `faceit_key.txt` — o'zingizning Faceit API kalitingiz (hech kimga bermang, git'ga qo'shmang).
- `music\` — o'z musiqangiz (mp3). Mualliflik huquqiga e'tibor bering.
- `branding\` — o'z logotipingiz (png).
- `tools\DemoTools2\DemoTools2.cfg` — skin tanlovlaringiz (Skinlar sahifasida tanlanadi).

### 4. Boshqa GPU (AMD / Intel) bo'lsa
Kod NVIDIA `h264_nvenc` ni ishlatadi. AMD uchun `h264_amf`, Intel uchun `h264_qsv`, GPU'siz `libx264`
ga almashtiring: `studio\core.py` (`h264_nvenc` qidiring, 3 joy), `render.py` va `make_hlae_cfg.py`.
`-preset p6`/`-rc vbr` kabi NVENC parametrlarini ham mos ravishda o'zgartirish kerak bo'ladi.

---

## Ishlatish

### Highlight Studio (tavsiya)
1. `Studio.bat` → http://localhost:8765
2. **Matchlar**: demoni tanlang (yoki yuklang). Tahlil tugagach match sahifasi ochiladi.
3. "Butun o'yinni yozish" / "Raundni yozish" / "Montaj yaratish" ni tanlang, highlight kartalarini yoki killarni belgilang.
4. Sozlamalarni tanlab **"Video yaratish"** ni bosing. CS2 o'zi ochiladi, yozadi va yopiladi.
   **Yozish paytida CS2 oynasiga tegmang.**
5. Tayyor video `output\` papkasida va **Kliplar** sahifasida.

### Ko'p demo bir yo'la (batch)
```powershell
python studio\batch.py            # hamma demolar
python studio\batch.py --watch    # to'xtamay yangi demolarni ham oladi
```
Natija: `videos\<sana xarita hisob>\kills\` va `\highlights\`. Progress Studio'dagi **Navbat** sahifasida.
`studio\watchdog.py` batch va serverni qayta ishga tushirib turadi (`videos\STOP` fayli ikkalasini to'xtatadi).

### Telegram'ga yuborish (botsiz, faqat api_id + api_hash)
Tayyor bo'lgan har bir video (`output\`, `videos\...\kills|highlights`) avtomatik Telegram guruhingizga
(yoki forum guruhdagi mavzuga, yoki Saved Messages'ga) yuboriladi. Video **o'z akkauntingiz** orqali,
siqilmasdan (2 GB gacha) ketadi. Bot ham, BotFather ham kerak emas.

1. Kutubxonani o'rnating:
   ```powershell
   pip install telethon cryptg
   ```
2. https://my.telegram.org ga telefon raqamingiz bilan kiring → **API development tools** → istalgan nom
   bilan ilova yarating. **App api_id** va **App api_hash** ni ko'chirib oling.
3. Videolar tushadigan guruh yarating (yoki borini oling). Mavzuli (forum) guruh bo'lsa, masalan "cs demo"
   mavzusini oching.
4. `Telegram_login.bat` ni ishga tushiring va savollarga javob bering: api_id, api_hash, telefon raqam,
   Telegram ilovangizga kelgan kod (2FA paroli bo'lsa, u ham). Keyin ro'yxatdan guruhni raqami bilan,
   forum bo'lsa mavzuni ham tanlaysiz. Guruhga sinov xabari keladi.
5. `Studio.bat` endi yuboruvchini ham ishga tushiradi (`studio\telegram_bot.py`). Shundan keyin tayyor
   bo'lgan har bir yangi video o'zi guruhga ketadi. Jurnal: `videos\telegram_log.txt`.

Boshqa guruhni tanlash uchun: `Telegram_login.bat --group`. Hammasi `telegram.json` da saqlanadi:
```json
{"api_id": 1234567, "api_hash": "…", "target_chat": -1001234567890, "target_topic": 274}
```
`telegram.json` va `cache\tg_user.session` git'ga tushmaydi. **Ularni hech kimga bermang**: session fayli
akkauntingizga kirish kaliti hisoblanadi. api_hash ham sir saqlanadi.

*Ixtiyoriy, bot bilan:* `telegram.json` ga `"token"` (BotFather) va `"owner_id"` (sizning Telegram ID) qo'shsangiz,
botga `/hammasi`, `/holat`, `/videolar`, `/yubor N` buyruqlarini yozish mumkin bo'ladi. Akkaunt ulanmagan bo'lsa,
bot videoni o'zi yuboradi, lekin 50 MB chegarasi sababli siqib yuboradi.

### Oddiy CLI (eski yo'l)
```powershell
python find_highlights.py DEMO.dem --player SizningNikingiz   # highlights.json
python make_hlae_cfg.py --launch                              # CS2 ochilib, yozib, yopiladi
python render.py                                              # output\ ichida kliplar + montage.mp4
```
Foydali: `--min-kills 4`, `make_hlae_cfg.py --only 03,07`, `--window-mode sw`, `render.py --no-montage`.

---

## Papkalar

```
config.example.json   shablon -> config.json (sizniki, git'da yo'q)
local_config.py       config.json ni o'qiydi, CS2 papkasini topadi
Studio.bat / Studio_stop.bat
studio/
  server.py           mahalliy veb-server (port 8765)
  core.py             tahlil, HLAE bilan yozish, ffmpeg bilan montaj, skinlar
  batch.py            ko'p demo uchun navbat
  watchdog.py         batch/serverni kuzatuvchi
  faceit.py           Faceit match tarixi
  web/index.html      sahifa
  make_previews*.py   sozlamalar uchun namuna rasmlar (dev skriptlar)
find_highlights.py, make_hlae_cfg.py, render.py   oddiy CLI
demos/ recordings/ output/ videos/ cache/          avtomatik yaratiladi, git'da yo'q
music/ branding/                                   sizning fayllaringiz
tools/hlae/ tools/DemoTools2/                      o'zingiz yuklab qo'yasiz
```

---

## Qanday ishlaydi (qisqacha)

1. **demoparser2** `.dem` dagi `player_death` voqealarini o'qiydi, raundlar bo'yicha highlightlarni topadi.
2. CS2 uchun `.cfg` yoziladi: HLAE `mirv_cmd addAtTick` bilan kerakli tickka o'tadi (`demo_gototick`),
   o'yinchi ko'ziga o'tadi (`spec_player <user_id+1>`, `spec_mode 2`), `mirv_streams` bilan video + audio yozadi.
3. CS2 HLAE orqali (`-insecure`) ishga tushiriladi, yozib bo'lgach `quit` qiladi.
4. ffmpeg kliplarni kesadi, effekt, karta, musiqa qo'shadi va NVENC bilan kodlaydi.

> HLAE va DLL'lar CS2'ni faqat `-insecure` rejimida ishga tushiradi (VAC serverlarga ulanib bo'lmaydi).
> Bu faqat demo ko'rish/yozish uchun. Oddiy o'yin uchun CS2'ni Steam'dan odatdagidek oching.

---

## Ma'lum kamchiliklar

- Faqat **Windows + NVIDIA** da sinalgan; boshqa GPU uchun kodni qo'lda o'zgartirish kerak.
- **Yozish real vaqtda** ketadi va ekranni band qiladi: yozish paytida kompyuterdan foydalanib bo'lmaydi.
- **Skinlar**: qurol skinlari demo ~25 soniya o'ynagandan keyin ko'rinadi, shuning uchun skinli yozuv sekinroq.
  Hammaga pichoq/qo'lqop berish o'zingizning pichoq/qo'lqopingizni buzadi, shuning uchun boshqalarga faqat qurol.
  `cl_paintkit_override` demolarda ishlamaydi.
- **Faceit demo yuklab olish** avtomatik emas: Faceit Downloads API ruxsati kerak (oddiy kalit 404 qaytaradi).
  Demolarni qo'lda (Faceit sahifasidagi "Watch demo") yuklab, `demos\` ga qo'ying. Eski demolar Faceit'dan o'chiriladi.
- Ba'zi eski CS2 build demolari (masalan 14192/14195) CS2'ning o'zini qulatadi — bu vositalarga bog'liq emas.
- `mirv_sky` bilan faqat osmon rangini o'zgartirish ishlaydi; boshqa skybox material ishlamadi.
- "TrueView" yozuvi har demo yuklangandan keyin yashiriladi; ba'zan bir lahza ko'rinib qolishi mumkin.
- Bir raunddagi ustma-ust kliplar uchun CS2 bir necha marta ochilib-yopiladi (normal holat).
- "Bo'sh joylarni kesish" (cut_gaps) yoqilganda video tezroq tuyulishi mumkin.
- `watchdog.py` Windows Task Scheduler'ga qo'shilmagan: kompyuter qayta yoqilsa, qo'lda ishga tushiring.
- Avtomatik testlar yo'q. Sahifa o'zbek va rus tilida (ingliz tili yo'q).
- CS2 yangilanishlari HLAE'ni buzishi mumkin — unda HLAE'ning yangi versiyasini o'rnating.

---

## 🇬🇧 English summary

**csdemo** finds your best moments (Ace/4K/3K/clutch) in a CS2 demo, records them in-game from your POV
through **HLAE**, and renders finished highlight videos/montages with **ffmpeg** (NVIDIA NVENC), all from a
local web UI ("Highlight Studio", `http://localhost:8765`, Uzbek or Russian UI: `UZ | RU` switch). **Work in progress**; see the known
issues above (Windows + NVIDIA only, real-time recording, skins via the optional third-party DemoTools2 DLL (https://github.com/janglijoshi/DemoTools2),
no automatic FACEIT demo download).

**Requirements:** Windows 10/11, NVIDIA GPU, Steam + CS2, Python 3.11+ (`pip install -r requirements.txt`:
demoparser2, Pillow, zstandard), ffmpeg full build (`winget install Gyan.FFmpeg`),
HLAE 2.193+ (https://github.com/advancedfx/advancedfx/releases) unzipped to `tools\hlae\`.

**Make it yours:** copy `config.example.json` to `config.json` and set `steamid64` (your 17-digit SteamID64;
videos are built around this player's kills), `player_name`, `faceit_nick`, `brand_name`,
`cs2_dir` (leave empty to auto-detect from your Steam libraries) and `extra_demo_dirs`.
Optional: `faceit_key.txt` with your FACEIT Data API key, your own music in `music\` and logo in `branding\`.
Settings changed in the UI are saved to `studio_settings.json` (not committed). For AMD/Intel GPUs replace
`h264_nvenc` with `h264_amf` / `h264_qsv` / `libx264` in `studio/core.py`, `render.py`, `make_hlae_cfg.py`.

**Telegram (no bot needed):** `pip install telethon cryptg`, get api_id/api_hash at https://my.telegram.org,
run `Telegram_login.bat`, log in and pick the group/topic; every finished video is then uploaded there in full
quality from your own account. `telegram.json` and `cache\tg_user.session` are private and never committed.

Run `Studio.bat`, pick a demo, choose highlights, press "Video yaratish". Don't touch the CS2 window while it records.

Not affiliated with Valve, FACEIT or csdemo.uz. Use HLAE/DLL tools only with CS2 in `-insecure` mode for demo playback.
