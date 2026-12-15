# 2026-12-15 — حساسا الإضاءة رجعا مكانهما الأول (إياد)

## ما تغيّر
- **الصالة:** `BH1750` (0x23)، طرف `ADDR` فارغ.
- **غرفة النوم:** `TSL2561` (0x39)، طرف `INT` فارغ. العين على وجه القطع.
- `docs/seed.json`: عناوين I2C وقائمة `hardware` للغرفتين، و`seed` صار **5** حتى يتحدّث `/config` الموجود (`upgrade_config` يأخذ القطع من الـ seed).
- `firmware/room_node` **بلا تعديل**: يعرف الحساس من عنوانه. `pi/hw_check.py` يأخذ النوع من `hardware` في الـ seed.
- عُدّلت: `firmware/node_test`، `firmware/WIRING.md`، صورتا `firmware/wiring/rooms/room_1_living.png` و`room_3_bedroom.png`، ووثائق المجسّم (`cables.md`، `mockup-design.html` ← `mockup-data.json` و`mockup.obj` عبر `make_obj.js`، `placement-ar.html`، `parts-guide-ar.html`).

## ما بقي
- `docs/mockup/parts-guide-ar.pdf` لم يُعَد توليده (ما زال بالترتيب القديم) — يُطبع من `parts-guide-ar.html`.
