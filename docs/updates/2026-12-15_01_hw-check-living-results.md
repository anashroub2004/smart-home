# تحديث 2026-12-15 (01) — نتائج فحص لوحة غرفة المعيشة (living) بـ `hw_check.py` على الـ Pi

> **لكل محادثة أخرى في المشروع:** اقرأ هذا الملف والتزم بما فيه من الآن.
> التحديث السابق: `2026-12-14_02_hw-check.md`

**من:** Claude على الـ Pi (fares-desktop) مع الفريق
**الجزء:** B الـ Pi + D الـ ESP32 (فحص قطع فقط، لا تغيير في الكود)
**الفرع / الـ commit:** `main`

## ما الذي تغيّر
- **على الـ Pi:** `git pull` حتى `5c4f562` (PR #17–#28)، ثم `sudo bash pi/deploy/install.sh`.
  - الخدمات تعمل من **`/opt/smart-home`** (ليس `~/smart-home`): `git pull` وحده لا يكفي، يجب تشغيل `install.sh` بعده.
  - بعد التحديث: `/config` صار v5 (seed 4)، والخدمات الأربع `active`.
- **الشبكة:** الـ Pi الآن على **`10.3.20.168`** (شبكة `10.3.20.x`)، ولوحة living على `10.3.20.198`.
  - `secrets.example.h` و `node_test.ino` و `esp_a_test.ino` ما زالت على `192.168.0.132`. لوحتا bedroom و door **لم تتصلا** اليوم (لا اتصال على المنفذ 1883).
- **فحص لوحة living فقط** (`--node living`، يغطي الصالة والمطبخ) خمس مرات، وتغيّرت الكهرباء بينها.

## نتائج الفحص خطوة بخطوة
| الفحص | OK | WARN | FAIL | الكهرباء | الملاحظة |
|---|---|---|---|---|---|
| 1 (11:02) | 8 | 2 | 2 | 4×AA | الرادار صامت · INA226 0x40 يقرأ 0 W والمروحة مطفأة، ولا قراءة أبداً بعد تشغيلها · I2C "all 2 parts answer" |
| 2 (11:06) | 12 | 0 | 3 | 4×AA | **اللوحة أعادت التشغيل** بعد تشغيل السيرفو (`node living OFFLINE` 11:05:22، بعد 8 ث من زر المروحة) |
| 3 (11:16) | 10 | 1 | 4 | 4×AA + مكثّف 1000µF/16V | الرادار صار يرسل · `the board restarted when it switched on` · **INA226 0x40 لم يعد يرد أبداً** (حتى والمروحة مطفأة) |
| 4 (11:58) | 9 | 2 | 2 | **باور بانك 5V/2.4A** | **لا إعادة تشغيل بعد الآن** · FC-51 الصالة "always 1" |
| 5 (12:03) | **10** | **1** | **2** | باور بانك | الحالة الأخيرة (تحت) |

## الحالة الأخيرة (فحص 5) — النص الكامل
```
== node living
  [ OK ] node                   online
  [INFO] i2c expected           0x39 0x40
  [INFO] I2C bus                works (1 of 2 answer): the faults are only in living_fan INA226 0x40 (their address or their own wires)
   room kitchen
  [ OK ] pir                    saw motion and its end
  [ OK ] wall switches          kitchen_light pressed and reported
   room living
  [ OK ] temp                   19.4 (changed)
  [ OK ] hum                    45 (changed)
  [ OK ] lux                    90 (changed)
  [WARN] mmwave                 always 1 (motion) during the whole check
  [ OK ] pir                    saw motion and its end
  [FAIL] living_fan power       no reading in 75 s
  [ OK ] wall switches          living_fan, living_light pressed and reported
== devices living / kitchen
  [ OK ] kitchen_light          node obeyed on/off (relay GPIO27)
== devices living / living
  [FAIL] living_fan             switched on, but no reading at all from INA226 0x40
  [ OK ] living_light           node obeyed on/off (relay GPIO26); room lux 80 -> 90
10 OK, 1 warnings, 2 failures
```

## المشاكل المفتوحة
1. **INA226 0x40 (living_fan) لا يرد على I2C.** خط I2C سليم (TSL2561 0x39 يرد).
   - في الفحص 1 كان يرد والمروحة مطفأة (0 W)، ثم لا قراءة إطلاقاً بعد تشغيلها. منذ الفحص 3 لا يرد أبداً.
   - لم يُفحص بعد: قائمة عناوين I2C في Serial Monitor عند الإقلاع، وأسلاك القطعة الأربعة، وجسور A0/A1.
2. **السيرفو FS90R على بطاريات 4×AA أعاد تشغيل الـ ESP32** حتى مع مكثّف 1000µF. انحلّت بالباور بانك. القرار: لا بطاريات AA للمحركات.
3. **الرادار LD2410C:** يرسل الآن، لكن "always 1" طوال الفحص (قد يكون وجود شخص أو المروحة). يحتاج فحصاً والغرفة فارغة.
4. **FC-51 الصالة:** "always 1" في الفحص 4، ثم سليم في الفحص 5 (سلك مرتخٍ على الأغلب).

## نقاط للنقاش في الكود (على اللابتوب الآخر)
- `firmware/room_node/room_node.ino` `readPower()`: إذا فشل `i2cHas()` تُرجع `inaWatts()` قيمة `NAN` ويُتخطّى الجهاز **بصمت**. لا رسالة للـ Pi ولا سطر في Serial، فلا نعرف هل القطعة مفقودة من البداية أم تسقط أثناء دوران المحرك.
- لا يوجد تهيئة (config/calibration) للـ INA226 في الفيرموير. يعتمد على القيم الافتراضية للقطعة.
- `pi/hw_check.py`: نص النصيحة عند إعادة التشغيل يذكر "servo" دائماً، والـ hint الخاص بـ INA226 واحد لكل الحالات (مفقود من البداية / يسقط مع المحرك).
- مقترح سابق (`2026-12-14_02`): رسالة `home/<node>/diag` من العقد (قطع I2C الموجودة، الرادار، قوة الواي فاي). كانت ستحسم المشكلة 1 مباشرة. يغيّر `docs/contract.md`.

## الملفات التي تغيّرت
| الملف | التغيير |
|---|---|
| `docs/updates/2026-12-15_01_hw-check-living-results.md` | جديد (هذا الملف) |

## هل غيّرت شيئاً مشتركاً؟ (عقد البيانات، MQTT، seed، القواعد)
- لا.

## هل يؤثر على عمل الأجزاء الأخرى؟
| الجزء | التأثير |
|---|---|
| A الويب | لا شيء |
| B الـ Pi | لا تغيير. تذكير: التحديث = `git pull` ثم `sudo bash pi/deploy/install.sh` |
| C الذكاء الاصطناعي | لا شيء |
| D الـ ESP32 | INA226 المروحة، الكهرباء (باور بانك)، وعنوان الـ Pi الجديد للوحات الأخرى |

## ما يجب تنفيذه بعد هذا التحديث
- `git checkout main` ← `git pull`
- نشر Hosting؟ / `--reset`؟ / Rules؟ ← لا

## قرارات جديدة (تُنسخ أيضاً إلى PROJECT_CONTEXT.md)
- السيرفوات تأخذ كهرباءها من مصدر 5V قوي (باور بانك 2.4A أو محوّل + buck على 5.0V)، لا من بطاريات AA.

## التالي في هذا الجزء
- Serial Monitor (115200) + زر EN: أي عناوين I2C تظهر على لوحة living؟ ثم إصلاح INA226 0x40 وإعادة `--only-i2c`.
- فحص الرادار والغرفة فارغة.
- تحديث `secrets.h` في لوحتي bedroom و door إلى الشبكة الحالية و `MQTT_HOST "10.3.20.168"`، ثم فحصهما.
