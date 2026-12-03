# Runbook: Orch (engine + หน้าเว็บ + วิดีโอและหน้าจอสด, Phase 2)

Level: R · เขียนเมื่อ 2026-11-28 (เพิ่มส่วน 2B: ตัวจับภาพ วันเดียวกัน) · สถานะ: **ร่าง ยังไม่ผ่าน GATE B** (ช่องที่มี `<...>` ให้แต่ละองค์กรกรอกตอนติดตั้ง)

เอกสารนี้ใช้กับเครื่องที่ติดตั้ง Orch ไว้แล้ว รายละเอียดการตั้งค่าอยู่ใน `docs/MANUAL.md` ส่วนการทำงานภายในอยู่ใน `docs/TECHNICAL.md`

## 1. เจ้าของและผู้ติดต่อ

| บทบาท | ใคร | หน้าที่ |
|---|---|---|
| เจ้าของระบบ (owner) | `<ชื่อ/ตำแหน่ง ฝ่าย IT>` | รับผิดชอบเครื่อง Orch, อนุมัติการเปลี่ยนแปลง, ดูแล backup |
| ผู้ติดต่อสำรอง | `<ชื่อ/ตำแหน่ง>` | แทนเจ้าของเมื่อไม่อยู่ |
| เจ้าของบัญชี Cloudflare | `<ชื่อ/ตำแหน่ง>` | Tunnel, Access application, policy, login methods |
| เจ้าของโค้ด | ผู้ดูแล repo `TaskOrchestrator` | แก้ bug และออกเวอร์ชันใหม่ |

**ช่องทางแจ้งปัญหา:** `<อีเมล/ช่องแชตของทีม>` แจ้งพร้อมเวลาที่เกิด, ชื่อ Job หรือเลข run และสิ่งที่เห็นบนหน้าจอ

## 2. ส่วนประกอบบนเครื่อง

| ส่วน | ชื่อใน Task Scheduler / Windows | รันในนาม | log |
|---|---|---|---|
| engine ของแต่ละคิว | `Orch Engine (<คิว>)` | SYSTEM (boot) หรือ user ของ robot (logon) | `C:\Orch\logs\engine-<คิว>.log` |
| หน้าเว็บ | `Orch Web` | SYSTEM (boot) | `C:\Orch\logs\web.log` |
| ตัวจับภาพ (วิดีโอ + หน้าจอสด) ของคิว เช่น `ui` | `Orch Screen (<คิว>)` | user ของ robot (logon) เหมือน engine คิวนั้น | `C:\Orch\logs\screen-<คิว>.log` และ `ffmpeg-<คิว>.log` |
| ffmpeg (โปรแกรมภายนอก ไม่ใช่ส่วนของ Orch) | ถูกเปิดโดยตัวจับภาพ | user ของ robot | ใน `ffmpeg-<คิว>.log` |
| Tunnel | service `cloudflared` (ไม่ใช่ส่วนของ Orch) | LocalSystem | Event Viewer ของ service |
| ฐานข้อมูล | `C:\Orch\orch.db` (+ `-wal`, `-shm`) | | |
| วิดีโอของงานที่ล้มเหลว / ภาพสด | `C:\Orch\videos\run-<id>-<n>.mp4` / `C:\Orch\screen\<คิว>.jpg` (มีเฉพาะตอนมีคนดู) | | |
| ติดตั้ง/ถอน | `C:\Orch\logs\setup-*.log`, `uninstall-*.log` | | |

ค่าที่ตั้งไว้ระดับเครื่อง (ไม่ใช่ความลับ): `ORCH_WEB_TEAM`, `ORCH_WEB_AUD` และถ้าใช้ตัวจับภาพ `ORCH_FFMPEG` (path ของ ffmpeg.exe ถ้าไม่ได้อยู่ใน PATH ของ user ของ robot)
และ `ORCH_VIDEO_DAYS` (จำนวนวันที่เก็บวิดีโอ ค่าเริ่มต้น 7) ส่วน `ORCH_AUDIT_DAYS` คือจำนวนวันที่เก็บ `web_audit` (ค่าเริ่มต้น 365 เว็บอ่านตอนเริ่ม)
เวอร์ชันของ ffmpeg ที่ติดตั้ง: `<เช่น 9.1 Gyan full build, ติดตั้งเมื่อ ...>` (ตรวจด้วย `ffmpeg -version` ในนามของ user ของ robot)
ความลับมีตัวเดียวคือ token ของ Tunnel ซึ่งอยู่ใน service ของ `cloudflared` เท่านั้น **ห้ามคัดลอกลงเอกสาร, chat หรือ repo**

## 3. ตรวจว่าระบบปกติ

ทำทุกเช้าหรือเมื่อมีคนแจ้ง (PowerShell แบบ Administrator):

```powershell
Get-ScheduledTask 'Orch Engine (*)', 'Orch Web', 'Orch Screen (*)' -ErrorAction SilentlyContinue | Select TaskName, State   # ต้องเป็น Running
Get-Service cloudflared | Select Status                                       # ต้องเป็น Running
cd C:\Orch; python orch.py runs --limit 20                                     # มีงานจบเป็น Succeeded ตามรอบ
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8765/api/state            # ต้องได้ 401 (เว็บทำงานและตรวจการล็อกอิน)
Get-Content C:\Orch\logs\screen-ui.log -Tail 5                                 # ถ้าใช้ตัวจับภาพ: ไม่มี ERROR / not started
"{0:N0} MB" -f ((Get-ChildItem C:\Orch\videos -File | Measure-Object Length -Sum).Sum / 1MB)   # ขนาดวิดีโอที่เก็บอยู่
```

บนหน้าเว็บ (operator): หน้า **ภาพรวม** การ์ดของคิว `ui` ต้องขึ้น "ตัวจับภาพ ● ทำงาน" และป้ายมุมขวาบนต้องไม่เป็นสีส้ม "ข้อมูลเก่า"

สัญญาณผิดปกติ:
- GUI แถบบนเป็น `○ stopped` นานเกิน 5 นาที (task เปิด engine ใหม่ทุก 5 นาที)
- มี run ค้าง `Pending` นานกว่ารอบปกติ (engine ของคิวนั้นไม่ทำงาน หรือคิวถูก pause)
- `Dead` ใหม่ ๆ ใน `orch.py runs --status Dead`
- ใน log มีคำว่า `database is locked`, `Traceback`, `engine error` หรือใน `web.log` มี status `500`
- `Invoke-WebRequest` ด้านบนได้ **200** แทน 401 = **เว็บไม่ตรวจการล็อกอิน ให้ปิดเว็บทันที** (หัวข้อ 4)
- ตัวจับภาพ: `screen-<คิว>.log` มี `not started` (เช่นหา ffmpeg ไม่เจอ) หรือ `recording failed`, `ffmpeg-<คิว>.log` มีข้อความ (ปกติว่าง),
  log ของ run มี `screen recording skipped` หรือ `screen recording stopped` (ดิสก์ว่างต่ำกว่า 2,000 MB)
- งานคิว `ui` ที่ล้มเหลวแต่ไม่มีวิดีโอ ทั้งที่ตัวจับภาพทำงาน (ดูหัวข้อ 7)
- มี `ffmpeg.exe` ค้างใน Task Manager ทั้งที่ไม่มีงานรันและไม่มีคนดูหน้าจอสดนานเกิน 1 นาที

ตอนนี้ Orch ไม่ส่งแจ้งเตือนเอง ถ้าต้องการ ให้สร้าง Job ที่ตรวจข้อข้างบนแล้วส่งอีเมลหรือข้อความ (เป็น change request แยก)

## 4. เปิด ปิด รีสตาร์ท

| ต้องการ | คำสั่ง (PowerShell แบบ Administrator) |
|---|---|
| หยุด engine ชั่วคราว (กลับมาเองใน 5 นาที) | `python C:\Orch\orch.py stop-engine --queue <คิว>` |
| หยุด engine ถาวร | `Disable-ScheduledTask 'Orch Engine (<คิว>)'` แล้ว `python C:\Orch\orch.py stop-engine --queue <คิว>` |
| เปิด engine กลับ | `Enable-ScheduledTask 'Orch Engine (<คิว>)'; Start-ScheduledTask 'Orch Engine (<คิว>)'` |
| **ปิดหน้าเว็บทันที** | `Disable-ScheduledTask 'Orch Web'; Stop-ScheduledTask 'Orch Web'` (engine และงานทำต่อตามปกติ) |
| ตัดการเข้าจากอินเทอร์เน็ตทั้งหมด | ปิด Tunnel หรือ Access application ใน Cloudflare dashboard หรือ `Stop-Service cloudflared` |
| เปิดหน้าเว็บกลับ | `Enable-ScheduledTask 'Orch Web'; Start-ScheduledTask 'Orch Web'` |
| ให้เว็บอ่านค่า `ORCH_WEB_*` ใหม่ | `Stop-ScheduledTask 'Orch Web'; Start-ScheduledTask 'Orch Web'` |
| **ปิดวิดีโอและหน้าจอสด** | `Disable-ScheduledTask 'Orch Screen (ui)'; Stop-ScheduledTask 'Orch Screen (ui)'` (ffmpeg หยุดตาม engine และงานทำต่อตามปกติ) |
| เปิดตัวจับภาพกลับ / ให้อ่าน `ORCH_FFMPEG` หรือ `ORCH_VIDEO_DAYS` ใหม่ | `Enable-ScheduledTask 'Orch Screen (ui)'; Stop-ScheduledTask 'Orch Screen (ui)'; Start-ScheduledTask 'Orch Screen (ui)'` |
| ก่อน reboot เครื่อง | `stop-engine` ทุกคิวที่มีงานสำคัญกำลังรัน (reboot = หยุดกะทันหัน งานที่รันอยู่จะเป็น `engine lost`) |

**ห้าม** ใช้ End ใน Task Scheduler, `Stop-ScheduledTask` หรือ kill กับ **engine** (งานจะจบเป็น `engine lost` และโปรเซสลูกอาจค้าง)
กับ `Orch Web` และ `Orch Screen (*)` ใช้ได้ เพราะทั้งสองไม่ได้ถืองานไว้ ถ้าหยุดตัวจับภาพระหว่างอัด ส่วนที่อัดได้แล้วยังเปิดได้ และตัวจับภาพตัวถัดไปจะตัดสินว่าเก็บหรือลบ

## 5. สิทธิ์ (access list)

| ใคร | ทำอะไรได้ | ตั้งที่ไหน |
|---|---|---|
| Administrators ของเครื่อง | ทุกอย่าง รวมถึงแก้ไฟล์ใน `C:\Orch` | Windows |
| account ใน `setup.bat -AllowUser` และ user ของ engine แบบ logon | เขียน `C:\Orch` ได้ = **เท่ากับ admin ของเครื่อง** | `setup.bat` |
| คนที่ผ่าน Cloudflare Access | เปิดหน้าเว็บ (viewer: ดูสถานะและบรรทัดของ Orch ใน log แต่ไม่เห็น output ของงาน หน้าจอสด และวิดีโอ) | Access policy ใน Cloudflare |
| operator ของเว็บ | สั่งรัน Job ที่เปิด Remote run, ยกเลิกงาน, **ดูหน้าจอสดและวิดีโอ** (อาจมีข้อมูลลูกค้า) | `python orch.py web-user operator EMAIL` |
| Job ที่สั่งจากเว็บได้ | เฉพาะที่เปิด Remote run | GUI หรือ `orch.py change <job> --remote-run` บนเครื่องเท่านั้น |
| ไฟล์ใน `C:\Orch\videos`, `C:\Orch\screen` | SYSTEM, Administrators และ user ของ robot เท่านั้น (ผู้ใช้อื่นบนเครื่องเปิดไม่ได้) | `setup.ps1` ตั้งให้ทุกครั้งที่รัน |

ทุกการดูหน้าจอสด (`screen`) และวิดีโอ (`video`) อยู่ใน `python orch.py web-user audit` พร้อมอีเมลและเวลา
audit เก็บ 1 ปี (`ORCH_AUDIT_DAYS`) เว็บลบแถวที่เก่ากว่านั้นเองทุกชั่วโมง ถ้าต้องเก็บไว้เป็นหลักฐานนานกว่านั้น ให้ export ออกก่อน

ดูรายชื่อปัจจุบัน: `python orch.py web-user list` · ดูว่าใครสั่งอะไรจากเว็บ: `python orch.py web-user audit`
ถอด operator: `python orch.py web-user remove EMAIL` (มีผลกับ request ถัดไปทันที ไม่ต้องรีสตาร์ท)
ถ้าบัญชีของ operator อาจถูกยึด: ถอดสิทธิ์ใน Orch และเอาอีเมลออกจาก Access policy แล้วดู `web-user audit` ย้อนหลัง

## 6. Backup และ restore

- **อะไร:** `C:\Orch\orch.db` (Job, schedule, ประวัติ run, log, ผู้ใช้เว็บ และ audit) ไฟล์อื่นได้จาก zip ของ Orch
- **อย่างไร:** งาน Orch ที่รัน `tools\backup_db.py` ทุกคืน (สร้างเองครั้งเดียวตาม `docs/MANUAL.md` §10.6) เก็บสำเนาล่าสุด N ชุด
- **เก็บที่ไหน:** `<โฟลเดอร์ backup บนเครื่อง>` และสำเนานอกเครื่อง `<ที่เก็บนอกเครื่อง>` (MANUAL §10.6.4)
- **ก่อนอัปเดตเป็น Phase 2 (schema v5):** สั่ง backup ด้วยมือหนึ่งครั้งก่อนรัน `setup.bat` (MANUAL §1.3 ขั้น 4) Orch Phase 1 ยังเปิด DB ที่ migrate แล้วได้ แต่ถ้าข้อมูลเสียต้อง restore จาก backup นี้
- **วิดีโอไม่ถูก backup** โดยตั้งใจ (ข้อมูลชั่วคราวที่อาจมีข้อมูลลูกค้า) ถ้าต้องเก็บวิดีโอของงานไหนไว้เป็นหลักฐาน ให้คัดลอกออกเองก่อนครบ `ORCH_VIDEO_DAYS`
- **restore:** ตาม MANUAL §10.6.5: Disable task ของ Orch ทุกตัว → `stop-engine` ทุกคิว และหยุด `Orch Web` กับ `Orch Screen (...)` (เปิด DB ค้างไว้)
  → ย้าย `orch.db`, `-wal`, `-shm` ออก (ต้องตรวจว่าย้ายได้จริง) → คัดลอกไฟล์ backup มาแทน → `orch query` → เปิด task กลับ
- **ผลการลอง restore:** 2026-11-29 TEST-PC ซ้อมกับสำเนา (ไม่แตะ DB จริง): backup `orch-20261129.db` (schema 2) เปิดด้วย Orch Phase 2 ได้ Job ครบ `integrity_check` ok และ migrate เป็น v5 เอง · พบว่าขั้นตอนเดิมใน MANUAL ไม่หยุดหน้าเว็บและตัวจับภาพ และ `Move-Item -ErrorAction SilentlyContinue` จบเงียบทั้งที่ย้ายไฟล์ที่ถูกเปิดไม่ได้ แก้แล้ว
  · 2026-11-29 14:46 TEST-PC restore จริงตาม MANUAL §10.6.5 ที่แก้แล้ว (PowerShell แบบ Administrator) จาก backup ที่ทำก่อนหน้า 10 วินาที:
  ย้าย `orch.db`, `-wal`, `-shm` ได้ครบ, Job 8 ตัว run 36 รายการ id ล่าสุด 110 ตรงกับก่อน restore, `integrity_check` ok,
  งานหยุดประมาณ 15 วินาที หลังเปิด task กลับ engine ทั้งสองคิวและตัวจับภาพทำงาน งานทดสอบสำเร็จทั้งสองคิว ✅

## 7. ปัญหาที่พบบ่อย

| อาการ | สาเหตุที่เป็นไปได้ | แก้ |
|---|---|---|
| งานค้าง Pending | engine ของคิวไม่ทำงาน, คิวถูก pause, คิว `ui` แต่ไม่มีคน login | ดู GUI แถบบน, `orch.py resume --queue <คิว>`, login ด้วย user ของ robot |
| เว็บตอบ `401 not signed in` ทุกครั้งหลังล็อกอิน | `ORCH_WEB_AUD` / `ORCH_WEB_TEAM` ไม่ตรงกับ Access application | แก้ด้วย `setx /M` แล้วรีสตาร์ท `Orch Web` |
| เว็บตอบ `503 cannot fetch ... signing keys` | เครื่องออกไป `https://<team>/cdn-cgi/access/certs` ไม่ได้ | ตรวจ proxy/firewall |
| เปิด URL แล้วเว็บไม่ขึ้นเลย | `Orch Web` หรือ `cloudflared` ไม่ทำงาน, port ใน Tunnel ไม่ตรง | หัวข้อ 3 และ MANUAL §9.3 |
| กดปุ่มรันไม่ได้ | ไม่ได้เป็น operator หรือ Job ไม่ได้เปิด Remote run หรือ Job ถูกปิด | หัวข้อ 5 |
| ยกเลิกงาน UiPath ที่รันอยู่แล้ว robot ยังทำต่อ | ข้อจำกัดเดิม (TECHNICAL §19) Orch หยุดได้แค่ `UiRobot.exe` | หยุด job ใน UiPath Assistant เอง |
| engine/เว็บเห็นข้อมูลไม่ตรงกัน, `taskkill` ค้าง, `WSAStartup failed 10107`, PowerShell ค้าง | security software sandbox Python (เช่น Comodo Auto-Containment) | ให้ IT ตั้ง exclusion ตาม MANUAL §1 แล้ว Reset Containment |
| `database is locked` ใน log | มีโปรแกรมอื่นเปิด `orch.db` ค้าง หรือ DB อยู่บน network share | ปิดโปรแกรมนั้น ย้าย DB ไว้บนดิสก์ในเครื่อง |
| หน้าเว็บขึ้น "ตัวจับภาพของคิวนี้ไม่ทำงาน" | task `Orch Screen (ui)` ไม่ได้รัน, user ของ robot ยังไม่ได้ login หรือตัวจับภาพไม่ยอมเริ่ม | ดู `screen-ui.log` บรรทัด `not started` ถ้าหา ffmpeg ไม่เจอ ให้ลง ffmpeg ในนามของ user นั้นหรือตั้ง `setx /M ORCH_FFMPEG` ถ้าเป็นเรื่อง session 0 ให้ติดตั้งใหม่ด้วย `setup-ui.bat -Screen` |
| งานล้มเหลวแต่ไม่มีวิดีโอ | งานจบเร็วกว่า 1 วินาที, ตัวจับภาพไม่ได้รันตอนนั้น, ดิสก์ว่างน้อย (`screen recording skipped` ใน log ของ run) หรือ ffmpeg error (`ffmpeg-ui.log`) | แก้ตามสาเหตุ ถ้า ffmpeg error ให้ลองรันคำสั่งใน design §9.4 ด้วยมือในนามของ user ของ robot |
| วิดีโอหรือหน้าจอสดเป็นสีดำ | หน้าต่าง Remote Desktop ถูกย่อหรือตัดการเชื่อมต่อ | ข้อจำกัดที่รู้ (MANUAL §9.4) ให้ login ที่หน้าเครื่องหรือเปิดหน้าต่าง RDP ค้างไว้ |
| robot ช้าลงหลังติดตั้งตัวจับภาพ | ffmpeg ใช้ CPU (วัดได้ประมาณ 17% ของ 1 core ที่ 5 fps บนเครื่อง dev) | ปิดตัวจับภาพเพื่อยืนยัน ถ้าใช่ ให้แจ้งเจ้าของโค้ดเพื่อลด `VIDEO_FPS` |
| ดิสก์เต็มเพราะวิดีโอ | งานล้มเหลวบ่อยและยาว | ลด `ORCH_VIDEO_DAYS` แล้วรีสตาร์ทตัวจับภาพ หรือลบไฟล์เก่าใน `C:\Orch\videos` เอง (Orch หยุดอัดเองเมื่อดิสก์ว่างต่ำกว่า 2,000 MB) |

## 8. Rollback

| ระดับ | ทำอย่างไร | ผลกระทบ |
|---|---|---|
| ปิดเว็บอย่างเดียว | หัวข้อ 4 "ปิดหน้าเว็บทันที" + ปิด Tunnel | ไม่มีผลกับ engine และงาน |
| ปิดวิดีโอและหน้าจอสด (2B) | `Unregister-ScheduledTask 'Orch Screen (ui)' -Confirm:$false` แล้วลบ `C:\Orch\videos` และ `C:\Orch\screen` ได้ | ไม่มีผลกับ engine, เว็บ และงาน โค้ดรุ่นก่อน 2B เปิด DB v4 ได้ (ตาราง `screen_helper` ถูกมองข้าม) |
| กลับไปใช้โค้ด Phase 1 | แตก zip รุ่นก่อนแล้ว `setup.bat` ทับ (`Orch Web` ให้ลบเองด้วย `Unregister-ScheduledTask 'Orch Web'`) | `orch.py` รุ่นก่อนยังเปิด DB v3 ได้ คอลัมน์และตารางใหม่ถูกมองข้าม |
| กลับไปใช้ DB ก่อน migrate | restore จาก backup ที่ทำก่อนอัปเดต (หัวข้อ 6) | ประวัติ run หลังวันที่ backup หายไป |

## 9. การเปลี่ยนแปลง

- ทุกการเปลี่ยนแปลง (Job สำคัญ, สิทธิ์, ค่า Cloudflare, เวอร์ชันของ Orch) บันทึกใน `docs/changelog.md` ก่อนทำ
- การเปลี่ยนที่กระทบเครื่องจริง (อัปเดตเวอร์ชัน, เปลี่ยน Access policy, เพิ่ม operator) ต้องให้เจ้าของระบบอนุมัติก่อน
- อัปเดตเวอร์ชัน: แตก zip ใหม่ แล้วรัน `update.bat` ขณะ login ด้วย user ของ robot (backup และติดตั้งทุกคิวให้ในรอบเดียว MANUAL §1.3 "อัปเดตทุกคิวในรอบเดียว") หรือทำเองทีละขั้น: backup ก่อน รัน `setup.bat` (ใส่ `-Web` ถ้าใช้หน้าเว็บ) และ `setup-ui.bat` สำหรับคิว `ui` จากนั้นทำหัวข้อ 3
  (setup จัดการเฉพาะคิวที่สั่ง: `setup-ui.bat` หยุดและเปิด `Orch Screen (ui)` ที่มีอยู่ให้เองแม้ไม่ใส่ `-Screen` แต่ `setup.bat` ของคิว `default` ไม่แตะตัวจับภาพของคิว `ui`)
- อัปเดต ffmpeg: Orch ไม่อัปเดตให้ ให้ผู้ดูแลอัปเดตเอง (เช่น `winget upgrade Gyan.FFmpeg` ในนามของ user ของ robot) แล้วรีสตาร์ทตัวจับภาพและบันทึกเวอร์ชันในหัวข้อ 2
- ทบทวนทุกเดือน: อ่าน log ย้อนหลัง, ตรวจว่า backup ยังรันและ restore ได้, ตรวจรายชื่อ operator และ Access policy, ตรวจว่าคนที่ login เข้าเครื่องได้ (`Get-LocalGroupMember Users` และ `'Remote Desktop Users'`) เป็นคนในทีมเท่านั้น เพราะทุกคนบนเครื่องอ่าน `orch.db` ได้,
  ดู `web-user audit` ว่าใครดูหน้าจอสดและวิดีโอบ้าง, ตรวจขนาด `C:\Orch\videos`, บันทึกผลใน `docs/changelog.md`

## 10. ยังไม่ได้ตรวจ (ต้องทำก่อน GATE B)

- [x] ติดตั้งหรืออัปเดตจาก Phase 1 ตาม MANUAL §1.3 ส่วน ก–ข แล้วงานเดิมทำงานเหมือนเดิม (ขั้น 9)
      (2026-11-29 TEST-PC: schema 2 → 5, Job 3 ตัวและ run 30 รายการครบ, งานทดสอบสำเร็จทั้งคิว `default` และ `ui`)
- [x] ลอง restore จาก backup จริงหนึ่งครั้ง (หัวข้อ 6) · 2026-11-29 TEST-PC ตาม MANUAL §10.6.5 ข้อมูลครบ งานหยุดประมาณ 15 วินาที
- [x] จำลองความล้มเหลวหนึ่งครั้งแล้วเห็นสัญญาณตามหัวข้อ 3 (เช่น kill `Orch Web` แล้วกลับมาเองภายใน 5 นาที และ `Invoke-WebRequest` ได้ 401 อีกครั้ง)
      (2026-12-03 TEST-PC: `Stop-Process -Force` pythonw ของ `Orch Web` เวลา 15:41:05 → task กลับมาเองใน 244 วินาทีด้วย trigger ทุก 5 นาที, `127.0.0.1:8765` ตอบ 401 อีกครั้ง, `orch3.example.com` ส่งไปหน้าล็อกอินตามปกติ, engine ไม่ได้รับผลกระทบ)
- [ ] กรอกชื่อเจ้าของ ผู้ติดต่อ และที่เก็บ backup ในหัวข้อ 1 และ 6
- [x] ทำตาม MANUAL §9.3 กับบัญชี Cloudflare จริง (UAT) รวมการล็อกอินด้วย Google และ Hotmail ผ่าน One-time PIN และยิง request ตรงในนาม viewer (ขั้น 10)
      · 2026-12-03 TEST-PC ผ่าน `orch3.example.com` (team `<team>.cloudflareaccess.com`, Tunnel ของ `cloudflared` เดิมบนเครื่อง):
      ไม่มี cookie / JWT ปลอม / header อีเมลปลอม → Cloudflare ส่งไปหน้าล็อกอิน · viewer: `/api/state` 200 ไม่มี params, ยกเลิก 403 (มีแถว `denied`), POST ไม่มี `X-Orch-Request` 403,
      log ซ่อน output, หน้าจอสดและวิดีโอ 403 · operator (`op@`, `op2@`): สั่งรัน run #119 สำเร็จ, ดูหน้าจอสด, สั่งรัน #120 แล้วยกเลิก → Cancelled, ทุกคำสั่งอยู่ใน `web-user audit`
      · One-time PIN ใน Incognito, อีเมลนอก policy และมือถือ: ผู้ใช้ทดสอบเองและรายงานว่าใช้งานได้ปกติ
      · ระหว่างทาง: IT ส่ง hostname `orch1.example.com` มาแต่ Tunnel ชี้ `orch3` มาที่ 8765 และ `orch3` ยังไม่มี Access ครอบ (Orch ตอบ 401 ทุก request จึงไม่รั่ว) IT เพิ่ม `orch3` เข้า Access application แล้ว
- [ ] ติดตั้งตัวจับภาพด้วย `setup-ui.bat -Screen` บนเครื่องจริง บันทึกเวอร์ชันของ ffmpeg ในหัวข้อ 2 และไล่ checklist "Phase 2B" ใน README
      (ข้อที่ทำแล้วบนเครื่อง dev: วิดีโอของงานที่ล้มเหลว, ไฟล์ที่ถูก kill ยังเปิดได้, ภาพสดไม่ค้างเมื่อเว็บอ่านถี่ ๆ, CPU ประมาณ 17%)
      2026-11-29 TEST-PC: ติดตั้งแล้ว (ffmpeg 9.1 Gyan full build) ผ่าน 4 ข้อใน README (รวมกรณีไม่มี ffmpeg) เหลือข้อที่ต้องใช้หน้าเว็บและ RDP
- [x] จำลองความล้มเหลวของตัวจับภาพหนึ่งครั้ง (`Stop-ScheduledTask 'Orch Screen (ui)'` ระหว่างงานรัน) แล้วเห็นว่าไม่มี ffmpeg ค้างและ task กลับมาเองภายใน 5 นาที
      (2026-11-29 TEST-PC: ffmpeg หายภายใน 1.1 วินาที task กลับมาใน 140 วินาที engine `ui` รันงานจนจบ)
- [x] เจ้าของระบบตัดสินใจข้อที่ค้างใน `docs/security-check.md` หัวข้อ 8 (2026-11-28 ทำตามคำแนะนำทั้ง 5 ข้อ)
- [x] เจ้าของระบบตัดสินใจเรื่องสิทธิ์อ่าน `orch.db` (`docs/security-check.md` หัวข้อ 8 ข้อ 6: 2026-11-29 ยอมรับให้ Users อ่านได้ตามเดิม)
