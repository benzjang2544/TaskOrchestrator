# Orch: ภาพรวมโปรเจกต์

ข้อมูล ณ 30 พฤศจิกายน 2026 · เครื่องทดสอบ TEST-PC · หน้าเว็บที่ตรงกับเอกสารนี้: https://claude.ai/artifact/Q7UidoeCPvN5cRXibD2LUH

**สรุป:** Phase 1 ใช้งานจริงแล้ว Phase 2 (สั่งงานผ่านเว็บจากมือถือ) เขียนเสร็จและผ่านการทดสอบบนเครื่องจริงแล้ว
งานเดียวที่ขวางอยู่คือ **รอฝ่าย IT ตั้งค่า Cloudflare** หลังจากนั้นจะทดสอบจากมือถือ ขออนุมัติ (GATE B) แล้วจึงรวมโค้ดเข้า `main`

| ตัวเลข | ค่า |
|---|---|
| test อัตโนมัติ | 241 ผ่าน (skip 1) บน `phase2-s1-wip`, 250 บน `phase2-web-sites` (+9 ของ F6) |
| ฟีเจอร์เว็บ | 6 / 6 เขียนเสร็จ (F1–F6) |
| รีวิวโค้ด | 2 รอบ ด้วย 4 model แก้ครบ |
| สิ่งที่ขวาง | 1: ค่า Cloudflare (hostname, team domain, AUD) จาก IT |

## เส้นทางของโปรเจกต์

| วันที่ | เหตุการณ์ |
|---|---|
| 5 ต.ค. 2026 | Phase 1 ขึ้นใช้งานจริงบน TEST-PC |
| 7 ต.ค. | ทบทวนความเสี่ยง แก้สิทธิ์เขียนโฟลเดอร์ติดตั้ง |
| 27 พ.ย. | เลือกทางที่ 1: เว็บ host บนเครื่องเอง + Cloudflare, อนุมัติ requirement, GATE A ของ 2A |
| 28 พ.ย. | เขียน F1–F5 เสร็จ, รีวิวรอบ 1, ออกแบบหน้าเว็บใหม่ |
| 29 พ.ย. | รีวิวรอบ 2 (schema v5), UAT ส่วน ก–ข ผ่าน, restore จริง, เปิด PR #1, ส่งคำขอ Cloudflare ให้ IT |
| **30 พ.ย. (ตอนนี้)** | F6 เมนูสลับเครื่องเสร็จบน `phase2-web-sites`, แก้ MANUAL 4.7 บน `main` · รอ IT |
| ถัดไป | UAT ผ่าน Cloudflare จากมือถือ → GATE B → merge PR #1 → PR ของ F6 |

## สถานะแต่ละส่วน

| ส่วน | สิ่งที่ทำได้ | โค้ด + test | เครื่องจริง | จากมือถือ | อยู่ที่ |
|---|---|---|---|---|---|
| Phase 1 core | คิว, schedule, retry, timeout, dependency, GUI, CLI | เสร็จ | ใช้งานจริง | - | `main` |
| F1 ดูสถานะ | งานที่รัน งานในคิว สถานะ engine และ log | เสร็จ | ผ่าน | รอ IT | PR #1 |
| F2 สั่งรัน | รัน Job ที่เปิด Remote run ไว้ ทันที | เสร็จ | ผ่าน | รอ IT | PR #1 |
| F3 ยกเลิก | ยกเลิกงานที่รันหรือรอคิว | เสร็จ | ผ่าน | รอ IT | PR #1 |
| F4 วิดีโอ | อัดหน้าจอทุกงานของคิว ui เก็บเฉพาะงานที่ล้มเหลว 7 วัน | เสร็จ | ผ่าน | รอ IT | PR #1 |
| F5 หน้าจอสด | ดูหน้าจอเครื่องขณะงานรัน ดูอย่างเดียว | เสร็จ | ผ่าน | รอ IT | PR #1 |
| F6 สลับเครื่อง | เมนูเลือกเครื่อง Orch ในบริษัทเดียวกัน ล็อกอินครั้งเดียว | เสร็จ | ยังไม่ลอง | รอ IT | `phase2-web-sites` |

ระหว่างรอ เครื่องทำงานเหมือน Phase 1 ทุกอย่าง และได้วิดีโอของงานที่ล้มเหลวเพิ่มมา หน้าเว็บยังไม่เปิดให้เข้าจากภายนอกจนกว่าจะผ่าน GATE B

### งานที่เหลือ ตามลำดับ

| # | งาน | ใคร | สถานะ |
|---|---|---|---|
| 1 | ตั้ง Cloudflare Tunnel + Access แล้วส่ง hostname, team domain, AUD กลับมา (`docs/it-request-cloudflare.md`) | IT | **รอ IT** |
| 2 | MANUAL §1.3 ส่วน ค: `setx /M`, operator, `setup.bat -Web` | ทีมพัฒนา | หลังข้อ 1 |
| 3 | UAT จากมือถือ: Google, Hotmail (One-time PIN), viewer ยิง request ตรง, สั่งรัน, ยกเลิก, วิดีโอ, หน้าจอสด, F6 | ทีม + ผู้ใช้ | หลังข้อ 2 |
| 4 | ทดสอบ RDP ถูกย่อหรือตัด และจอกว้างเลขคี่ | คนที่ RDP ได้ | ทำได้เลย |
| 5 | ใส่ชื่อเจ้าของระบบ ผู้ติดต่อสำรอง ที่เก็บ backup ใน runbook หัวข้อ 1 และ 6 | หัวหน้าทีม | รอข้อมูล |
| 6 | ลบ Job ทดสอบ `uat-*` | ทีมพัฒนา | หลังข้อ 3 |
| 7 | GATE B อนุมัติเปิดใช้ | เจ้าของระบบ | หลังข้อ 1–6 |
| 8 | merge PR #1 → `main`, tag, closeout แล้วเปิด PR ของ F6 | ทีมพัฒนา | หลังข้อ 7 |

### สิ่งที่ขอจากหัวหน้า

1. ช่วยตามคำขอ Cloudflare กับ IT ซึ่งเป็นงานเดียวที่ขวางการทดสอบจากมือถือ
2. ระบุเจ้าของระบบและผู้ติดต่อสำรองสำหรับ runbook
3. อนุมัติ GATE B เมื่อ UAT ผ่าน

### กติกาที่ใช้อยู่

- ห้าม merge PR #1 หรือ F6 เข้า `main` จนกว่า UAT ผ่าน Cloudflare และ GATE B ผ่าน เพราะ `main` คือสิ่งที่เครื่อง Phase 1 ใช้อยู่
- ปัญหาของ Phase 1 แก้ตรงบน `main` ได้ เช่น MANUAL 4.7 หา `UiRobot.exe` ก่อนสร้าง Job UiPath (30 พ.ย.)

## สถาปัตยกรรม

ทุกอย่างอยู่บนเครื่องเดียว ไม่มี server กลาง ไม่มี port ขาเข้า ทุกโปรแกรมของ Orch อ่านเขียน `orch.db` (SQLite) บนดิสก์ของเครื่อง

```mermaid
flowchart LR
  phone["มือถือ / เบราว์เซอร์<br/>operator / viewer"] --> cf["Cloudflare Access (ล็อกอิน, ออก JWT)<br/>+ Tunnel (cloudflared ต่อขาออก)"]
  cf --> web
  subgraph machine["เครื่อง Orch (Windows) · Task Scheduler เปิดตอนบูต/ล็อกอิน และเปิดซ้ำทุก 5 นาที"]
    subgraph s0["Session 0 (SYSTEM)"]
      web["Orch Web (orch_web.py)<br/>ตรวจ JWT, แปลง role"]
      e1["Engine คิว default<br/>command, PowerShell, Python, SQL, HTTP"]
    end
    subgraph s1["Session ผู้ใช้ robot (ล็อกอิน)"]
      e2["Engine คิว ui<br/>งาน UiPath"]
      sh["Screen helper (orch.py screen)<br/>คุม ffmpeg"]
    end
    gui["GUI / CLI<br/>สร้างและแก้ Job"]
    db[("orch.db<br/>SQLite WAL, local disk")]
    files["videos/ และ screen/ ข้าง DB"]
  end
  web <--> db
  e1 <--> db
  e2 <--> db
  sh <--> db
  gui <--> db
  sh --> files
  web --> files
```

- ทุกงานรันเป็น child process แยก Job Object คุมทั้งต้นไม้ของ process
- เว็บ GUI CLI และ helper ไม่สั่ง engine ตรงๆ แต่เขียนลง DB แล้ว engine มาหยิบเอง (รวมถึง `stop-engine`)
- กฎธุรกิจอยู่ใน `orch.py` ส่วน `orch_web.py` และ `orch_gui.py` ทำแค่หน้าจอและการตรวจสิทธิ์

## เขียนด้วยภาษาอะไร และเชื่อมกับส่วนอื่นอย่างไร

แกนหลักเป็น Python ล้วน (3.10 ขึ้นไป ใช้แค่ไลบรารีที่ติดมากับ Python) ภาษาอื่นใช้เฉพาะจุดที่ Windows หรือเบราว์เซอร์บังคับ

### ส่วนประกอบและภาษา

| ส่วน | ภาษา / เครื่องมือ | ไฟล์ | หน้าที่ |
|---|---|---|---|
| Core + Engine + CLI | Python (stdlib) | `orch.py` | กฎทั้งหมด: Job, คิว, schedule, รันงาน, retry, สิทธิ์เว็บ, screen helper, คำสั่ง CLI |
| ฐานข้อมูล | SQLite + SQL (โมดูล `sqlite3`) | `orch.db` | เก็บทุกอย่าง schema v5 อัปเกรดเองตอนเปิด |
| GUI | Python + tkinter | `orch_gui.py` | หน้าจอบนเครื่อง สร้าง แก้ ดู Job และ run |
| Web server | Python `http.server` | `orch_web.py` | API แบบ JSON, ตรวจ JWT (RSA เขียนเอง), ส่งวิดีโอและภาพสด |
| หน้าเว็บ | HTML + CSS + JavaScript ล้วน (ไม่มี framework) | ฝังใน `orch_web.py` | หน้าภาพรวม / งาน / สั่งรัน ไม่โหลดอะไรจาก CDN |
| ติดตั้ง / ถอน | PowerShell 5.1 + Batch | `setup.ps1`, `uninstall.ps1`, `*.bat` | copy ไฟล์ ตั้งสิทธิ์โฟลเดอร์ แล้วเรียกคำสั่งของ `orch.py` เท่านั้น |
| Backup | Python | `tools/backup_db.py` | สำรอง DB ขณะใช้งานด้วย SQLite backup API รันเป็น Job ทุกคืน |
| Test | Python `unittest` | `tests/` | 241 test รวม stress test ที่รันหลาย process พร้อมกัน |

### เชื่อมกับระบบอื่นอย่างไร

| เชื่อมกับ | ผ่านทาง | รายละเอียด |
|---|---|---|
| Windows Task Scheduler | PowerShell `Register-ScheduledTask` | `install-startup` สร้างสคริปต์ให้ task เปิด `pythonw.exe orch.py engine` ตอนบูตหรือล็อกอิน และเปิดซ้ำทุก 5 นาที |
| โปรแกรม / สคริปต์ของงาน | child process (`subprocess`) | command ผ่าน shell, PowerShell `-File` หรือ `-Command`, Python ด้วย interpreter ตัวเดียวกับ Orch, อ่าน stdout เก็บเป็น log |
| UiPath | Job แบบ command | เรียก `UiRobot.exe execute --process-name ...` ซึ่งรอจน robot ทำเสร็จ exit code บอกผล (MANUAL §4.7) |
| SQL Server / ฐานข้อมูลอื่น | ODBC ด้วย `pyodbc` (ลงเพิ่มเฉพาะถ้าใช้) | รันใน process แยก `orch.py _exec sql` ค่าตั้งส่งทาง env `ORCH_PARAMS` ไม่ใส่ใน command line |
| API ภายนอก | HTTP/HTTPS ด้วย `urllib` | Job แบบ http กำหนด method, header, body และ status ที่คาดหวัง (เช่น 2xx) ได้ |
| Windows API | `ctypes` เรียก kernel32 | Job Object เก็บทุก process ของงานไว้ฆ่าพร้อมกัน, เช็กว่า helper อยู่ใน session ที่มีหน้าจอ |
| ffmpeg | child process ใน Job Object (ตายตาม helper) | จับจอด้วย gdigrab เป็น MP4 (H.264) และ JPEG ภาพสด สั่งหยุดด้วยการส่ง `q` ทาง stdin |
| Cloudflare | `cloudflared` (Tunnel) + HTTPS | Tunnel ส่งต่อเข้า `http://127.0.0.1:8765` · เว็บดึง public key จาก `https://<team>/cdn-cgi/access/certs` มาตรวจ JWT · Orch ไม่ติดตั้ง cloudflared ให้ |
| เบราว์เซอร์ / มือถือ | HTTP JSON API | `/api/state`, `/api/runs/<id>/logs`, POST `/api/jobs/<name>/run` และ `/api/runs/<id>/cancel`, วิดีโอแบบ Range, ภาพสด `/api/screen/<queue>` |
| สคริปต์ PowerShell ของทีม | CLI `orch.py` + `--json` | คำสั่งคล้าย `schtasks` ผลแบบ JSON ให้สคริปต์อ่านต่อได้ exit code 2 = ผิดพลาด, 3 = engine ของคิวนี้ทำงานอยู่แล้ว |

ค่าตั้งส่งผ่าน environment variable: `ORCH_DB` (ที่อยู่ DB), `ORCH_WEB_TEAM` และ `ORCH_WEB_AUD` (Cloudflare Access), `ORCH_FFMPEG`, `ORCH_WEB_SITES` (F6), `ORCH_VIDEO_DAYS`, `ORCH_AUDIT_DAYS`

## Flow การทำงาน

### งานหนึ่งรอบ ตั้งแต่ถึงเวลาจนจบ

1. **ถึงเวลา:** Scheduler thread เช็ก cron / every / startup ทุก 1 วินาที หรือมีคนกดรันจาก GUI, CLI, เว็บ
2. **เข้าคิว:** `_enqueue` สร้าง run สถานะ Pending ตัดตัวซ้ำ (dedup) ยกเว้นสั่งมือ สั่งจากเว็บ หรือ retry
3. **หยิบงาน:** `claim_next` เลือก priority สูงสุด แล้วเวลาที่ตั้ง แล้ว id ทีละงานต่อคิว
4. **รัน:** เปิด child process, เก็บ output ลง `run_log`, ฆ่าทั้งต้นไม้ถ้าเกิน timeout หรือถูกยกเลิก
5. **สรุปผล:** Succeeded / Failed → retry / Dead / Cancelled
6. **งานต่อเนื่อง:** Job ที่ตั้ง `after_job` ไว้ถูกสั่งต่อเมื่องานก่อนหน้าจบเป็น Succeeded หรือ Dead ตรงกับเงื่อนไข `after_on` ที่ตั้งไว้
7. **วิดีโอ (คิว ui):** helper อัดตลอดที่ Running ถ้าจบแบบ Failed/Dead เก็บ `run-<id>-<n>.mp4` ถ้าไม่ใช่ ลบทิ้ง

### สั่งรันจากมือถือ

1. **เปิดเว็บ:** Cloudflare Access ให้ล็อกอิน แล้วแนบ JWT ไปกับทุก request
2. **ตรวจตัวตน:** Orch Web ตรวจลายเซ็น RS256, `aud`, `iss`, `exp` เอง ไม่เชื่อ header อีเมลเฉยๆ
3. **ตรวจสิทธิ์:** อีเมลต้องเป็น operator, Job ต้องเปิด Remote run และ enabled, POST ต้องมี `X-Orch-Request: 1` และ Origin ที่ตรงกัน (กัน CSRF)
4. **บันทึก:** `web_enqueue` สร้าง run (trigger = web) และแถว audit ใน transaction เดียว
5. **engine หยิบไปรัน:** เหมือนข้อ 3–7 ด้านบน
6. **ดูผล:** หน้าเว็บดึงสถานะทุก 3 วินาทีขณะเปิดแท็บ ดู log, หน้าจอสด (ภาพทุก 2 วินาที) และวิดีโอได้

ปิดหน้าดูภาพสดแล้ว เครื่องหยุดจับภาพภายใน 30 วินาที ถ้าเว็บล่ม engine ยังรันงานต่อตามปกติ

## ทำไมออกแบบแบบนี้

หลักที่ใช้ตลอด: เบา ติดตั้งเองได้ เครื่องหนึ่งพังไม่ลากที่อื่น และถ้าส่วนเสริมพัง งานหลักต้องยังรันได้

| การตัดสินใจ | ข้อดี | ข้อเสีย |
|---|---|---|
| **Python stdlib เท่านั้น ไฟล์หลักไฟล์เดียว** | ไม่มี dependency ให้ตามแก้ช่องโหว่, copy ไปเครื่องใหม่แล้วใช้ได้เลย | เขียนเองหลายอย่าง (cron parser, ตรวจ JWT RSA), `orch.py` ยาวเกือบ 3,000 บรรทัด |
| **SQLite (WAL) ไฟล์เดียวบน local disk** เป็นช่องทางคุยกันของทุกส่วน | ไม่ต้องลง database server, backup = copy ไฟล์ และ restore ได้ใน 15 วินาที, เว็บ GUI helper ตายได้โดยไม่กระทบ engine | ใช้บน network share ไม่ได้ (DB เสีย), ต้องคุมการเขียนพร้อมกันด้วย transaction ทุกจุด |
| **หนึ่ง engine ต่อหนึ่งคิว รันทีละงาน** เพราะงาน RPA แย่งหน้าจอกัน | ลำดับคาดเดาได้ (priority → เวลา → id), คิว UI กับงานเบื้องหลังทำงานคู่กันได้ | งานยาวหนึ่งงานทำให้คิวนั้นรอทั้งหมด, ขยายเป็นหลายเครื่องต่อคิวไม่ได้ (non-goal) |
| **ทุกงานเป็น child process** | งานพังหรือค้าง engine ไม่พังตาม, ฆ่าได้ทั้งต้นไม้ด้วย `taskkill` + Job Object | ยกเลิกงาน UiPath ไม่หยุด robot ที่ service ของ UiPath เปิดเอง |
| **Task Scheduler เปิด engine แทน Windows Service** (บูต/ล็อกอิน + เปิดซ้ำทุก 5 นาที) | ไม่ต้องเขียนและดูแล service, คิว ui รันใน session ที่มีหน้าจอได้ | ต้องใช้ PowerShell `Register-ScheduledTask` (schtasks ฆ่า engine ที่ 72 ชม.), engine ตายแล้วหยุดได้นานสุดราว 5 นาที |
| **เว็บ host บนเครื่องเอง + Cloudflare Tunnel/Access** | ไม่มีค่าใช้จ่าย (Zero Trust ฟรีไม่เกิน 50 คน), ไม่เปิด port ขาเข้า, ไม่มีเว็บกลางให้โดนเจาะแล้วกระทบทุกเจ้า | แต่ละองค์กรต้องตั้ง Cloudflare เอง ถ้าตั้งผิดเสี่ยงเปิดโล่ง (เว็บจึงปฏิเสธทุก request ที่ไม่มี JWT), ตอนนี้รอ IT |
| **เว็บสั่งได้แค่ run/cancel ของ Job ที่เปิด Remote run** | บัญชีเว็บรั่ว คนร้ายสั่งได้แค่งานที่มีอยู่, ทุกคำสั่งบันทึกอีเมลและเวลา เก็บ 1 ปี | แก้ Job จากนอกเครื่องไม่ได้ ต้อง RDP |
| **Screen helper แยกจาก engine** | ไม่ต้องแก้ engine ถ้า ffmpeg มีปัญหา คิวยังรันปกติ, ffmpeg ตายตาม helper เสมอ | วิดีโอเริ่มช้ากว่างานได้ราว 1 วินาที, ต้องลง ffmpeg เอง (GPL จึงไม่แจกพร้อม Orch) |
| **F6 เมนูสลับเครื่อง** | งานน้อย ความปลอดภัยเท่าเดิม, เครื่องหนึ่งดับเครื่องอื่นใช้ได้, ล็อกอินครั้งเดียวด้วย Access app เดียว | ไม่มีหน้าสรุปรวมทุกเครื่อง, URL เปลี่ยนตามเครื่อง |

## ทางเลือกที่ไม่เลือก

| ทางเลือก | ได้อะไร | ทำไมไม่เลือก |
|---|---|---|
| SaaS กลางบน Cloudflare Workers + agent | จัดการทุกเครื่องจากที่เดียว | งานใหญ่มาก ต้องเพิ่ม JS/TS มีค่าใช้จ่าย ถ้าเว็บกลางโดนเจาะ คนร้ายสั่งงานบนเครื่องลูกค้าได้ทุกเจ้า บวกภาระ PDPA |
| เชื่อ header อีเมลที่ Cloudflare ส่งมา | ไม่ต้องตรวจ RSA เอง | process ใดบนเครื่องหรือ Tunnel ที่ตั้งผิดจะปลอมเป็น operator ได้ |
| Flask / FastAPI แทน `http.server` | เขียนเว็บง่ายกว่า | ผิดกฎ stdlib only และเพิ่ม dependency |
| Windows Service ของ Orch เอง | ดูสถานะใน services.msc | ต้องเขียน service wrapper และ service รันใน session 0 ที่ไม่มีหน้าจอ งาน UiPath ใช้ไม่ได้ |
| `schtasks.exe` | สั้นกว่า | ExecutionTimeLimit 72 ชม. เป็นค่าเริ่มต้น ทำให้ engine ถูกฆ่าทุก 3 วัน |
| ให้ engine คิว ui อัดวิดีโอเอง | วิดีโอตรงกับงานทุกวินาที | ต้องแก้ engine และ bug ใน ffmpeg อาจทำให้คิวรันทีละงานไม่ได้ |
| จับภาพด้วย Python ล้วน (PNG) | ไม่ต้องมี ffmpeg สำหรับภาพสด | PNG เต็มจอ 1–3 MB ต่อภาพ หนักเกินสำหรับมือถือ และวิดีโอก็ยังต้องใช้ ffmpeg |
| F6 แบบ URL เดียวแยก path | URL ไม่เปลี่ยน | ต้องเปิดเว็บให้ LAN เข้า และเครื่องที่ถือ Tunnel ดับแล้วเข้าไม่ได้ทั้งหมด |
| F6 แบบเว็บกลาง (Hub) | มีหน้าสรุปรวมทุกเครื่อง | งาน 1–2 สัปดาห์ และเป็นจุดกลางให้โดนเจาะ เก็บไว้พิจารณาถ้าเมนูสลับเครื่องไม่พอ |
| หลายเครื่องใช้ `orch.db` เดียวผ่าน network share | ข้อมูลรวมที่เดียว | SQLite WAL บน network share ทำให้ DB เสีย ขัด SPEC §2 |

## ความเสี่ยงและข้อจำกัดที่รู้แล้ว

| เรื่อง | รายละเอียด | การรับมือ | สถานะ |
|---|---|---|---|
| คนสร้าง Job ได้ = คุมเครื่องได้ | engine บูตรันงานในนาม SYSTEM | สิทธิ์เขียนโฟลเดอร์เฉพาะ SYSTEM, Administrators, คนรัน setup และ `-AllowUser`, เว็บสร้าง Job ไม่ได้ | จัดการแล้ว |
| รหัสผ่านใน params อ่านได้ | Users บนเครื่องอ่าน `orch.db` ได้ (ยอมรับแล้ว 29 พ.ย.) | ห้ามเก็บรหัสผ่านใน params, ใช้ Windows auth, ตรวจรายชื่อคนล็อกอินทุกเดือน | ยอมรับ |
| ตั้ง Access ผิดแล้วเว็บเปิดโล่ง | ไม่มี JWT ที่ตรวจผ่าน = 401 ทุก request | ไม่ตั้งค่าแล้วเว็บไม่ยอมเริ่ม (exit 2), `--no-auth` ดูได้อย่างเดียว, คู่มือมีขั้นทดสอบ | จัดการแล้ว |
| คิว ui ต้องล็อกอินค้าง | UiPath รันได้เฉพาะตอนผู้ใช้ล็อกอินและจอไม่ล็อก | ใช้บัญชี robot สิทธิ์ต่ำ ไม่ใช้บัญชี admin | ดำเนินการ |
| Security software sandbox Python | Comodo บนเครื่อง dev ทำให้เห็น DB ไม่ตรงกันและ socket ใช้ไม่ได้ | เงื่อนไขติดตั้ง: ต้องตั้ง exclusion ให้ Orch | มีในคู่มือ |
| ข้อมูลใน log และวิดีโอ | อาจมีข้อมูลลูกค้า | ไม่ออกจากเครื่อง, viewer ไม่เห็น output, วิดีโอดูได้เฉพาะ operator ลบใน 7 วัน | จัดการแล้ว |
| ยกเลิกงาน UiPath ไม่หยุด robot | executor ถูกเปิดโดย service ของ UiPath | บันทึกใน MANUAL §4.7 | ข้อจำกัด |

## หลักฐานการทดสอบ

**ผ่านแล้ว**
- test อัตโนมัติ 241 ผ่าน (skip 1) และ stress test (`ORCH_STRESS=1`: 3 engine + GUI poller + CLI + เว็บ + คิว ui กับ helper) ผ่าน แต่ละคิวยังรันทีละงาน
- Phase 1 บน TEST-PC: run #1–#41 ครอบ priority, FIFO, schedule ซ้อน, dedup, Run now และ UiPath สำเร็จ / ล้มเหลว (ข้อความไทยครบ) / ยกเลิก
- อัปเดตจาก Phase 1 (schema 2 → 5): ข้อมูลครบ งาน UiPath เดิมทำงาน วิดีโอของงาน Dead เปิดดูได้
- ฆ่าตัวอัดหน้าจอกลางทาง: ไฟล์ยังเล่นได้ กลับมาเองภายใน 140 วินาที · ไม่มี ffmpeg: งานยังรันปกติ
- restore จริงจาก backup: ข้อมูลครบ งานหยุดราว 15 วินาที
- หน้าเว็บกับข้อมูลจริงด้วย Access จำลอง: viewer ถูกปฏิเสธ operator ทำได้ครบ ไม่ล็อกอินหรือ token ปลอมได้ 401

**ยังไม่ได้ทดสอบ**
- ทุกอย่างผ่าน Cloudflare จริงจากมือถือและเน็ตมือถือ (รอ IT)
- F6 กับ hostname จริงหลายเครื่อง
- Orch Web ตายแล้วกลับมาเองภายใน 5 นาทีและตอบ 401
- RDP ถูกย่อหรือตัด และจอกว้างเป็นเลขคี่
- setup บนเครื่องที่ไม่มี Python และภาษาไทยใน GUI (ค้างจาก Phase 1 ไม่ขวาง Phase 2)

## เอกสารละเอียด

`SPEC.md` · `docs/plan.md` · `docs/req.md` · `docs/design.md` · `docs/TECHNICAL.md` · `docs/MANUAL.md` · `docs/runbook.md` · `docs/security-check.md` · `docs/changelog.md` · `docs/it-request-cloudflare.md`

## บันทึกการอัปเดต

| วันที่ | เปลี่ยนอะไร |
|---|---|
| 2026-11-30 | เพิ่มหัวข้อภาษาที่ใช้เขียนแต่ละส่วน และการเชื่อมต่อกับระบบอื่น (ตรวจกับโค้ดแล้ว) |
| 2026-11-30 | สร้างเอกสารนี้ รวมข้อมูลจาก 4 หน้าเก่าของ Orch และตรวจกับโค้ดบน `phase2-s1-wip` / `phase2-web-sites` |
