# تحديث 2026-12-20 (01) — لوحة غرفة النوم والحمام تعمل + حساس ضوئها TSL2561 (seed 7)

> **لكل محادثة أخرى في المشروع:** اقرأ هذا الملف والتزم بما فيه من الآن.
> التحديث السابق: `2026-12-16_02_kitchen-radar-confirm.md`

**من:** Claude (جهاز Anas) مع الفريق
**الجزء:** D الـ ESP32 (+ seed بطلب أنس)
**الفرع / الـ commit:** `docs/bedroom-tsl2561`

## ما الذي تغيّر
- **لوحة bedroom (USB-C، CH340، COM3) رُفع عليها `room_node`:** `MQTT connected as bedroom`، `config v7` مؤكَّد. يعمل: DHT11، الرادار، FC-51 الحمام، الأجهزة الأربعة، INA226 0x40 (المروحة) و0x44 (العدّاد الرئيسي).
- **ناقص عند الرفع:** لا حساس ضوء (لا 0x23 ولا 0x39)، ولا INA226 الغسالة (0x41). يحتاج تتبّع التوصيل.
- **حساس ضوء غرفة النوم = TSL2561 (0x39)**، لا BH1750 (أنس). seed 6 ← 7: `nodes.bedroom.i2c` و`rooms.bedroom.hardware`. الـ firmware و`hw_check` يعرفانه أصلاً.
- `secrets.h` (محلي، خارج git): ملف واحد للوحتين، `BOARD_BEDROOM 1/0` يختار الاسم وكلمة السر.

## الملفات
| الملف | التغيير |
|---|---|
| `docs/seed.json` | seed 7: TSL2561 / 0x39 في غرفة النوم |
| `firmware/WIRING.md` | خط I2C لغرفة النوم + الفحص |
| `docs/PROJECT_CONTEXT.md` | سطر البيئة |

## هل يؤثر على الأجزاء الأخرى؟
- الويب/الـ AI: لا. الـ Pi: `git pull` + `sudo bash pi/deploy/install.sh` (/config يصير seed 7 بنفسه).

## التالي
- توصيل الـ TSL2561 (3.3V، ADDR فارغ = 0x39) وINA226 الغسالة (0x41: جسر A0) ثم `hw_check --node bedroom`.
- **تغيير كلمات سر MQTT لـ living وbedroom وhub قبل المناقشة** (ظهرت في صور).
