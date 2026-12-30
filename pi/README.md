# pi/ — خدمات الـ Raspberry Pi + المحاكي

| الملف | الدور |
|---|---|
| `firebase_writer.py` | **كل** كتابة إلى Firebase تمر من هنا (المحاكي والـ Pi يستخدمان نفس الملف) |
| `rest_db.py` | عميل بسيط لـ Realtime Database عبر REST (مكتبة Python القياسية فقط) |
| `sim_house.py` | محاكي البيت: يتصرف تماماً مثل الـ Pi حتى نبني الويب قبل وصول القطع |
| `fake_nodes.py` | 3 عقد ESP32 وهمية على MQTT (`living`، `bedroom`، `door`) تتكلم رسائل `docs/contract.md` بالضبط. الغرف والحساسات والأجهزة من `/config`. تُستبدل بالعقد الحقيقية واحدة واحدة |
| `mqtt_ingest.py` | **خدمة Pi** (1b): MQTT ← SQLite (للـ AI) + `/home_state` (مع `base_w` 6.8 W) + `/nodes` + `/events` (زر الجدار، عقدة offline)، ويرسل لكل عقدة جزأها من `/config`. وكل دقيقة: `/summaries` (رسوم التطبيق) و`/energy_daily` (شاشة Energy، يكمل بعد إعادة التشغيل، يوم جديد في منتصف الليل). **بلا إنترنت لا يتوقف:** يسجّل في SQLite كالعادة، والتطبيق يلحق عند رجوع الإنترنت (`outbox.py`)، ويبدأ بآخر `/config` محفوظ |
| `commands.py` | **خدمة Pi** (1c): `/commands` من التطبيق ← `set` للعقدة ← ينتظر ردها 5 ثوانٍ ← done / failed + History. بلا إعادة محاولة تلقائية. **`/commands` كـ stream** (اتصال واحد مفتوح، الأمر يصل خلال ~0.1 ث، ويُعاد الاتصال وحده)، وأمر عمره أكثر من 10 ث عند الاتصال يُغلق Expired ولا يُنفَّذ |
| `automation.py` | **خدمة Pi** (1d): العقل. القواعد (1d-1) + الـ AI الحقيقي (1d-2: plan كل 15 د، tick كل 5 ث، الأسئلة، التدريب 03:00، نماذج `ai/models/home`). يرى البيت بنفسه عبر MQTT، وينفّذ بـ `src: rule` / `ai`، ويحترم التحكم اليدوي و`/ai_pause`. خيارات: `--no-ai`، `--train-now`، `--ask DEVICE` |
| `security.py` | **خدمة Pi** (ب): دفتر الباب. يسمع `home/door/event` ← `/access_log` + History + التنبيه الأصفر (أول خطأ) والأحمر (كل قفل) + `/home_state/door`. **كل شيء في SQLite أولاً** (جدول `access`) ثم Firebase، فانقطاع الإنترنت لا يضيّع شيئاً (يُرسل لاحقاً بوقته الأصلي). يبدأ بلا إنترنت بآخر `/config` محفوظ |
| `camera.py` | كاميرا الباب، **يعمل داخل `security.py`**: ESP32-CAM تتصل به (منفذ 8091، بمفتاح `CAMERA_KEY`)، فيأخذ صورة لكل تنبيه، ويفتح صفحة البث داخل البيت (منفذ 8090) برابط يعمل مرة واحدة. وحده بلا Firebase: `python pi/camera.py`. كاميرا وهمية: `pi/fake_camera.py` |
| `hw_check.py` | **فحص القطع الحقيقية** من MQTT: لكل عقدة وغرفة، هل وصلت القراءة، هل هي منطقية، هل الحركة عالقة على 1. ثم يشغّل كل جهاز لحظات ويرجعه: هل نفّذت العقدة، وهل رأى الـ INA226 تياراً. لكل خطأ: السبب الأرجح والطرف الذي تفحصه. `[ OK ]` / `[WARN]` / `[FAIL]` |
| `live_status.py` | **الحالة الحية لكل قطعة في الطرفية**، تتحدث كل ثانيتين: هل اللوحة تعمل ومتصلة، هل القطعة ترد، وماذا تقول الآن. ON / OFF لكل ضوء ومحرك، و`t` يفحص هل يتحرك السيرفو فعلاً. لا يحرّك شيئاً إلا عند ضغط `t` |
| `sim_panel.py` + `sim_panel.html` + `sensor_sim.py` | **محاكاة الحساسات على المجسّم الحقيقي:** صفحة ويب (المنفذ 8766) تختار فيها ماذا يقول حساس كل غرفة لمدة (شخص موجود/لا، إضاءة، حرارة)، مثل الشخص في التوأم. العقدة ترسل القيمة المختارة بدل الحساس، فالقواعد والـ AI يشغّلون الأضواء والمراوح الحقيقية. لا تُسجَّل للـ AI، وتنتهي وحدها |
| `door_guard.py` | عقل عقدة الباب (مرجع الـ firmware): 5 أخطاء ← قفل 60 ث، ثم 120، 240 … حتى 900. أثناء القفل: لا رقم سري، والبصمة المعروفة وزر الخروج والتطبيق تفتح. يتذكر بعد انقطاع الكهرباء. يستعمله `fake_nodes.py` و`sim_house.py` |
| `outbox.py` | **محلي أولاً:** صندوق الانتظار (ما يُرسل لـ Firebase ينتظر في SQLite حتى يأخذه) + آخر `/config` محفوظ لبدء الخدمات بلا إنترنت + `LocalFirstWriter` (History في الصندوق، وباقي النداءات تفشل فوراً أثناء الانقطاع بدل أن تعلق 10 ث). **الخدمات الأربع كلها تبدأ وتعمل بلا إنترنت** |
| `world.py` | **العالم**: أحمد (روتين `ai/personas`)، وما تراه الحساسات (حضور، حرارة ورطوبة بقصور الغرفة، ضوء النهار)، وما يفعله بيده (أزرار، أجهزة من خطة يومه). مصدر واحد لـ `sim_house.py` و`fake_nodes.py --world` |
| `scenario_bridge.py`، `run_scenarios.py` | **للاختبار فقط:** سيناريوهات التوأم العشرة على الخدمات الحقيقية (بوابة المرحلة 1) |
| `hub_clock.py` | **للاختبار فقط:** الساعة المسرّعة المشتركة (`hub/clock`) — العالم ينشرها، والخدمات بـ `--sim-clock` تقرؤها، والـ AI يوقفها أثناء التدريب |
| `house_state.py` | "صورة البيت" من رسائل العقد (من في الغرفة، حرارة، أجهزة) — نفس الكود لـ `mqtt_ingest` و`automation` |
| `mqtt_exec.py` | `MqttExecutor`: "أرسل `set` وانتظر رد العقدة 5 ثوانٍ" — لـ `commands` و`automation` |
| `mqtt_auth.py` | دخول MQTT: الخدمات من `MQTT_USER`/`MQTT_PASS`، والعقد الوهمية من `--auth FILE`، وبلا شيء = Mosquitto المحلي بلا دخول |
| `deploy/` | `install.sh` (تثبيت/تحديث على الـ Pi)، و`mqtt_setup.py` (قفل Mosquitto من `/config`)، و4 خدمات systemd + `smart-home.target` |
| `house_words.py` | كلمات History المشتركة بين الخدمات ("Living room fan"، "On · Medium") |

## على الـ Raspberry Pi 5 (المرحلة 2)

**مرة واحدة** (Raspberry Pi OS 64-bit، وفيه المشروع، مثلاً `git clone` في `~/smart-home`):
```bash
cd ~/smart-home
sudo bash pi/deploy/install.sh --key /path/to/ai-home-key.json
```
**المتوقع في آخره:** `ingest active` و`commands active` و`automation active` و`security active`، وسطر عن بطارية الساعة.
السكربت: Mosquitto + Python، والمنطقة الزمنية Asia/Hebron، والمستخدم `smarthome`، ونسخ المشروع إلى `/opt/smart-home`، والمفتاح إلى `/etc/smart-home/` (مقفل)، و**قفل Mosquitto** (كلمة سر لكل عقدة وللـ Pi، وكلٌّ مواضيعه فقط)، و4 خدمات systemd.

| ماذا | الأمر |
|---|---|
| تحديث | `git pull` ثم `sudo bash pi/deploy/install.sh` (المفتاح وكلمات السر والبيانات تبقى) |
| الحالة | `systemctl status smart-home-ingest` (أو `-commands` / `-automation` / `-security`) |
| السجل الحي | `journalctl -u smart-home-automation -f` |
| إعادة تشغيل الأربع | `sudo systemctl restart smart-home.target` |
| كلمات سر العقد (للـ firmware) | `sudo cat /etc/smart-home/mqtt-users.txt` |
| أضفت **غرفة** في التطبيق | `sudo bash pi/deploy/install.sh` مرة أخرى (صلاحيات MQTT للغرفة الجديدة) |
| العقد الوهمية على الـ Pi | `python pi/fake_nodes.py --auth mqtt-users.txt` (نسخة من الملف) |
| **فحص القطع** (كل حساس وجهاز، وأين الخلل) | `sudo /opt/smart-home/.venv/bin/python pi/hw_check.py` من `~/smart-home` — دقيقتان تقريباً. `--no-devices` = قراءات فقط، `--node bedroom` = عقدة واحدة، `--only-i2c` = قطع I2C فقط (تُرجَع واحدة واحدة إذا كان الخط كله واقفاً) |
| **الحالة الحية** (كل قطعة: موصولة أم لا، وقراءتها الآن) | `sudo /opt/smart-home/.venv/bin/python pi/live_status.py` من `~/smart-home`. `1` `2` `3` = لوحة واحدة، `0` = الكل، `t` = فحص حركة السيرفوهات، `q` = خروج. `--once` = تقرير واحد بعد 80 ثانية. معنى كل كلمة في أول الملف |
| **محاكاة الحساسات** (ليل، شخص دخل، 30°C) على المجسّم | `sudo /opt/smart-home/.venv/bin/python pi/sim_panel.py` من `~/smart-home`، ثم افتح `http://<عنوان الـ Pi>:8766` من اللابتوب أو الموبايل. شيء يجب أن يقرر: الخدمة العادية (القواعد + الـ AI)، أو القواعد وحدها (السطر التالي) |
| **القواعد وحدها** (بلا الـ AI، للفحص فقط) | أوقف الخدمة أولاً (اثنان يقرران معاً = يطرد أحدهما الآخر من MQTT): `sudo systemctl stop smart-home-automation`، ثم: `sudo bash -c 'set -a; . /etc/smart-home/mqtt.env; A=$(sed -n s/^FIREBASE_ARGS=//p /etc/smart-home/smart-home.env); cd /opt/smart-home; exec runuser -u smarthome -- .venv/bin/python pi/automation.py --no-ai $A'`. أضف `--empty-off-s 10` قبل `$A` لتنطفئ الغرفة الفارغة بعد 10 ثوانٍ بدل 10 دقائق. عند الانتهاء: `Ctrl+C` ثم `sudo systemctl start smart-home-automation` |
| **فحص القرارات بالمحاكاة** (نهار+شخص = مطفي، ليل+شخص = يضوي، المطبخ مع الرادار وبدونه) | `sudo /opt/smart-home/.venv/bin/python pi/sim_check.py` من `~/smart-home` — 4 دقائق تقريباً، PASS/FAIL لكل حالة و**من قرّر** (`rule` / `ai` / `button`). `--long` = يفحص الإطفاء بعد 10 دقائق فراغ. فيه أيضاً **المروحة** (فوق 28°C مع شخص = تعمل، تحت 26.5 = تطفأ، فارغة = لا تعمل) مع الضوء معاً؛ `--only fan` أو `--only light` |

كل خدمة **تبدأ مع الـ Pi بلا انتظار الإنترنت**، وتعود بعد 5 ث إن توقفت (ولا تستسلم أبداً).

## المرحلة 1: العقد الوهمية + خدمات الـ Pi على الحاسوب

```bash
# نافذة 1: Firebase المحلي
firebase emulators:start --only auth,database
# نافذة 2: العقد الوهمية — مع أحمد (روتينه، الحرارة، الإضاءة، أزراره) من pi/world.py
python pi/fake_nodes.py --world
#   (بدون --world: شخص عشوائي بسيط. help: press، move، routine، hotter، finger، unplug، mute ...)
# نافذة 3: الأذن — تملأ /config وحساب owner في Firebase فارغ
python pi/mqtt_ingest.py
# نافذة 4: اليد
python pi/commands.py
# نافذة 5: العقل (القواعد) — إيقافه لا يوقف البيت
python pi/automation.py
# نافذة 6: دفتر الباب (الباب يحرس نفسه بدونه؛ هذا يسجّل وينبّه)
python pi/security.py
# نافذة 7: التطبيق ← http://localhost:3000  (owner@home.test / password123)
cd web; npm run dev
```

### يوم كامل في 24 دقيقة (ساعة مشتركة ×60، للاختبار فقط)

العالم يملك الساعة وينشرها على `hub/clock`، والخدمات تقرؤها بـ `--sim-clock` (`pi/hub_clock.py`). ابدأ العالم **أولاً**، واستعمل قاعدة بيانات منفصلة لأن الوقت المسرّع يسبق الحقيقي:

```bash
python pi/fake_nodes.py --world --speed 60          # أوامر: time، jump 21:00، speed 120، pause، resume
python pi/mqtt_ingest.py --sim-clock --db ai/data/home_sim.db
python pi/commands.py --sim-clock --db ai/data/home_sim.db
python pi/automation.py --sim-clock --db ai/data/home_sim.db     # نماذج ai/models/home_sim
```
أثناء تدريب الـ AI (أول تشغيل، و03:00 كل ليلة) يطلب `automation` إيقاف الساعة، فيتوقف يوم أحمد كما في التوأم.

### السيناريوهات العشرة على الخدمات الحقيقية (بوابة المرحلة 1)

مع النوافذ الأربع أعلاه + `commands` (ينفّذ "نعم" على أسئلة الـ AI)، وبعد "AI ready":

```bash
python pi/run_scenarios.py                         # العشرة — المتوقع: 10 / 10 PASS
python pi/run_scenarios.py forgot_light guard_hit  # بعضها
```
نفس `pi/scenarios.py` الذي يستعمله التوأم، يعمل داخل `automation` عبر `pi/scenario_bridge.py`: العالم يتحرك عبر `hub/test/world`، والقرارات تمر بالطريق الحقيقي (MQTT ← `automation` ← `set` ← العقدة)، وإجاباتك على الأسئلة تُكتب في Firebase كما يفعل التطبيق.

### الباب (اختبر الأمان)

في كونسول `fake_nodes.py`: `card 1` يفتح، و`card wrong` ثلاث مرات ← إنذار أحمر، و`visitor 1` ← تنبيه بعد 5 ث. القطع القديمة: `pin wrong` خمس مرات ← قفل 60 ث، `pin ok` أثناء القفل يُرفض، `finger 1` يفتح ويصفّر، `door` يعرض حالة الحارس.
ذاكرة الباب الدائمة: `pi/.flash/door.json` (احذفه لإعادة ضبط المصنع). اختبارات: `python -m unittest discover -s pi/tests`

## العقد الوهمية وحدها

يحتاج Mosquitto (على Windows: `winget install --id EclipseFoundation.Mosquitto --source winget`، يعمل كخدمة تلقائياً) و`pip install "paho-mqtt>=2.0,<3"`.

```bash
# نافذة 1: كل ما تقوله العقد
"C:\Program Files\mosquitto\mosquitto_sub.exe" -h localhost -t "home/#" -v

# نافذة 2: العقد (اكتب help لترى الأوامر: press، move، finger، unplug ...)
python pi/fake_nodes.py
python pi/fake_nodes.py --only living --broken bathroom/temp
```

## تشغيل المحاكي

```bash
# الطرفية 1 (من جذر المشروع)
firebase emulators:start

# الطرفية 2
python pi/sim_house.py --fast
```

| الخيار | ماذا يحاكي |
|---|---|
| `--fast` | كل شيء أسرع 10 مرات (القواعد، الملخصات، الذكاء الاصطناعي، أحداث الباب) |
| `--offline living` | عقدة الصالة والمطبخ مفصولة — الأوامر لها تفشل والواجهة تعرض "Offline" |
| `--lockout` | 5 محاولات PIN خاطئة فوراً — تظهر شاشة التنبيه الحمراء |
| `--fail-rate 0.3` | 30% من الأوامر تفشل — لاختبار حالات الخطأ في الواجهة |
| `--reset` | يمسح قاعدة البيانات ويعيد التعبئة من `docs/seed.json` |

## الخدمات القادمة (حسب خارطة الطريق)

عند وصول القطع نضيف هنا بنفس النمط، وكلها تستخدم `firebase_writer.py`:

```
mqtt_ingest.py      MQTT  -> SQLite readings + /home_state
commands.py         /commands -> MQTT .../set   (نفس منطق handle_commands في المحاكي)
automation.py       القواعد + تنفيذ ai_schedule
camera.py           PIR الخارجي -> تسجيل فيديو على الـ Pi
fake_nodes.py       يحاكي ESP32 على MQTT (المرحلة 2 من تبديل مصدر البيانات)
systemd/*.service   تشغيل كل خدمة تلقائياً
```
