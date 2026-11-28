# Changelog ของ requirement

| วันที่ | เรื่อง | ขอโดย | ขนาด | สถานะ |
|---|---|---|---|---|
| 2026-11-27 | เลือกทางที่ 1: เว็บ host บนเครื่อง Orch เอง + Cloudflare Tunnel + Access แทนเว็บกลางบน cloud + agent | ผู้ใช้ | ใหญ่ (เปลี่ยนโครงสร้าง) | accepted |
| 2026-11-27 | เพิ่ม F5 ดูหน้าจอสดของคิว `ui` ขณะ Job ทำงาน (ดูอย่างเดียว) เพราะ UiPath license แบบ Attended ไม่มีฟีเจอร์นี้ | ผู้ใช้ | กลาง (เพิ่มฟีเจอร์ในช่วง 2B) | accepted: ภาพนิ่งอัปเดตทุก 1–2 วินาที (req §8 ข้อ 5) |
| 2026-11-28 | Comodo Auto-Containment บนเครื่อง dev (DEV-NB) sandbox python ทำให้อ่าน SQLite ได้ข้อมูลเก่า, `taskkill` ค้าง, `socket` ใช้ไม่ได้ ต้องกำหนดเงื่อนไขเครื่องที่ติดตั้ง Orch (exclusion ใน security software) และเลือกเครื่องสำหรับ test | พบระหว่างรัน test S1 | กลาง (เพิ่มเงื่อนไขการติดตั้ง ไม่เปลี่ยน scope) | accepted 2026-11-28: req §7 + MANUAL §1; orch.db บนเครื่องนี้ตรวจแล้วไม่มีข้อมูลหาย |
| 2026-11-28 | เพิ่ม `docs/runbook.md` และ `docs/security-check.md` ของ Phase 2A (ตาม benz-mode Operate + security check) มี 3 เรื่องรอเจ้าของระบบตัดสินใจ: viewer เห็น log ทุก run, ระยะเวลาเก็บ `web_audit`, ไม่มี rate limit | ผู้ใช้ | เล็ก (เอกสาร) | done (ร่าง รอ GATE B) |
| 2026-11-28 | Design ของ 2B (F4–F5): ใช้ helper แยก `orch.py screen` ที่รันใน session ของผู้ใช้แทนการแก้ engine, schema v4 (`screen_helper`), เก็บวิดีโอ 7 วันเป็นค่าเริ่มต้น เริ่มเขียนโค้ดหลังผ่าน GATE A และหลัง test ของ 2A ผ่าน | ผู้ใช้ | กลาง (design ตามขอบเขตที่อนุมัติแล้ว ไม่เพิ่ม scope) | accepted 2026-11-28: GATE A ผ่าน (design §9) · test ของ 2A ผ่าน 2026-11-28 เริ่ม B1 ได้ |
| 2026-11-28 | test 2A บนเครื่องที่ไม่มี Comodo พบ 2 bug แล้วแก้: `orch.py web` ที่ไม่ได้ตั้งค่า Access ได้ traceback exit 1 แทน exit 2 (`orch_web` import `orch.py` ซ้ำเป็นโมดูลที่สอง, `edd5640`) และ stress test นับบรรทัด `queued from web` ตอน Pending ว่าเป็นช่วงที่ run ทำงาน จึงรายงาน overlap ผิด (`ad65b2d`) หลังแก้ test ทั้งชุดผ่านและ stress ผ่าน 3 รอบ | พบระหว่าง test | เล็ก (bug fix) | done |
