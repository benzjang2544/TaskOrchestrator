# Runbook: Orch (engine + หน้าเว็บ Phase 2)

Level: R · เขียนเมื่อ 2026-11-28 · สถานะ: **ร่าง ยังไม่ผ่าน GATE B** (ช่องที่มี `<...>` ให้แต่ละองค์กรกรอกตอนติดตั้ง)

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
| Tunnel | service `cloudflared` (ไม่ใช่ส่วนของ Orch) | LocalSystem | Event Viewer ของ service |
| ฐานข้อมูล | `C:\Orch\orch.db` (+ `-wal`, `-shm`) | | |
| ติดตั้ง/ถอน | `C:\Orch\logs\setup-*.log`, `uninstall-*.log` | | |

ค่าที่ตั้งไว้ระดับเครื่อง (ไม่ใช่ความลับ): `ORCH_WEB_TEAM`, `ORCH_WEB_AUD`
ความลับมีตัวเดียวคือ token ของ Tunnel ซึ่งอยู่ใน service ของ `cloudflared` เท่านั้น **ห้ามคัดลอกลงเอกสาร, chat หรือ repo**

## 3. ตรวจว่าระบบปกติ

ทำทุกเช้าหรือเมื่อมีคนแจ้ง (PowerShell แบบ Administrator):

```powershell
Get-ScheduledTask 'Orch Engine (*)', 'Orch Web' | Select TaskName, State      # ต้องเป็น Running
Get-Service cloudflared | Select Status                                       # ต้องเป็น Running
cd C:\Orch; python orch.py runs --limit 20                                     # มีงานจบเป็น Succeeded ตามรอบ
Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8765/api/state            # ต้องได้ 401 (เว็บทำงานและตรวจการล็อกอิน)
```

สัญญาณผิดปกติ:
- GUI แถบบนเป็น `○ stopped` นานเกิน 5 นาที (task เปิด engine ใหม่ทุก 5 นาที)
- มี run ค้าง `Pending` นานกว่ารอบปกติ (engine ของคิวนั้นไม่ทำงาน หรือคิวถูก pause)
- `Dead` ใหม่ ๆ ใน `orch.py runs --status Dead`
- ใน log มีคำว่า `database is locked`, `Traceback`, `engine error` หรือใน `web.log` มี status `500`
- `Invoke-WebRequest` ด้านบนได้ **200** แทน 401 = **เว็บไม่ตรวจการล็อกอิน ให้ปิดเว็บทันที** (หัวข้อ 4)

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
| ก่อน reboot เครื่อง | `stop-engine` ทุกคิวที่มีงานสำคัญกำลังรัน (reboot = หยุดกะทันหัน งานที่รันอยู่จะเป็น `engine lost`) |

**ห้าม** ใช้ End ใน Task Scheduler, `Stop-ScheduledTask` หรือ kill กับ **engine** (งานจะจบเป็น `engine lost` และโปรเซสลูกอาจค้าง)
กับ `Orch Web` ใช้ได้ เพราะเว็บไม่ได้ถืองานไว้

## 5. สิทธิ์ (access list)

| ใคร | ทำอะไรได้ | ตั้งที่ไหน |
|---|---|---|
| Administrators ของเครื่อง | ทุกอย่าง รวมถึงแก้ไฟล์ใน `C:\Orch` | Windows |
| account ใน `setup.bat -AllowUser` และ user ของ engine แบบ logon | เขียน `C:\Orch` ได้ = **เท่ากับ admin ของเครื่อง** | `setup.bat` |
| คนที่ผ่าน Cloudflare Access | เปิดหน้าเว็บ (viewer: ดูอย่างเดียว) | Access policy ใน Cloudflare |
| operator ของเว็บ | สั่งรัน Job ที่เปิด Remote run และยกเลิกงาน | `python orch.py web-user operator EMAIL` |
| Job ที่สั่งจากเว็บได้ | เฉพาะที่เปิด Remote run | GUI หรือ `orch.py change <job> --remote-run` บนเครื่องเท่านั้น |

ดูรายชื่อปัจจุบัน: `python orch.py web-user list` · ดูว่าใครสั่งอะไรจากเว็บ: `python orch.py web-user audit`
ถอด operator: `python orch.py web-user remove EMAIL` (มีผลกับ request ถัดไปทันที ไม่ต้องรีสตาร์ท)
ถ้าบัญชีของ operator อาจถูกยึด: ถอดสิทธิ์ใน Orch และเอาอีเมลออกจาก Access policy แล้วดู `web-user audit` ย้อนหลัง

## 6. Backup และ restore

- **อะไร:** `C:\Orch\orch.db` (Job, schedule, ประวัติ run, log, ผู้ใช้เว็บ และ audit) ไฟล์อื่นได้จาก zip ของ Orch
- **อย่างไร:** งาน Orch ที่รัน `tools\backup_db.py` ทุกคืน (สร้างเองครั้งเดียวตาม `docs/MANUAL.md` §10.6) เก็บสำเนาล่าสุด N ชุด
- **เก็บที่ไหน:** `<โฟลเดอร์ backup บนเครื่อง>` และสำเนานอกเครื่อง `<ที่เก็บนอกเครื่อง>` (MANUAL §10.6.4)
- **ก่อนอัปเดตเป็น Phase 2 (schema v3):** สั่ง backup ด้วยมือหนึ่งครั้งก่อนรัน `setup.bat` เพราะ migrate แล้วย้อน DB ไม่ได้นอกจาก restore
- **restore:** หยุด engine ทุกคิว (Disable + `stop-engine`) และ `Orch Web` → คัดลอกไฟล์ backup ทับ `C:\Orch\orch.db` และลบ `orch.db-wal`, `orch.db-shm`
  → `python orch.py init` → เปิด task กลับ → ตรวจด้วย `python orch.py query` และ `runs`
- **ผลการลอง restore:** ⏳ ยังไม่ได้ลอง (ต้องทำบนเครื่องจริงก่อน GATE B แล้วบันทึกวันที่และผลที่นี่)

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

## 8. Rollback

| ระดับ | ทำอย่างไร | ผลกระทบ |
|---|---|---|
| ปิดเว็บอย่างเดียว | หัวข้อ 4 "ปิดหน้าเว็บทันที" + ปิด Tunnel | ไม่มีผลกับ engine และงาน |
| กลับไปใช้โค้ด Phase 1 | แตก zip รุ่นก่อนแล้ว `setup.bat` ทับ (`Orch Web` ให้ลบเองด้วย `Unregister-ScheduledTask 'Orch Web'`) | `orch.py` รุ่นก่อนยังเปิด DB v3 ได้ คอลัมน์และตารางใหม่ถูกมองข้าม |
| กลับไปใช้ DB ก่อน migrate | restore จาก backup ที่ทำก่อนอัปเดต (หัวข้อ 6) | ประวัติ run หลังวันที่ backup หายไป |

## 9. การเปลี่ยนแปลง

- ทุกการเปลี่ยนแปลง (Job สำคัญ, สิทธิ์, ค่า Cloudflare, เวอร์ชันของ Orch) บันทึกใน `docs/changelog.md` ก่อนทำ
- การเปลี่ยนที่กระทบเครื่องจริง (อัปเดตเวอร์ชัน, เปลี่ยน Access policy, เพิ่ม operator) ต้องให้เจ้าของระบบอนุมัติก่อน
- อัปเดตเวอร์ชัน: backup → แตก zip ใหม่ → `setup.bat` (ใส่ `-Web` ถ้าใช้หน้าเว็บ) → ทำหัวข้อ 3
- ทบทวนทุกเดือน: อ่าน log ย้อนหลัง, ตรวจว่า backup ยังรันและ restore ได้, ตรวจรายชื่อ operator และ Access policy, บันทึกผลใน `docs/changelog.md`

## 10. ยังไม่ได้ตรวจ (ต้องทำก่อน GATE B)

- [ ] ลอง restore จาก backup จริงหนึ่งครั้ง (หัวข้อ 6)
- [ ] จำลองความล้มเหลวหนึ่งครั้งแล้วเห็นสัญญาณตามหัวข้อ 3 (เช่น kill `Orch Web` แล้วกลับมาเองภายใน 5 นาที และ `Invoke-WebRequest` ได้ 401 อีกครั้ง)
- [ ] กรอกชื่อเจ้าของ ผู้ติดต่อ และที่เก็บ backup ในหัวข้อ 1 และ 6
- [ ] ทำตาม MANUAL §9.3 กับบัญชี Cloudflare จริง (UAT)
