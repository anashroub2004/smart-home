# عقد البيانات (Data Contract)

هذا الملف هو **المرجع الوحيد** لشكل البيانات بين: الـ Pi، المحاكي، تطبيق الويب، والذكاء الاصطناعي.
أي تغيير هنا يجب أن ينعكس في: `web/lib/contract.ts` و `pi/firebase_writer.py` (و `pi/sim_house.py`).

القاعدة: **الويب يكتب فقط في** `/commands` و `/ai_pause` و `/prefs` و `/suggestions/{id}/response` و `/alerts/{id}/ack` و `/config` و `/camera_live/{uid}` (`ask` و`asked_at` فقط).
كل شيء آخر يكتبه الـ Pi (أو المحاكي). كل الأوقات **ms منذ 1970 (UTC)**.

## مسارات Firebase Realtime Database

| المسار | من يكتب | الوصف |
|---|---|---|
| `/config` | الويب (owner) | الغرف والأجهزة والعتبات والمشاهد — مصدر رسم الواجهة. كل تعديل يزيد `version`. `seed` = رقم نسخة `docs/seed.json` التي بُني منها؛ عندما يرتفع رقم الـ seed يُضيف الـ Pi/المحاكي الغرف والأجهزة الجديدة فقط (بلا مسح) |
| `/home_state` | Pi | الحالة الحية: الغرف، الأجهزة، الطاقة، الباب، المشهد الحالي |
| `/nodes/{node}` | Pi | `online`, `last_seen`, `config_version` (آخر نسخة config أكّدتها العقدة), `rssi` |
| `/commands/{device}` | الويب ← Pi | أمر واحد معلّق لكل جهاز |
| `/events/{pushId}` | Pi فقط | سجل كامل لكل عملية في البيت (شاشة History) |
| `/alerts/{pushId}` | Pi | ما يظهر في شاشة Activity، و`critical` يفتح شاشة التنبيه الحمراء |
| `/summaries/{room}/{YYYY-MM-DD}/{HH:MM}` | Pi | ملخص كل دقيقة |
| `/energy_daily/{YYYY-MM-DD}/{device}` | Pi | Wh لكل جهاز في اليوم، و`_base` = الـ Pi + العقد + الحساسات |
| `/energy_waste/{YYYY-MM-DD}/{device}/{cause}` | Pi (AI) | Wh استُهلكت والغرفة **فارغة مؤكدة**. `cause`: `forgotten` · `rule_delay` · `ai` · `standby` |
| `/ai_schedule/{device}` | Pi (AI) | خطة الساعة القادمة |
| `/ai_insights` | Pi (AI) | دقة النموذج، ما تعلّمه، أهمية العوامل، الطاقة، الأعطال (بعد التدريب الليلي + تحديثات حية) |
| `/ai_pause/{device}` | الويب | رقم = إيقاف الأتمتة (AI + القواعد) لهذا الجهاز حتى هذا الوقت. حذفه = استئناف |
| `/suggestions/{id}` | Pi / الويب يرد | اقتراحات بثقة متوسطة. **الـ Pi يحذفها** بعد 15 دقيقة أو عند تغيّر الوضع (السجل يبقى في `/events`) |
| `/access_log/{pushId}` | Pi | محاولات فتح الباب |
| `/door_photos/{id}` | Pi | صور المحاولات المشبوهة والزوار: `{ at, jpg }`، انظر "الباب بالبطاقة والكاميرا" |
| `/camera_live/{uid}` | الويب يسأل، الـ Pi يرد | رابط مؤقت لصفحة الفيديو داخل البيت. **لا فيديو في Firebase** |
| `/prefs` | الويب | تفضيلات الإشعارات |
| `/users/{uid}` | يدوي | `{ role: "owner", name }` |

## `/config` (المثال الكامل في `docs/seed.json`)

`docs/seed.json` = `{ "retired_devices": [...], "config": {...} }`. ارتفاع `seed` يضيف الجديد، ويجعل **قطع** الغرف والأجهزة (`sensors`، `hardware`، `caps`، `hw`، `watts`، وأطراف العقد) تتبع الـ seed، ويحذف `retired_devices`. الأسماء والصلاحيات والقواعد التي غيّرتها في التطبيق تبقى (`pi/sim_house.py upgrade_config`، يطبّقه `mqtt_ingest` عند البدء).

```json
{
  "schema": 3, "version": 1, "seed": 2, "home_name": "My Studio",
  "nodes": { "living": { "name": "Living room & kitchen node", "reserved_pins": [16,17,21,22,34,35], "i2c": ["0x44","0x23"], "board": "esp32-30" } },
  "rooms": {
    "living": {
      "name": "Living room", "node": "living", "order": 1,
      "sensors": ["temp","hum","lux","occ"],
      "hardware": ["C1001 mmWave","PIR","SHT31","BH1750","INA226"],
      "devices": { "living_fan": { ...انظر "نموذج الجهاز" أدناه... } }
    },
    "entrance": { "name": "Entrance", "node": "door", "hidden": true, "devices": { "door_lock": { ... } } }
  },
  "thresholds": { "fan_on_temp": 28, "fan_off_temp": 26.5, "light_on_lux": 150, "empty_room_off_min": 10,
                  "ai_act_at": 0.8, "ai_suggest_at": 0.6, "override_pause_min": 120,
                  "door_lockout_attempts": 5, "door_lockout_s": 60, "pir_hold_s": 300 },
  "scenes": { "sleep": { "name": "Sleep", "order": 3, "set": { "bedroom_fan": { "v": 1, "level": 40 } } } }
}
```

`nodes.<id>.board` (اختياري): `"esp32-30"` أو `"esp32-38"`، شكل اللوحة. إن غاب فهي `"esp32-30"`. يكتبه الويب ويستعمله **للرسم فقط**؛ أرقام الـ GPIO نفسها في النوعين، ولا يقرؤه الـ Pi ولا الـ ESP32.

`door_lockout_max_s` (اختياري، الافتراضي 900): أطول قفل للوحة الأرقام — انظر "أمان الباب" أدناه.

## نموذج الجهاز (Capabilities) — أي جهاز، بدون كود

كل جهاز يصف **ماذا يستطيع** و**من يُسمح له**. الواجهة والمحاكي والـ Pi والذكاء الاصطناعي يقرؤون هذا الوصف — لا توجد أنواع ثابتة في الكود.

```json
"living_fan": {
  "name": "Fan", "icon": "fan", "template": "fan",
  "caps":    { "power": "write", "level": { "steps": [40,70,100], "labels": ["Low","Medium","High"] }, "energy": "ina" },
  "control": { "app": true, "button": true, "rules": true, "ai": true },
  "rules":   { "off_when_empty": true, "follow_temp": true },
  "hw":      { "out": "pwm", "pin": 25, "button": 32, "ina": "0x40" },
  "watts": 2.4,
  "added_at": 1759300000000
}
```

| الحقل | القيم | المعنى |
|---|---|---|
| `caps.power` | `write` · `read` | **الحد الأدنى لكل جهاز.** `write` = نتحكم به، `read` = مراقبة فقط (نعرف حالته من التيار) |
| `caps.energy` | `ina` · `estimate` · `none` | قراءة الاستهلاك: INA226، أو تقدير من `watts`، أو لا شيء |
| `caps.level` | `{steps, labels}` | سرعة / تعتيم (اختياري) |
| `caps.mode` | `{options}` | أوضاع مثل Cool/Heat (اختياري) |
| `caps.status` | `true` | حالة نصية مثل Running (اختياري) |
| `caps.lock` | `{open_s}` | قفل يفتح مؤقتاً (الباب) |
| `control.app/button/rules/ai` | `true/false` | من يُسمح له بالتغيير. جهاز مراقبة = كلها `false` |
| `control.confirm` | `true` | يطلب تأكيداً قبل التنفيذ |
| `rules.off_when_empty` | | يُطفأ بعد فراغ الغرفة `empty_room_off_min` دقيقة (تُحسب من آخر تحكم يدوي إن كان أحدث من بدء الفراغ) — **ينتظر** إذا كان الـ AI يحرس تشغيلاً مسبقاً (`ai.guarding`) أو يعدّ إطفاءً ذكياً (`ai.counting_off`، غرفة فيها رادار) |
| `rules.on_when_dark` | | يعمل عند الظلام **لحظة دخول شخص** للغرفة (أول فحص بعد بدء الوجود أو خلال 90 ث، `light_on_lux`) — لا يعيد تشغيل ضوء أطفأه شخص نائم أو جالس |
| `rules.follow_temp` | | يعمل فوق `fan_on_temp` ويُطفأ تحت `fan_off_temp` |
| `rules.alert_if_off_min` | رقم | للمراقبة: تنبيه إذا توقف أكثر من N دقيقة (ثلاجة) |
| `hw.out` | `relay` · `pwm` · `ir` · `servo` · `none` | كيف تشغّله العقدة. `relay` = خرج تشغيل/إطفاء (ريليه أو LED مباشرة)، `servo` = سيرفو (FS90R دوران مستمر للمراوح والغسالة: `level` = السرعة؛ SG90 للقفل: زاوية) |
| `hw.pin` / `hw.button` / `hw.ina` | | طرف الخرج / زر الحائط / عنوان INA226 |
| `hw.on_above_w` | رقم | للمراقبة: يعتبر "يعمل" فوق هذه القدرة |
| `icon` | `fan` `light` `washer` `lock` `tv` `fridge` `ac` `heater` `pump` `plug` `generic` `hood` `vent` `kettle` | الشكل فقط — أي قيمة جديدة تظهر بأيقونة عامة (`hood`/`vent`/`kettle` أُضيفت 2026-10-10) |
| `ai` (اختياري) | `{act, lead_min, off_after_min, grace_min, temp_on}` | تعديل سلوك الـ AI لهذا الجهاز. كل قيمة لها افتراضي (انظر أدناه) |

**الذكاء الاصطناعي:** كل جهاز `power: write` + `control.ai: true` يحصل على نموذج خاص تلقائياً.
الأجهزة `power: read` في نفس الغرفة تدخل كمعلومات إضافية (مثلاً: التلفاز يعمل ← هناك شخص).
نوع الجهاز للـ AI يُستنتج: `light` (icon light أو `on_when_dark`) · `thermal` (fan/ac/heater أو `follow_temp`) · `generic` (مثل `hood` و `vent`: بوابته = وجود شخص في الغرفة).

**الغرفة:**
- **`windowless: true`** (اختياري، 2026-10-10): غرفة بلا ضوء نهار مثل الحمام، فهي "مظلمة" دائماً لقاعدة `on_when_dark` وللـ AI.
- **`pir_hold_s`** (اختياري، seed 4، 2026-12-12): غرفة بلا رادار تبقى "مشغولة" هذه المدة بعد آخر حركة، بدل `thresholds.pir_hold_s`. المطبخ: 1200 (حساسه FC-51 يرى الممر فقط، لا من يقف عند الموقد).
- **`confirm_with`** (اختياري، seed 6، 2026-12-16): اسم غرفة فيها رادار. كشف الـ FC-51 في هذه الغرفة يُحسب **فقط** إذا كان رادار تلك الغرفة يرى أحداً الآن أو رآه في آخر 60 ثانية (الطريق للمطبخ يمر أمام الرادار؛ كشف بلا أحد قريب = كاذب). رادار لم يرسل قط (offline) = بلا شرط. الخروج كما هو (`pir_hold_s`). المطبخ: `"living"`. المنطق على الـ Pi (`pi/house_state.py`).
- **حساس FC-51 عند باب الغرفة** (`hardware` فيها `FC-51` و`doorway`، مثل الحمام): الـ Pi يعدّ المرور، انظر `pir` تحت MQTT.
- **غرفة بلا BH1750** (مثل المطبخ المفتوح على الصالة): تأخذ إضاءة أول غرفة فيها حساس، بعد طرح ضوء مصابيحها.
- **`hum`** في `sensors`: الرطوبة (SHT31). تُستخدم كخاصية للـ AI (شفّاط الحمام) وتُسجَّل في SQLite كـ `<room>/hum`.

| إعداد `ai` | الافتراضي |
|---|---|
| `act` | عتبة التنفيذ محسوبة من الاستهلاك: `ai_act_at − 0.15 + 0.085·log10(1+watts)` ← ضوء 1.2W ≈ 0.68، مروحة 2.4W ≈ 0.70، مكيف 1.5kW ≈ 0.92 |
| `lead_min` | 15 للأجهزة الحرارية (تبريد مسبق)، 0 لغيرها. **الأضواء لا تُشغَّل مسبقاً أبداً** |
| `off_after_min` | إطفاء ذكي بعد فراغ مؤكد (رادار **و** PIR): أضواء 5، غيرها 10 |
| `grace_min` | حارس الهدر: إن لم يأتِ أحد حتى الموعد + 10 دقائق يطفئ الـ AI ما شغّله |
| `temp_on` | بوابة الحرارة للأجهزة الحرارية = `thresholds.fan_on_temp` |

## `/home_state`

```json
{
  "updated_at": 1759300000000, "power_w": 10.6, "base_w": 6.8, "scene": "home",
  "door": { "lockout_until": 0, "last_open": { "at": 1759299000000, "method": "fingerprint", "who": "Fares" } },
  "rooms": { "living": { "temp": 27.4, "hum": 48, "lux": 120, "occ": 1, "occ_since": 1759299000000, "occ_by": "mmwave",
                         "mmwave": 1, "pir": 0 } },
  "devices": { "living_fan": { "v": 1, "level": 70, "src": "ai", "at": 1759299000000, "watts": 1.7 },
    "kitchen_ac": { "v": 1, "mode": "Cool", "src": "web", "watts": 880 },
    "washer":     { "v": 1, "status": "Running", "src": "button", "watts": 3.5 } }
}
```

## `/commands/{device}`

```json
{ "v": 1, "level": 70, "by": "<uid>", "at": 1759300000000, "status": "pending" }
```

اختياري: `level` و `mode` (حسب قدرات الجهاز)، `scene` (أمر من مشهد)، `via: "suggestion"` + `confidence` (المستخدم وافق على اقتراح AI).
الـ Pi يرفض الأمر إذا كان الجهاز `power: read` أو `control.app: false`. وإلا ينفذ ثم يغيّر `status` إلى `done` أو `failed` (+ `error`). بعد 10 ثوانٍ بدون رد يعرض الويب "didn't respond".
الـ Pi يستمع لـ `/commands` كـ stream (2026-10-24). عند كل (إعادة) اتصال، أي أمر `pending` عمره أكثر من 10 ثوانٍ يُغلق `failed` (`error: "Expired: …"`) **ولا يُنفَّذ**: لا تشتغل مروحة بعد نصف ساعة من الضغطة لأن الإنترنت رجع.

## `/events/{pushId}` — السجل الكامل

```json
{
  "at": 1759300000123, "kind": "device", "group": "ai",
  "title": "Living room fan turned on", "short": "Pre-cooling before you got home",
  "source": "ai", "src_label": "AI · 86%", "by_label": "AI (Gradient Boosting)",
  "why": "Predicted you would be home and the room above 28°C · 86% sure",
  "change": "Off → On · Medium", "device": "living_fan", "room": "living", "node": "living",
  "confidence": 0.86, "from": { "v": 0 }, "to": { "v": 1, "level": 70 },
  "result": "ok", "latency_ms": 700, "tags": ["ai"]
}
```

| الحقل | القيم |
|---|---|
| `kind` | `device` · `door` · `motion` · `node` · `ai` · `rule` · `scene` · `alert` · `config` |
| `group` | `manual` · `ai` · `rule` · `door` · `system` — فلتر History واللون |
| `source` | `web` · `button` · `ai` · `rule` · `keypad` · `fingerprint` · `rfid` · `exit_button` · `system` |
| `result` | `ok` · `failed` · `denied` |
| `saved_wh` | عند الإطفاء بسبب غرفة فارغة (قاعدة أو AI) — **تقدير** لاستهلاك الساعة القادمة. يظهر في شاشة Energy (Waste stopped) |

أحداث الـ AI (`group: "ai"`, `source: "ai"`): تشغيل بعد فحص الحساسات (`why` ينتهي بـ `checked: ...`)،
"planned, not switched on" (البوابة رفضت)، "turned off (prediction missed)" (حارس الهدر)، "turned off — room empty" (إطفاء ذكي)،
"Suggestion expired: ...". وأعطال الطاقة: `kind: "alert"`, `group: "system"` + تنبيه `warning` إلى شاشة Energy.

## `/alerts/{pushId}`

```json
{ "at": 1759300000000, "level": "critical", "title": "Someone is trying to get in",
  "where": "Front door · keypad · 5 wrong PINs", "go": "security",
  "lines": ["**5 wrong PIN attempts** at the front door", "Keypad is blocked for 60 s."], "ack": false }
```

`level`: `critical` (شاشة حمراء كاملة) · `warning` · `info` · `good`. `go`: الشاشة التي يفتحها الزر.

## `/ai_schedule/{device}` و `/suggestions/{id}` و `/ai_insights`

```json
{ "device": "bedroom_fan", "p_on": 0.84, "action": "schedule_on", "status": "ready", "time": "19:30",
  "title": "Bedroom fan turns on", "why": "Pre-cooling · room 29.4°C · your usual time · someone is home",
  "predicted_for": "2026-10-01T19:45", "execute_at": "2026-10-01T19:30", "act_at": 0.7, "suggest_at": 0.5 }
```

`action`: `schedule_on` · `keep_on` · `suggest_on` · `suggest_off` · `paused_by_override` · `paused_by_user` · `learning` · `none`.
`schedule_on` هو **نية** فقط: التنفيذ يحدث عند `execute_at` **إذا وافقت الحساسات** (البوابة). الأضواء: تعمل عند دخولك فقط.

```json
{ "device": "living_fan", "action": "off", "confidence": 0.68, "title": "Turn off the living room fan?",
  "why": "Nobody is in the room · usually off at this time", "at": 1759300000000,
  "expires_at": 1759300900000, "response": "accept", "handled": true, "done_text": "Done." }
```

```json
{ "status": "ready", "data_source": "simulated",
  "metrics": { "within_15": 0.89, "exact": 0.53, "f1": 0.52, "baseline_f1": 0.23, "retrained_at": 1759287600000,
               "model": "Gradient Boosting", "devices": 4, "data_source": "simulated" },
  "learned": ["You usually get home around **16:30** on weekdays."],
  "devices": { "living_fan": { "status": "ready", "f1": 0.73, "baseline_f1": 0.12, "within_15": 0.83,
               "importance": { "temperature": 0.38, "time": 0.27, "habit": 0.2 }, "calibration": [[0.1, 0.08, 900]],
               "act": 0.7, "suggest": 0.5, "watts": 2.4, "kind": "thermal" } },
  "presence": { "status": "ready", "accuracy": 0.95, "arrival_weekday": "16:30" },
  "presence_now": { "home": false, "p_home_60": 0.86, "at": 1759300000000 },
  "energy": { "wasted_wh": 3.1, "saved_by_ai_wh": 4.8, "saved_by_rules_wh": 2.4, "wasted_by_ai_wh": 0.7, "ai_net_wh": 4.1 },
  "anomalies": [{ "device": "bedroom_fan", "kind": "high", "watts": 3.46, "usual": 1.68, "title": "Bedroom fan drawing 2.1x its usual power" }],
  "wear": {}, "stats": { "ai_on": 12, "ai_hit": 10, "ai_miss": 2, "smart_off": 7, "accepted": 3, "dismissed": 1, "expired": 4,
                         "ai_entry_on": 9, "ai_entry_skip": 3, "ai_auto_off": 2, "ai_trusted": 2, "ai_undone": 0 },
  "trust": [{ "device": "bedroom_light", "label": "Bedroom lights", "kind": "off_still", "level": 1,
              "text": "switching the light off while you rest: does it and tells you", "yes": 0, "ok": 2 }] }
```

`trust` = سلّم الثقة (إضافة 2026-10-09، اختيارية في الواجهة). `kind`: `off_still` (إطفاء الضوء وأنت مستلقٍ) · `suggest_on`
(تشغيل في وقتك المعتاد). `level`: 0 يسأل · 1 يفعل ويُبلغك (تنبيه `info` في `/alerts`) · 2 يفعل بصمت.
ترتفع درجة بعد 3 "نعم" متتالية (0←1) أو 5 أفعال بلا تراجع (1←2)، وتنزل درجة عند "لا" أو تراجع يدوي خلال 10 دقائق.

`data_source`: `simulated` (تاريخ مولّد لبداية النظام) · `mixed` · `real` — **اعرضه في الواجهة** حتى تكون الأرقام صادقة.

## `/summaries/{room}/{day}/{HH:MM}`

```json
{ "temp": 27.4, "hum": 48, "lux": 120, "occ": 1, "watts": 2.9, "dev": { "living_fan": 1, "living_light": 1 } }
```

`dev` يُستخدم لرسم "Last 24 hours" و"On today" في نافذة الجهاز.

## MQTT (داخل البيت فقط)

| Topic | الاتجاه | مثال |
|---|---|---|
| `home/<room>/<sensor>` | ESP32 → Pi | `home/living/temp` → `29.1` — **retained** (2026-10-24): خدمة تبدأ متأخرة تعرف كل قراءة فوراً. نفس الشيء لـ `mmwave` / `pir` |
| `home/<room>/<device>/state` | ESP32 → Pi | `{"v":1,"level":70,"src":"button"}` — بعد `set` تعيد العقدة `src` الذي وصلها كما هو (2026-10-21) |
| `home/<room>/<device>/set` | Pi → ESP32 | `{"v":1,"level":70,"src":"ai"}` أو `{"v":1,"mode":"Cool","src":"web"}` — `src` (اختياري) = من طلب التغيير (`web` · `ai` · `rule` · `scene` …)، العقدة لا تفهمه بل تنسخه في ردها |
| `home/<room>/<device>/power` | ESP32 → Pi | `{"w":2.9}` — قراءة INA226 (لكل الأجهزة، ومنها تُستنتج حالة أجهزة المراقبة، ويستخدمها الـ AI لكشف الأعطال والهدر) |
| `home/<room>/mmwave` و `home/<room>/pir` | ESP32 → Pi | `0`/`1` لكل حساس وجود على حدة. **LD2410C (2026-11-12):** `mmwave` = أي هدف، `pir` = هدف متحرك. رادار ساكت 15 ثانية (سلك مفصول): `mmwave` **برسالة فارغة** (retained، تمسح القيمة القديمة) = لا رادار الآن، والغرفة تعمل على الـ FC-51 وحده حتى يعود (2026-12-30). **FC-51 (2026-12-10):** حساس حركة: `1` عند الكشف، و`0` بعد 30 ثانية من آخر كشف. العقدة لا تعدّ شيئاً، وفي غرفة فيها رادار تُرسل `pir` = حركة الرادار **أو** الـ FC-51 (الإطفاء الذكي يحتاج الاثنين فارغين). الـ Pi يحسب `occ`: غرفة فيها رادار = الرادار أو `pir`؛ **غرفة بابها FC-51** (`doorway`، الحمام) = **الـ Pi يعدّ المرور** (2026-12-12): كل `1` جديد بعد `0` = مرور، الأول دخول والثاني خروج، وكشف FC-51 في غرفة أخرى بلا رادار = خرج، و3 ساعات حداً أقصى؛ وغرفة PIR/FC-51 أخرى = حركة في آخر `pir_hold_s` للغرفة أو `thresholds.pir_hold_s` (افتراضياً 300) |
| `home/hub/power` | ESP32 → Pi | `{"w":11.5}` — **العدّاد الرئيسي** (INA226 `0x44` بعد المزوّد 5V، على العقدة التي في `nodes.<node>.i2c` عندها `0x44`، 2026-12-12؛ منذ seed 11 = `living`): كل البيت. الـ Pi يكتب `power_w` = القراءة و`base_w` = القراءة − مجموع الأجهزة. بلا قراءة منذ 120 ث: التقدير كما كان (`base_w` 6.8 + الأجهزة). تُسجَّل في SQLite كـ `hub/power` |
| `home/entrance/pir` | ESP32 → Pi | **حساس FC-51 خارج الباب (2026-12-29):** `1` عند وجود شخص، و`0` بعد 30 ثانية من آخر كشف (retained). ليس وجوداً في البيت: `security.py` وحدها تقرؤه، انظر "الباب بالبطاقة والكاميرا" |
| `home/door/event` | ESP32 → Pi | البطاقة: `{"type":"rfid","ok":true,"card":1}` · زر الخروج: `{"type":"exit_button","ok":true}` · `{"type":"fingerprint","ok":true,"id":2}` · خطأ: `{"type":"keypad","ok":false,"n":3}` (`n` = رقم المحاولة في هذه الجولة) · أثناء القفل: `{"type":"keypad","ok":false,"locked":true}` · بداية قفل: `{"type":"lockout","secs":120,"round":2}` — انظر "أمان الباب" |
| `home/door/open` | Pi → ESP32 | `{}` — الفتح من التطبيق، يعمل أثناء القفل ويُصفّر العدّاد |
| `home/entrance/door_lock/state` | ESP32 → Pi | `{"v":1,"src":"rfid"}` = القفل مفتوح، `{"v":0,"src":"system"}` = أُغلق من جديد بعد `caps.lock.open_s` ثانية. نفس رسالة `state` لأي جهاز (2026-10-21) |
| `home/<node>/status` | LWT | `online` / `offline` (retained) |
| `home/<node>/config` | Pi → ESP32 | غرف هذه العقدة فقط من `/config` مع رقم النسخة (retained) — الشكل تحت الجدول |
| `home/<node>/config/ack` | ESP32 → Pi | `{"version":3}` → يُكتب في `/nodes/<node>/config_version` |
| `home/<node>/sim` | Pi → ESP32 | **محاكاة الحساسات على المجسّم الحقيقي (2026-12-16):** `{"room":"living","lux":20,"presence":1,"ttl_s":900}` — غير retained. لكل نوع (`temp` `hum` `lux` `mmwave` `pir`): رقم = أرسل هذا بدل الحساس، `null` = الحساس الحقيقي من جديد، غير موجود = بلا تغيير. `presence` = `mmwave` و`pir` معاً (والاسم الصريح يغلب). `ttl_s` (افتراضياً 900، أقصى 3600) من الآن للغرفة كلها، وبعدها تعود العقدة لحساساتها **وحدها** (حتى بلا Pi). `{"room":"living","clear":true}` لغرفة، `{"clear":true}` لكل غرف العقدة. العقدة ترسل القيمة المختارة **على نفس المواضيع** `home/<room>/<kind>`، فلا يتغيّر شيء آخر في البيت. المرجع: `pi/sensor_sim.py` |
| `home/<node>/sim/state` | ESP32 → Pi | retained: `{"living":{"set":{"lux":20,"mmwave":1,"pir":1},"real":{"lux":90,"mmwave":1,"pir":0},"left_s":840}}`، و`{}` = لا محاكاة (بعد كل إعادة تشغيل). عند كل تغيير وكل 30 ث أثناء المحاكاة. **`mqtt_ingest` لا يسجّل القيم المحاكاة في SQLite** (ولا `occ` الغرفة وأجهزتها أثناءها): الـ AI لا يتعلم منها. القواعد والتطبيق يتصرفون عليها عادياً |

**شكل `home/<node>/config` (2026-10-21):** الغرف التي `node` فيها = هذه العقدة، كما هي في `/config` (بأجهزتها وحساساتها و`hw`)، و`version` من `/config/version`:

```json
{ "version": 3,
  "rooms": { "bedroom":  { "node": "bedroom", "sensors": ["temp","hum","lux","occ"], "hardware": ["C1001 mmWave","PIR","SHT31","BH1750","INA226"], "devices": { "bedroom_light": { "caps": {...}, "control": {...}, "hw": {"out":"relay","pin":26,"button":33,"ina":"0x41"}, ... } } },
             "bathroom": { "node": "bedroom", "windowless": true, "sensors": ["occ","temp","hum"], "devices": { ... } } } }
```

**عقدة الباب فقط (2026-10-24):** الرسالة تحمل أيضاً `"door": {"lockout_attempts": 5, "lockout_s": 60, "lockout_max_s": 900}` من `thresholds`،
والعقدة تحفظها في ذاكرتها الدائمة (تعمل بعد إعادة التشغيل حتى بدون Pi).

العقدة تعمل بالنسخة الجديدة ثم ترد بـ `config/ack`. إن لم يصل `ack`، فالعقدة ما زالت على النسخة القديمة (أو مفصولة). المرجع العملي: `pi/fake_nodes.py`.

**دخول MQTT (2026-10-24):** على الـ Pi، Mosquitto **يرفض أي اتصال بلا اسم مستخدم وكلمة سر** (`pi/deploy/mqtt_setup.py`، يُشغّله `install.sh`)، وكل مستخدم يلمس مواضيعه فقط:

| المستخدم | يكتب | يقرأ |
|---|---|---|
| `hub` (خدمات الـ Pi الأربع) | `home/#` و`hub/#` | `home/#` و`hub/#` |
| `<node>` (اسم العقدة في `/config/nodes`) | `home/<room>/#` لغرفه، `home/<node>/status` (والوصية LWT)، `home/<node>/config/ack`، `home/<node>/sim/state` | `home/<room>/+/set` لغرفه، `home/<node>/config`، `home/<node>/sim` |
| عقدة الباب (فيها جهاز `lock`) — إضافة | `home/door/event` | `home/door/open` |
| عقدة العدّاد الرئيسي (`0x44` في `i2c`) — إضافة | `home/hub/power` | |

- **لا أحد غير `hub` يستطيع نشر `home/door/open`** أو config عقدة، ولا عقدة تستطيع أن تلمس غرف عقدة أخرى. والغرفتان `door` و`hub` محجوزتان.
- الغرف من `/config`: **بعد إضافة غرفة جديدة في التطبيق شغّل `sudo bash pi/deploy/install.sh` مرة أخرى** (يُحدّث الصلاحيات، وكلمات السر تبقى).
- كلمات السر: `/etc/smart-home/mqtt-users.txt` (root فقط). سطر كل عقدة يُكتب في الـ firmware، والخدمات تقرأ `MQTT_USER`/`MQTT_PASS` من `/etc/smart-home/mqtt.env`. على الحاسوب: Mosquitto المحلي بلا دخول كما كان، و`fake_nodes.py --auth FILE` لـ broker بدخول.

**للاختبار فقط (لا تستعملها العقد الحقيقية ولا الـ Pi):** `hub/clock` (retained) = الساعة المسرّعة المشتركة لعالم أحمد، و`hub/clock/hold/<service>` = "أوقف الساعة" أثناء تدريب الـ AI. التفاصيل: `pi/hub_clock.py`.

## أمان الباب (2026-10-24) — الباب يحرس نفسه

**عقدة الباب تعدّ وتقفل بنفسها** — لا تحتاج الـ Pi ولا الإنترنت لتمنع التخمين. الـ Pi يسجّل ويُبلغ فقط (`pi/security.py`).

| القاعدة | التفاصيل |
|---|---|
| ما يُحسب خطأً | رقم سري خاطئ أو بصمة غير معروفة (عدّاد واحد مشترك) |
| القفل | بعد `lockout_attempts` أخطاء متتالية تُقفل لوحة الأرقام. الجولة `round` k تقفل `min(lockout_s · 2^(k−1), lockout_max_s)` ثانية: 60 ← 120 ← 240 ← 480 ← 900 |
| أثناء القفل | ❌ أي رقم سري (حتى الصحيح) · ❌ بصمة غير معروفة — تُرسَل `locked: true` ولا تُحسب · ✅ بصمة معروفة · ✅ زر الخروج (دائماً) · ✅ الفتح من التطبيق |
| التصفير | العدّاد والجولة يرجعان للصفر **فقط** عند فتح صحيح (بصمة معروفة، رقم صحيح، أو التطبيق) — الانتظار وحده لا يصفّر |
| إعادة التشغيل | العقدة تحفظ العدّاد والجولة و"مقفلة أم لا" في الذاكرة الدائمة. بعد انقطاع كهرباء العقدة يبدأ القفل الحالي **من أوله** |
| الوقت | العقدة ترسل المدة `secs` (ساعتها لا تُضبط بدون إنترنت). الـ Pi يحسب `/home_state/door/lockout_until` = لحظة الاستلام + `secs` |

**الـ Pi:** كل محاولة تُحفظ في SQLite أولاً (جدول `access`) ثم تُرسل إلى `/access_log` و`/events` و`/alerts`
(أول خطأ = `warning`، بداية كل قفل = `critical`). إن كان الإنترنت مقطوعاً تبقى في صندوق انتظار وتُرسل عند رجوعه **بوقتها الأصلي** `at`.

## هل الـ hub يعمل؟ (2026-12-26)

- `mqtt_ingest` يحدّث `/home_state/updated_at` كل دقيقة حتى لو لم تتصل أي لوحة.
- أقدم من 3 دقائق = الـ hub صامت. عندها يعتبر الويب **كل** اللوحات غير متصلة مهما كان المكتوب في `/nodes`، ولا يعرض قراءة قديمة كأنها حية.
- الويب لا يكتب أمراً وهو بلا اتصال، حتى لا يصل متأخراً. و`/prefs` لم يعد مستخدماً في الويب.

## الباب بالبطاقة والكاميرا (2026-12-25)

> الويب والقواعد وعقدة الباب (`firmware/door_node`) و`security.py` جاهزة، وكذلك الكاميرا (2026-12-30): برنامجها `firmware/door_cam` و`pi/camera.py` داخل `security.py`. الـ seed 10 يصف القطع كلها. المحاكي ينفّذها مع `--door-demo`. الأسباب والقرارات: `docs/DOOR_CAMERA_PROPOSAL.md`.

**البطاقة:** `home/door/event` ← `{"type":"rfid","ok":true,"card":2}`، والخطأ `{"type":"rfid","ok":false,"n":2}` (`n` = كم بطاقة مجهولة متتالية).
`method` و`source` = `rfid`. رقم البطاقة (UID) لا يُكتب في Firebase، بل اسم صاحبها في `who` (من `/config/cards` = `{ "1": "Owner" }`، مثل `fingerprints`). البطاقة المعروفة تفتح دائماً، ولا قفل مؤقت.

| الحدث | ما يكتبه الـ Pi |
|---|---|
| بطاقة مجهولة | `/access_log` (`ok: false`، `photo: "<id>"`) + تنبيه `warning` فيه `photos: ["<id>"]` |
| `thresholds.door_alarm_after` متتالية (الافتراضي 3) | تنبيه `critical` فيه `photos` (الأحدث أولاً، 3 كحد أقصى) و`go: "security"` |

**شخص عند الباب (2026-12-29):** `home/entrance/pir` صار `1`، ولم يُفتح الباب خلال `thresholds.door_visitor_s` (الافتراضي 5 ثوانٍ) ← تنبيه `info` + حدث `motion`، ومعه `photos` إن وُجدت كاميرا. مرة واحدة لكل زيارة. لا تنبيه خلال 30 ثانية بعد فتح الباب (الداخل أو الخارج نفسه)، ولا مع بطاقة مجهولة (لها تنبيهها).

**القفل (seed 9):** `open_s` = 10 ثوانٍ. وزر خروج من الداخل يفتح دائماً. القطع والأطراف: `firmware/WIRING.md` القسم 9.

**الصور:** `/door_photos/{id}` = `{ "at": 1759300000000, "jpg": "<base64>" }`. ‏JPEG ‏320×240، 40KB كحد أقصى. الـ Pi يحتفظ بآخر 20 ولمدة 7 أيام. المالك فقط يقرؤها.

**المشاهدة المباشرة:** `/camera_live/{uid}`

```json
{ "ask": "9f2c…", "asked_at": 1759300000000,
  "reply": { "ask": "9f2c…", "url": "http://192.168.1.50:8090/live?t=<token>", "secs": 60 } }
```

1. الويب يكتب `ask` (عشوائي) و`asked_at`. الـ Pi يتجاهل طلباً عمره أكثر من 15 ثانية.
2. الـ Pi يرد بنفس `ask`، ورمز عشوائي يعمل مرة واحدة خلال `secs`. إن كانت الكاميرا مفصولة: `{ "ask": "…", "error": "camera_offline" }`.
3. الويب يفتح الرابط في صفحة جديدة، ويقبل عنواناً داخلياً فقط (`192.168.*`، `10.*`، `172.16–31.*`، `*.local`).
4. الـ Pi يحذف `reply` بعد انتهائه، ويوقف المشاهدة بعد 10 دقائق.

**الفتح من الويب:** القاعدة على `/commands/door_lock` ترفض الأمر إن لم تُدخل كلمة مرور الحساب خلال آخر 60 ثانية (`auth.token.auth_time`).

**ما يظهر في الويب** يتبع `hardware` غرفة القفل: `RFID` أو `RC522` ← البطاقات، و`ESP32-CAM` ← الكاميرا. بلا كاميرا في `/config` لا يظهر قسمها.

## SQLite على الـ Pi (مدخلات الـ AI — البيانات الخام لا تخرج من البيت)

جدول `readings(ts, key, value)` تكتبه خدمة MQTT ingest (والمحاكي). يكفي الكتابة عند التغيّر + نبضة كل 15 دقيقة.

| key | value |
|---|---|
| `<room>/temp` · `<room>/lux` · `<room>/occ` | الحرارة، الإضاءة، الوجود المدمج (0/1) |
| `<room>/mmwave` · `<room>/pir` | كل حساس وجود على حدة |
| `device/<id>` · `level/<id>` · `power/<id>` | الحالة 0/1، المستوى، الواط من INA226 |
| `override/<id>` | 1 لحظة أي تحكم يدوي (تطبيق أو زر) |
| `ai_miss/<id>` | 1 من تشغيل AI لم يحتجه أحد، 0 عند انتهائه (يكتبه الـ AI) |
| `mode/away` | 1 أثناء مشهد Away / السفر (لا يُستخدم في التدريب) |
| `door/entry` | 1 عند دخول شخص من الباب |

جدول `access(id, at, kind, data, sent)` تكتبه `pi/security.py`: كل كتابة لـ Firebase سببها الباب (`kind` = `log_access` · `log_event` · `push_alert`، و`data` = قيمها JSON).
`sent = 0` = في صندوق الانتظار (الإنترنت مقطوع)، يُرسل عند رجوعه بوقته الأصلي `at`.

جدول `outbox` بنفس الشكل تكتبه `pi/mqtt_ingest.py` (2026-10-24): أسطر History من زر الجدار وانقطاع العقد، وملخصات كل دقيقة (`write_summary`).
وبنفس الشكل `automation_outbox` (`pi/automation.py`: History والتنبيهات) و`commands_outbox` (`pi/commands.py`: History، و`done`/`failed` إن لم يصل مباشرة).
الصفوف المُرسلة تُحذف بعد 7 أيام (`pi/outbox.py`). و`meta.kept_config` = آخر `/config` رآه الـ Pi، لبدء الخدمات بلا إنترنت.
