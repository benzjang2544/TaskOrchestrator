# Phase 2 Design: สั่งงาน Orch ผ่าน Web

Level: R · อ้างอิง `docs/req.md` (อนุมัติ 2026-11-27) · สถานะ: **2A: GATE A ผ่าน 2026-11-27** · **2B: GATE A ผ่าน 2026-11-28** (หัวข้อ 9, โค้ดเริ่มหลัง test ของ 2A ผ่าน) · S1 เขียนแล้ว (2026-11-27) · S2–S5 เขียนแล้ว (2026-11-28) · S1–S5 test ทั้งชุดผ่าน (176 test, skip 1 = stress) และ `ORCH_STRESS=1` ผ่าน 3 รอบติด บนเครื่องที่ไม่มี Comodo 2026-11-28 (commit `ad65b2d`) · B1–B5 เขียนแล้ว (2026-11-28) · หลังแก้ผลรีวิวและออกแบบหน้าเว็บใหม่ test ทั้งชุดผ่าน · แก้ผลรีวิวรอบสอง (schema v5) 2026-11-29 test ทั้งชุดผ่าน (241 test, skip 1) และ `ORCH_STRESS=1` ผ่าน · รอ UAT + GATE B

หัวข้อ 1–8, 10–11 เป็น design ของ 2A (F1–F3) ส่วนหัวข้อ 9 เป็น design ของ 2B (F4–F5) ซึ่ง GATE A ผ่านเมื่อ 2026-11-28
2B ใช้ helper แยกจาก engine จึงไม่ต้องแก้ engine

## 1. ผลสำรวจโค้ดที่มีอยู่

| ที่ | สิ่งที่พบ | ผลต่อ design |
|---|---|---|
| `orch.py` `SCHEMA_VERSION = 2`, `init_db` | migrate แบบ `ALTER TABLE` ในที่เดิม (v1→v2) | v3 ใช้วิธีเดียวกัน |
| `connect()` | migrate เมื่อ `user_version < SCHEMA_VERSION` เท่านั้น | `orch.py` รุ่นเก่ายังเปิด DB v3 ได้ (คอลัมน์ใหม่มีค่า default) จึง rollback ได้ |
| `enqueue`, `cancel_run`, `list_runs`, `get_logs`, `engine_states` | ครบสำหรับ F1–F3 | เว็บเรียกใช้ตรง เพิ่มแค่ตัวห่อที่ตรวจสิทธิ์และบันทึก audit |
| `DEDUP_BYPASS_TRIGGERS = ("manual", "retry")` และบรรทัด `run_job` ที่ข้าม Job ที่ปิดอยู่ เว้นแต่ trigger = manual | trigger ใหม่ `web` ต้องตัดสินว่าข้าม dedup หรือไม่ | `web` ข้าม dedup เหมือน manual แต่สั่ง Job ที่ปิดอยู่ไม่ได้ (ปฏิเสธตั้งแต่ตอนสั่ง) |
| `orch_gui.py` | แยกไฟล์ และเรียกแค่ฟังก์ชันใน `orch.py` | เว็บใช้แบบเดียวกัน: `orch_web.py` |
| `build_startup_script` / `setup.ps1` | setup เรียกได้แค่ verb ของ `orch.py` | เพิ่ม `install-startup --web` แทนการเขียน logic ใน setup |
| `tests/test_12_stress.py` | ทดสอบการแย่ง SQLite (3 engine + poller + CLI) | เพิ่มเว็บเป็น poller อีกตัว |
| pstack | ไม่ได้ติดตั้งในเครื่องนี้ | ออกแบบและตรวจเองโดยไม่ใช้ `architect`/`arena` แต่ยังต้องมีหลักฐานครบเหมือนเดิม |

## 2. Data shape (schema v3)

```sql
ALTER TABLE job_def ADD COLUMN remote_run INTEGER NOT NULL DEFAULT 0;  -- 1 = สั่งรันจากเว็บได้

CREATE TABLE IF NOT EXISTS web_user (
    email TEXT PRIMARY KEY COLLATE NOCASE,
    role  TEXT NOT NULL CHECK (role IN ('operator','viewer'))
);

CREATE TABLE IF NOT EXISTS web_audit (
    id     INTEGER PRIMARY KEY,
    ts     TEXT NOT NULL,
    email  TEXT NOT NULL,
    action TEXT NOT NULL,      -- run | cancel | denied
    target TEXT NOT NULL,      -- ชื่อ job หรือ run id
    result TEXT NOT NULL       -- run id ที่สร้าง / สถานะ / เหตุผลที่ปฏิเสธ
);
```

- อีเมลที่ผ่าน Access แต่ไม่มีในตาราง `web_user` เป็น **viewer**
- `web_audit` เป็นหลักฐานว่าใครสั่งอะไร จึงไม่ลบตามอายุของ run (30 วัน) แต่เก็บ `ORCH_AUDIT_DAYS` วัน (ค่าเริ่มต้น 365) ตามที่เจ้าของระบบตัดสินใจ 2026-11-28 เว็บลบแถวที่เก่ากว่านั้นทุกชั่วโมง และ `orch.py prune` ลบด้วย
- run ที่สั่งจากเว็บเก็บ `trigger='web'` จึงเห็นในรายการ run ว่ามาจากเว็บ

## 3. โครงสร้างไฟล์และส่วนประกอบ

```
orch.py      + schema v3, remote_run ใน create/update/CLI/query
             + web_enqueue(con, name, email), web_cancel(con, run_id, email)   # ตรวจกฎ + audit ใน tx เดียว
             + set_web_user / delete_web_user / list_web_users + verb `web-user`
             + verb `web` (import orch_web แบบ lazy) และ `install-startup --web`
orch_web.py  http.server (ThreadingHTTPServer) + หน้าเว็บ HTML/JS ในไฟล์ + ตรวจ JWT ของ Access
orch_gui.py  + checkbox "Remote run" ในหน้าแก้ Job
```

กฎที่เป็น business logic (Job ต้องเปิด `remote_run` และ enabled, บันทึก audit) อยู่ใน `orch.py`
ส่วน `orch_web.py` ทำแค่ HTTP, ตรวจตัวตน และแปลง role เป็นสิทธิ์ เหมือนที่ GUI ทำ

## 4. HTTP API

| Method + path | สิทธิ์ | เรียก |
|---|---|---|
| `GET /` | viewer | หน้าเว็บ (HTML/CSS/JS ในไฟล์เดียว ไม่โหลดอะไรจาก CDN) |
| `GET /api/state` | viewer | `engine_states`, run ที่ Running/Pending, run ล่าสุด 50 รายการ, Job ที่เปิด `remote_run`, อีเมลกับ role ของคนดู, เวลาเครื่อง |
| `GET /api/runs/<id>/logs?after=<log_id>` | viewer | `get_logs` (สูงสุด 500 บรรทัดต่อครั้ง) |
| `POST /api/jobs/<name>/run` | operator | `web_enqueue` |
| `POST /api/runs/<id>/cancel` | operator | `web_cancel` |

- หน้าเว็บดึง `/api/state` ทุก 3 วินาทีเฉพาะตอนที่เปิดแท็บอยู่ (หยุดเมื่อแท็บถูกซ่อน)
- ปุ่มสั่งรันของคิวที่ engine ไม่ทำงาน แสดงคำเตือนว่า "งานจะค้าง Pending จนกว่า engine ของคิวนี้จะทำงาน" (F2)
- เวลาทุกจุดมีป้าย "เวลาเครื่อง" (Orch เก็บเวลาแบบไม่มี timezone)
- ข้อผิดพลาดตอบเป็น JSON `{"error": "..."}` ด้วย 400 (OrchError) / 401 (ไม่มีหรือ JWT ไม่ผ่าน) / 403 (สิทธิ์ไม่พอ) / 404
- `web_cancel` ยกเลิกได้ทุก run ไม่ต้องดู `remote_run` เพราะการยกเลิกเป็นการหยุด ไม่ได้สั่งรันอะไรใหม่ (TECHNICAL §19 ยังใช้กับ UiPath)

## 5. การยืนยันตัวตน

### 5.1 โหมด

| โหมด | เปิดอย่างไร | ผล |
|---|---|---|
| `access` (ค่าปกติ) | ตั้ง `ORCH_WEB_TEAM` (เช่น `myteam.cloudflareaccess.com`) และ `ORCH_WEB_AUD` (AUD tag ของ Access application) | ทุก request ต้องมี JWT ที่ตรวจผ่าน ถ้าไม่ผ่านตอบ 401 |
| `local` | `orch.py web --no-auth` | **ดูได้อย่างเดียว** ทุก POST ตอบ 403 ใช้ทดสอบบนเครื่องหรือใช้ใน LAN |

ถ้าไม่ได้ตั้งค่า access และไม่ได้ใส่ `--no-auth` เว็บจะไม่ยอมเริ่มทำงาน (exit 2 พร้อมข้อความบอกวิธีตั้ง)
ทำแบบนี้เพราะถ้าลืมตั้งค่าแล้วต่อ Tunnel ไว้ คนทั้งโลกจะสั่งงานได้ ส่วนโหมด `local` แม้ต่อ Tunnel โดยไม่ตั้งใจก็สั่งงานไม่ได้

### 5.2 การตรวจ JWT (stdlib เท่านั้น)

1. อ่าน token จาก header `Cf-Access-Jwt-Assertion` (ถ้าไม่มี ใช้ cookie `CF_Authorization`)
2. แยก header.payload.signature (base64url) และรับเฉพาะ `alg = RS256`
3. หา key ตาม `kid` จาก `https://<team>/cdn-cgi/access/certs` (เก็บใน memory 1 ชั่วโมง และดึงใหม่ทันทีเมื่อเจอ `kid` ที่ไม่รู้จัก แต่ไม่ถี่กว่าครั้งละ 60 วินาที)
4. ตรวจลายเซ็น RSA PKCS#1 v1.5 + SHA-256 ด้วย `pow(sig, e, n)` แล้วเทียบ DigestInfo ทั้งก้อน (เทียบด้วย `hmac.compare_digest`)
5. ตรวจ `aud` มี `ORCH_WEB_AUD`, `iss` = `https://<team>`, `exp`/`nbf` (เผื่อเวลาคลาดได้ 60 วินาที) และต้องมี `email`
6. ไม่เชื่อ header `Cf-Access-Authenticated-User-Email` เลย

### 5.3 กันการปลอมคำสั่งข้ามเว็บ (CSRF)

POST ต้องมี header `X-Orch-Request: 1` (หน้าเว็บของเราส่งเสมอ แต่ฟอร์มจากเว็บอื่นส่ง header นี้ไม่ได้)
และถ้ามี `Origin` ต้องตรงกับ `Host` ไม่ตั้ง CORS header ใดๆ

## 6. การรันและการติดตั้ง

- `orch.py web [--port 8765] [--bind 127.0.0.1] [--no-auth]` ค่าเริ่มต้น bind `127.0.0.1` ถ้าจะ bind ที่อื่นต้องใส่เอง และจะมีคำเตือนพิมพ์ออกมา
- request แต่ละตัวใช้ connection ของ thread ตัวเอง (`connect()` ต่อ thread) และทุกการเขียนอยู่ใน `tx()`
- log ไปที่ `logs/web.log` ข้าง DB บันทึก method, path, status, อีเมล **ไม่บันทึก JWT หรือ cookie**
- `orch.py install-startup --web [--port N]` สร้าง task `Orch Web` (SYSTEM, ตอนบูต + relaunch ทุก 5 นาที เหมือน engine)
- `setup.ps1` เพิ่มตัวเลือก `-Web` ที่เรียก verb นี้เท่านั้น
- ค่า `ORCH_WEB_TEAM` / `ORCH_WEB_AUD` ตั้งด้วย `setx /M` (ไม่ใช่ความลับ แต่ไม่ใส่ไว้ใน repo)
- Orch **ไม่ติดตั้งและไม่ตั้งค่า `cloudflared` ให้** `docs/MANUAL.md` จะมีขั้นตอนทีละขั้น:
  สร้าง Tunnel → `cloudflared service install <token>` → public hostname → `http://127.0.0.1:8765` →
  สร้าง Access application + policy + IdP (Google, Entra ID, OTP) → copy AUD/team ไป `setx /M` → ทดสอบด้วยเบราว์เซอร์ที่ยังไม่ล็อกอิน

## 7. ทางเลือกที่ไม่เลือก

| ทางเลือก | เหตุที่ไม่เลือก |
|---|---|
| เชื่อ header `Cf-Access-Authenticated-User-Email` ที่ Access ส่งมา (ง่ายกว่ามาก ไม่ต้องตรวจ RSA) | process ใดก็ได้บนเครื่องที่ต่อ `127.0.0.1:8765` ได้ หรือ Tunnel ที่ตั้งผิดโดยไม่มี Access จะปลอมเป็น operator ได้ทันที |
| เก็บรายชื่อ operator ใน environment variable | ต้อง restart เว็บทุกครั้งที่แก้ และ GUI/CLI จัดการไม่ได้ |
| ใส่โค้ดเว็บไว้ใน `orch.py` | `orch.py` ยาวอยู่แล้ว 2,000 บรรทัด และ GUI ก็แยกไฟล์เป็นตัวอย่างไว้แล้ว |
| ให้ `cancel` ต้องเปิด `remote_run` ด้วย | ทำให้หยุดงานที่ผิดปกติจากนอกเครื่องไม่ได้ ซึ่งเป็นเหตุผลหลักของการมีเว็บ |

## 8. ความปลอดภัย (ตาม checklist ใน benz-mode)

- ไม่มีความลับใน repo: Orch ไม่ถือ token ใดเลย (token ของ Tunnel อยู่ใน service ของ `cloudflared`) ส่วน AUD และ team ไม่ใช่ความลับ
- ตรวจสิทธิ์ที่ server ทุก endpoint ไม่ใช่แค่ซ่อนปุ่ม (test ยิง POST ตรงด้วย JWT ของ viewer)
- ตรวจ input ที่ขอบ: `<id>` ต้องเป็นตัวเลข, `<name>` ต้องมีอยู่จริง, `after` ต้องเป็นตัวเลข, body ไม่เกิน 4 KB, path อื่นตอบ 404
- ข้อมูลส่วนบุคคล: เก็บแค่อีเมลใน `web_user` / `web_audit` และ log ของ run ไม่ออกจากเครื่องนอกจากตอนแสดงผล
- หน้าเว็บใส่ `Content-Security-Policy: default-src 'self'`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`
  และแสดงข้อความ log ด้วย `textContent` (ไม่ใช้ `innerHTML`) กัน log ที่มี HTML มาฝังสคริปต์
- Dependencies: ไม่มี (stdlib)
- Backup: ใช้ `tools/backup_db.py` เดิม ต้อง backup ก่อน migrate เป็น v3 และทดลอง restore 1 ครั้ง

## 9. 2B (F4–F5) Design

สถานะ: **GATE A ผ่าน 2026-11-28** · ผู้ใช้เลือก **helper แยก** (2026-11-28) · เริ่มเขียนโค้ดได้
หลัง test ของ 2A ผ่านบนเครื่องที่ไม่มี Comodo เพราะ 2B ต่อยอดจากเว็บของ 2A
· test ของ 2A ผ่าน 2026-11-28 · **B1 เขียนแล้ว 2026-11-28** test ผ่านบนเครื่องที่ไม่มี Comodo (185 test, skip 1)
· **B2 เขียนแล้ว 2026-11-28** test ทั้งชุดผ่าน (196 test, skip 1) ด้วย ffmpeg ปลอม ยังไม่ได้ลองกับ ffmpeg จริง (ทำใน B5)
· **B3 เขียนแล้ว 2026-11-28** test ทั้งชุดผ่าน (204 test, skip 1) และ `ORCH_STRESS=1` ผ่าน ด้วย ffmpeg ปลอม ยังไม่ได้ลองกับ ffmpeg จริง (ทำใน B5)
· **B4 แบ่งเป็น 2 ส่วน:** B4a (endpoint ในเว็บ + UI) เขียนแล้ว 2026-11-28 test ทั้งชุดผ่าน (212 test, skip 1) และลองหน้าเว็บในเบราว์เซอร์จริง (Playwright, จอกว้าง 390 px) ด้วย JWT ทดสอบแล้ว
  ส่วน B4b (`install-startup --screen`, `setup.ps1 -Screen`, `uninstall.ps1`, README/MANUAL §9.4) เขียนแล้ว 2026-11-28 test ทั้งชุดผ่าน
  (214 test, skip 1) และ `ORCH_STRESS=1` ผ่าน แต่ยังไม่ได้รัน `setup.bat -Screen` จริง เพราะต้องใช้สิทธิ์ admin และจะลงทะเบียน task บนเครื่อง (ทำใน B5)
· **B5 ส่วนอัตโนมัติเสร็จ 2026-11-28:** `ORCH_STRESS=1` มีคิว `ui` + screen helper (ffmpeg ปลอม) + operator ที่ดูภาพสด ผ่าน 3 รอบติดกัน
  ส่วนที่ยังเหลือคือ manual checklist ด้วย ffmpeg จริง (§9.10 แถว B5 และ §9.12) ซึ่งต้องใช้เครื่องที่ไม่มี Comodo, user ของ robot ที่ล็อกอินอยู่ และมือถือ
· **หน้าเว็บออกแบบใหม่ 2026-11-28** (change request ใน changelog): โครงคล้าย Orchestrator (ภาพรวม / งาน / สั่งรัน + แผงรายละเอียดของ run)
  ผู้ใช้เลือกจากตัวอย่างที่กดลองได้ API และสิทธิ์ไม่เปลี่ยน มีแค่ `/api/state` ที่เพิ่ม `today` (รายละเอียดอยู่ใน TECHNICAL §14)

### 9.1 ผลสำรวจโค้ดที่เกี่ยวกับ 2B

| ที่ | สิ่งที่พบ | ผลต่อ design |
|---|---|---|
| `finalize`, `run_job` | สถานะสุดท้ายของ run อยู่ใน `job_run.status` (Failed/Dead/Succeeded/Cancelled/Skipped หรือกลับเป็น Pending ตอน shutdown) | helper อ่านสถานะจาก DB เองได้ จึง**ไม่ต้องแก้ engine** |
| `_task_script(..., "logon")` | สร้าง task แบบ AtLogOn + relaunch ทุก 5 นาทีได้อยู่แล้ว | helper ใช้ task แบบเดียวกัน |
| `WinJob` | ไม่ตั้ง `KILL_ON_JOB_CLOSE` โดยตั้งใจ (งานของผู้ใช้ต้องไม่ตายตาม engine) | ffmpeg **ต้องการ**ตรงกันข้าม: ถ้า helper ตาย ffmpeg ต้องตายตาม จึงเพิ่มตัวเลือกนี้ให้ `WinJob` (ค่าเดิมไม่เปลี่ยน) |
| `engine_lock` + `stop_requested` | รูปแบบ heartbeat ใน DB ที่ใช้อยู่แล้ว | helper ใช้รูปแบบเดียวกันในตารางใหม่ |
| `uninstall.ps1` | หา task จากชื่อ `Orch Engine (*)` และ `Orch Web` | ต้องเพิ่ม `Orch Screen (*)` |
| เครื่อง dev | ไม่มี `ffmpeg` และมี Comodo | test อัตโนมัติใช้ ffmpeg ปลอม (สคริปต์ Python) ส่วน ffmpeg จริงต้องทดสอบมือบนเครื่องอื่น |

### 9.2 โครงสร้าง

```
session ผู้ใช้ (logon)                          session 0 (SYSTEM)
  orch.py engine --queue ui   (ไม่แก้)
  orch.py screen --queue ui   (ใหม่) ──► orch.db ◄── orch.py web
      └─ ffmpeg (อัดวิดีโอ / ภาพสด)              └─ อ่านไฟล์ videos/ และ screen/ ข้าง DB
```

- helper ใหม่ `orch.py screen --queue Q` รันใน session ของผู้ใช้ที่ล็อกอิน (เหมือน engine คิว `ui`) วนทุก 1 วินาทีด้วย connection ของตัวเอง
- ถ้ารันใน session 0 (SYSTEM / engine แบบ boot) helper ไม่ยอมเริ่ม (exit 2 พร้อมข้อความ) เพราะไม่มีหน้าจอให้จับ (req §5 ข้อ 2–3)
- หา ffmpeg จาก `ORCH_FFMPEG` ถ้าไม่มีก็หา `ffmpeg.exe` ใน PATH ถ้าไม่เจอให้ exit 2 พร้อมวิธีติดตั้ง
  Orch **ไม่แจกและไม่ติดตั้ง ffmpeg ให้** เพราะ build ทั่วไปเป็น GPL ส่วน Orch เป็น Apache-2.0 MANUAL จะบอกวิธีลงเอง (เช่น `winget install Gyan.FFmpeg`)
- ถ้า helper ไม่ทำงาน คิวยังรันตามปกติ แค่ไม่มีวิดีโอหรือภาพสด และเว็บแสดงว่า "ไม่มีตัวจับภาพ"

### 9.3 Data shape (schema v4, เพิ่มใน v5)

```sql
CREATE TABLE IF NOT EXISTS screen_helper (
    queue       TEXT PRIMARY KEY,
    host        TEXT NOT NULL,
    pid         INTEGER NOT NULL,
    heartbeat   TEXT NOT NULL,     -- helper เขียนทุก 5 วินาที; เกิน 30 วินาที = ไม่ทำงาน
    watch_until TEXT               -- เว็บเขียนตอนมี operator ดูภาพสด: now + 30 วินาที
);
```

- migrate แบบ `CREATE TABLE IF NOT EXISTS` เหมือน v2→v3 และ `orch.py` รุ่นก่อนยังเปิด DB v4 ได้ (มองข้ามตารางนี้) จึงย้อนกลับได้
- **ไม่เก็บว่า run ไหนมีวิดีโอใน DB** ใช้ไฟล์เป็นตัวบอก (`videos/run-<id>-<n>.mp4` ข้าง DB) เพื่อไม่ให้ข้อมูลใน DB กับไฟล์บนดิสก์ไม่ตรงกัน
- ภาพสดเป็นไฟล์เดียวต่อคิว `screen/<queue>.jpg` และถูกเขียนทับทุกเฟรม
- v5 (หลังรีวิวรอบสอง 2026-11-29): ตาราง `screen_watcher (queue, email, until)` เก็บการดูของ operator แต่ละคน เพื่อบันทึก audit ครั้งเดียวต่อการดูหนึ่งรอบ
  และ index ของ `web_audit` (`email, action, ts` และ `ts`) ไม่แก้ตารางเดิม `orch.py` รุ่นก่อนจึงยังเปิด DB v5 ได้

### 9.4 F4 อัดวิดีโอเมื่อจบแบบ Error

1. helper เห็น run ของคิว Q ที่เป็น `Running` ซึ่งยังไม่ได้อัด → เริ่ม
   `ffmpeg -f gdigrab -framerate 5 -i desktop -t <timeout_sec + 60> -c:v libx264 -preset ultrafast -crf 32 -pix_fmt yuv420p -movflags +frag_keyframe+empty_moov videos/run-<id>-<n>.mp4`
   - fragmented MP4 ยังเปิดดูได้แม้ ffmpeg ถูกฆ่ากลางทาง และเล่นในเบราว์เซอร์มือถือได้ (MKV เล่นบน iPhone ไม่ได้)
   - `-t` จำกัดความยาวไว้ที่ timeout ของ Job + 60 วินาที เผื่อ helper ค้าง
   - ถ้าดิสก์ว่างน้อยกว่า `VIDEO_MIN_FREE_MB` (2,000) ให้ไม่อัดและเขียน WARN ลง log ของ run
2. run ไม่อยู่ในสถานะ `Running` แล้ว → หยุด ffmpeg อย่างนุ่มนวล (ส่ง `q` ทาง stdin รอ 5 วินาที ถ้ายังไม่จบให้ kill)
3. ตัดสินจากสถานะใน DB: `Failed`/`Dead` **เก็บ** แล้วเพิ่ม log ของ run ว่า `screen recording kept: run-<id>-<n>.mp4`
   ส่วนสถานะอื่นทั้งหมด (`Succeeded`, `Cancelled`, `Skipped`, กลับเป็น `Pending`) **ลบทิ้ง** (req §5 ข้อ 1)
4. helper เริ่มทำงานใหม่ระหว่างที่ run ยังรันอยู่ → อัดไฟล์ใหม่โดยเพิ่มเลข `<n>` วิดีโอจะมีเฉพาะช่วงหลังจาก helper กลับมา
   ส่วนไฟล์ที่ค้างอยู่ของ run ที่จบแล้ว ให้ใช้กฎข้อ 3 ตอน helper เริ่มทำงาน
5. ลบวิดีโอที่ครบอายุทุกชั่วโมง: เก่ากว่า `ORCH_VIDEO_DAYS` (ค่าเริ่มต้น 7 วัน) หรือ run ของไฟล์นั้นถูก `prune` ไปแล้ว
6. ffmpeg อยู่ใน `WinJob(kill_on_close=True)` ถ้า helper ตายหรือถูก `Stop-ScheduledTask` ffmpeg ก็ตายตาม และไม่อัดค้างจนดิสก์เต็ม

สิ่งที่กำหนดเพิ่มตอนเขียน B2 (2026-11-28 รายละเอียดอยู่ใน TECHNICAL §7 และ §18):
- ระหว่างอัดและก่อนตัดสิน ไฟล์ชื่อ `run-<id>-<n>.rec.mp4` ถ้าเก็บจะเปลี่ยนชื่อเป็น `run-<id>-<n>.mp4` helper ที่เริ่มใหม่จึงรู้ว่าไฟล์ไหนยังไม่ได้ตัดสิน
  (ข้อ 4) โดยไม่ log `kept` ซ้ำ และเว็บใน B4 จะแสดงเฉพาะไฟล์ `.mp4` ที่ตัดสินแล้ว
- Job ที่ตั้ง timeout เป็น 0 (ไม่จำกัด) ใช้ `-t` = 4 ชั่วโมง + 60 วินาที
- ถ้า ffmpeg จบเอง (error หรืออัดครบ `-t`) helper ไม่เปิดใหม่สำหรับ run เดิม ไม่อย่างนั้นจะเปิดซ้ำทุกวินาที
- เพิ่ม `-vf crop=trunc(iw/2)*2:trunc(ih/2)*2` เพราะ libx264 กับ yuv420p ไม่รับขนาดภาพที่เป็นเลขคี่ และส่ง stderr ของ ffmpeg ไปที่ `logs/ffmpeg-<queue>.log`
- ระยะเก็บวิดีโอตั้งด้วย environment variable `ORCH_VIDEO_DAYS` (จำนวนเต็ม ≥ 1) ถ้าค่าผิด helper จะไม่เริ่ม (exit 2)

**แก้ข้อ 1 หลังลองกับ ffmpeg จริง (2026-11-28, ffmpeg 9.1, TEST-PC):** คำสั่งเดิม (`-movflags +frag_keyframe+empty_moov`) ที่ถูก kill
หลังอัดได้ 5–6 วินาที ได้ไฟล์ 36 bytes ที่เปิดไม่ได้ ("moov atom not found") ซึ่งขัดกับที่ข้อ 1 คาดไว้ สาเหตุมี 3 อย่าง:
x264 รอ lookahead ประมาณ 8 วินาที, keyframe ห่างกัน 250 frame (50 วินาที) และ ffmpeg เขียนลงดิสก์ทีละ buffer 256 KB
คำสั่งที่ใช้จริงจึงเพิ่ม `-tune zerolatency -g 50` และเปลี่ยน movflags เป็น
`-movflags +empty_moov+default_base_moof -frag_duration 1000000 -flush_packets 1` (fragment ทุก 1 วินาที เขียนลงดิสก์ทันที)
ผลที่วัดได้:
- ถูก kill ตอน 5 วินาที เปิดได้ 4 วินาที และตอน 20 วินาที เปิดได้ 21 วินาที
- หยุดด้วย `q` ได้ไฟล์สมบูรณ์
- ขนาดประมาณ 0.055 MB/s (≈33 MB ต่อ 10 นาที บนจอที่ไม่ค่อยเปลี่ยน)
- CPU ของ ffmpeg ประมาณ 17% ของ 1 core
- กดเลื่อนวิดีโอได้ทุก 10 วินาที (`-g 50`)

### 9.5 F5 ดูหน้าจอสด

1. operator เปิดดูภาพสด → เว็บเรียก `screen_watch(con, queue, email)` ใน `orch.py` ซึ่งตั้ง `watch_until = now + 30s`
   และบันทึก `web_audit` action `screen` ครั้งเดียวต่อการดูหนึ่งรอบของ operator แต่ละคน (ตาราง `screen_watcher`) ไม่ใช่ทุกเฟรม
   (แก้หลังรีวิว 2026-11-28 และ 2026-11-29: operator คนที่สองถูกบันทึกด้วย และคนที่ดูต่อเนื่องไม่ได้แถวใหม่ทุก 30 วินาที ดู TECHNICAL §7)
2. helper เห็นว่า `watch_until > now` **และ**คิวมี run ที่ `Running` อยู่ → เปิด
   `ffmpeg -f gdigrab -framerate 0.5 -i desktop -vf scale=1280:-2 -q:v 8 -update 1 -atomic_writing 1 screen/<queue>.jpg`
   (เขียนไฟล์ใหม่แล้วเปลี่ยนชื่อทับ เว็บจึงไม่อ่านได้ไฟล์ที่เขียนไม่ครึ่ง)
3. หน้าเว็บขอภาพทุก 2 วินาที ทุกครั้งที่ขอจะต่ออายุ `watch_until` ไปอีก 30 วินาที
4. ปิดหน้าดูภาพ หรือแท็บถูกซ่อน → ไม่มีการต่ออายุ → หลัง 30 วินาที helper หยุด ffmpeg และลบ `screen/<queue>.jpg` (req §9 2B ข้อ 4)
   งานจบก่อนหมดเวลาก็หยุดทันที เพราะ req กำหนดให้ดูได้ "ขณะ Job กำลังทำงาน" เท่านั้น
5. เว็บส่งภาพเฉพาะเมื่อไฟล์อายุไม่เกิน 10 วินาที ถ้าเก่ากว่านั้นตอบ 204 พร้อมสถานะ (รอภาพ / ไม่มีงานรัน / ไม่มีตัวจับภาพ)
6. ปริมาณข้อมูล: ภาพ 1280 px ขนาดประมาณ 100–200 KB ทุก 2 วินาที ≈ 50–100 KB/s ต่อคนดู (req §5 ข้อ 7)

สิ่งที่กำหนดเพิ่มตอนเขียน B3 (2026-11-28 รายละเอียดอยู่ใน TECHNICAL §7):
- `screen_watch` ตรวจสิทธิ์ operator ใน `orch.py` เอง (แบบเดียวกับ `web_enqueue`/`web_cancel`) ถ้าเป็น viewer จะถูกปฏิเสธและบันทึก `denied` ใน `web_audit`
  ถ้าคิวไม่มี helper จะไม่เขียนอะไร และคืน `{helper_running, job_running}` เพื่อให้เว็บตอบ 204 พร้อมสถานะ (ข้อ 5)
- ถ้า ffmpeg ของภาพสดจบเองระหว่างที่ยังมีคนดู helper จะรอ 30 วินาทีก่อนเปิดใหม่ ไม่เปิดซ้ำทุกวินาที
- ffmpeg ของวิดีโอและของภาพสดใช้โค้ดจัดการโปรเซสชุดเดียวกัน (`_Ffmpeg`) ทั้งสองตัวอยู่ใน Job Object แบบ kill-on-close

### 9.6 HTTP API ที่เพิ่ม (operator เท่านั้น viewer ได้ 403)

| Method + path | ทำอะไร |
|---|---|
| `GET /api/state` | เพิ่ม `screen: [{queue, helper_running, live}]` และ `has_video` ของ run ล่าสุด (เฉพาะ operator) |
| `GET /api/screen/<queue>` | `screen_watch` + ส่ง `image/jpeg` หรือ 204 · ต้องมี header `X-Orch-Request: 1` (หน้าเว็บใช้ `fetch` แล้วแสดงผ่าน blob URL) เพราะ request นี้สั่งให้เครื่องเริ่มจับภาพ |
| `GET /api/runs/<id>/video?n=<n>` | ส่ง `video/mp4` รองรับ `Range` (206) เพราะ Safari ต้องใช้ · บันทึก audit action `video` ครั้งแรกที่ขอแต่ละไฟล์ |

- `<queue>` ต้องเป็นชื่อคิวที่มีอยู่จริง ส่วน `<id>` และ `<n>` ต้องเป็นตัวเลข เว็บสร้าง path ไฟล์เอง ไม่ใช้ชื่อไฟล์ที่ผู้ใช้ส่งมา จึงไม่มีช่องให้ path traversal
- CSP เดิม `default-src 'self'` ครอบคลุม `img`/`media` อยู่แล้ว (blob URL ต้องเพิ่ม `img-src 'self' blob:`)

สิ่งที่กำหนดเพิ่มตอนเขียน B4a (2026-11-28 รายละเอียดอยู่ใน TECHNICAL §14):
- `/api/state` ของ operator ส่ง `videos: [<n>...]` ของแต่ละ run แทน `has_video` เพราะ run หนึ่งมีวิดีโอได้หลายส่วน (helper เริ่มใหม่ระหว่างงาน)
- เพิ่ม header `Cross-Origin-Resource-Policy: same-origin` ทุก response เพราะ `<video>` ส่ง header เองไม่ได้ endpoint วิดีโอจึงไม่ได้บังคับ `X-Orch-Request` ส่วน CORP กันเว็บอื่นฝังวิดีโอ
- audit `video` บันทึกครั้งแรกที่**แต่ละอีเมล**ขอแต่ละไฟล์ เพื่อให้รู้ครบว่าใครดูไฟล์ไหนบ้าง
- `orch.py` เพิ่ม `kept_videos` และ `web_video` (ตรวจสิทธิ์ + audit) เว็บจึงไม่มี logic ของตัวเองตามกติกาเดิม
- ข้อที่ต้องยืนยันกับ ffmpeg จริง (§9.12): ขณะที่เว็บกำลังอ่าน `screen/<queue>.jpg` บน Windows การ rename ทับของ ffmpeg อาจล้มเหลว เว็บจึงเปิดไฟล์อ่านแล้วปิดทันที
  (ลองแล้ว 2026-11-28: อ่านทุก 20 ms นาน 30 วินาที ffmpeg ไม่ตาย ดู §9.12)

### 9.7 การติดตั้ง

- `orch.py install-startup --screen --queue ui` สร้าง task `Orch Screen (ui)` แบบ logon ของผู้ใช้ที่ติดตั้ง (เหมือน `--trigger logon`)
- `setup.ps1 -Screen` เรียก verb นี้เท่านั้น ส่วน `uninstall.ps1` ลบ task `Orch Screen (*)` ของโฟลเดอร์นี้ด้วย
- `videos/` และ `screen/` อยู่ข้าง DB จึงได้สิทธิ์โฟลเดอร์ที่ `setup.ps1` จำกัดไว้แล้ว ผู้ใช้ logon ต้องเขียนได้ (มีสิทธิ์นี้อยู่แล้วตั้งแต่ commit `39805ab`)
- `tools/backup_db.py` ไม่ backup วิดีโอ (ตั้งใจ: เป็นข้อมูลชั่วคราวที่อาจมีข้อมูลลูกค้า)
- สิ่งที่กำหนดเพิ่มตอนเขียน B4b (2026-11-28): `-Screen` ใช้ได้กับ `-Trigger logon` เท่านั้น, ไม่พบ ffmpeg แค่เตือน (PATH ของ user ของ robot อาจต่างจาก admin),
  การอัปเดตหยุด task ของ helper ตรง ๆ (ไม่มี graceful stop ผ่าน DB แต่ ffmpeg ตายตามและไฟล์ที่ค้างถูกตัดสินโดย helper ตัวถัดไป),
  และ helper เขียน log ก่อนตรวจ ffmpeg / session 0 เพื่อให้เห็นสาเหตุที่ไม่เริ่มใน `logs/screen-<queue>.log`

### 9.8 ความปลอดภัยและข้อมูลส่วนบุคคล

- วิดีโอและภาพสดอาจมีข้อมูลลูกค้าหรือรหัสผ่านบนจอ (req §5 ข้อ 6) จึงดูได้เฉพาะ operator ตรวจสิทธิ์ที่ server ทุก endpoint
- ไม่มีไฟล์ออกจากเครื่องนอกจากตอนที่ operator เปิดดูผ่าน Tunnel และทุกการดูมีบันทึกใน `web_audit` (ใคร ดูอะไร เมื่อไร)
- เว็บในโหมด `--no-auth` ไม่ส่งวิดีโอหรือภาพสด (403) เพราะโหมดนี้ไม่มีตัวตนของคนดู
- ไม่มีความลับใหม่ ไม่มี dependency ใหม่ฝั่ง Python ส่วน ffmpeg เป็น optional ที่อนุมัติแล้ว (req §8 ข้อ 1) และผู้ติดตั้งต้องอัปเดตเอง
- ความเสี่ยงที่ยังมีอยู่: ภาพดำเมื่อผู้ใช้ตัดหรือย่อ RDP (req §5 ข้อ 4) ซึ่งแก้ไม่ได้จากฝั่ง Orch จะเขียนไว้ใน MANUAL

### 9.9 ทางเลือกที่ไม่เลือก

| ทางเลือก | เหตุที่ไม่เลือก |
|---|---|
| engine คิว `ui` อัดเองใน `run_job`/`finalize` (วิดีโอตรงกับงานทุกวินาที) | ต้องแก้ engine ซึ่ง req เขียนว่าไม่แก้ และถ้าส่วนจัดการ ffmpeg มี bug จะทำให้คิวรันทีละงานไม่ได้ ผู้ใช้เลือก helper เมื่อ 2026-11-28 ข้อเสียของ helper คือวิดีโอเริ่มช้ากว่างานได้ประมาณ 1 วินาที |
| จับภาพด้วย Python ล้วน (`ctypes` + GDI แล้วเข้ารหัสเป็น PNG ด้วย `zlib`) ไม่ต้องมี ffmpeg สำหรับ F5 | PNG เต็มจอมีขนาด 1–3 MB ต่อภาพ หนักเกินไปสำหรับมือถือผ่าน Tunnel และ stdlib เข้ารหัส JPEG หรือวิดีโอไม่ได้ ซึ่ง F4 ก็ยังต้องใช้ ffmpeg อยู่ดี |
| เก็บว่า run ไหนมีวิดีโอเป็นคอลัมน์ใน `job_run` | ต้องแก้ตารางที่ engine ใช้ และข้อมูลใน DB อาจไม่ตรงกับไฟล์ที่ถูกลบไปแล้ว |
| ใช้ไฟล์ธงแทนตาราง `screen_helper` | เว็บ (SYSTEM) กับ helper (ผู้ใช้) อาจมีสิทธิ์ไฟล์ไม่ตรงกัน และ DB เป็นช่องทางสื่อสารที่ใช้กับ `stop-engine` อยู่แล้ว |

### 9.10 แผนการสร้าง (2B)

| Slice | งาน | หลักฐานว่าเสร็จ |
|---|---|---|
| B1 | schema v4, `WinJob(kill_on_close)`, verb `screen` (heartbeat, ตรวจ session 0, หา ffmpeg), `screen_helper_states` | test: migrate v3→v4 นับแถวตรงกัน, ไม่มี ffmpeg/รันใน session 0 ได้ exit 2, heartbeat ขึ้นใน DB, test เดิมผ่าน |
| B2 | F4 อัด/เก็บ/ลบ + ลบตามอายุ + log ของ run | test ด้วย ffmpeg ปลอม: งานที่ Failed/Dead มีไฟล์, Succeeded/Cancelled/requeue ไม่มีไฟล์, helper ตายแล้ว ffmpeg ตายตาม, ไฟล์ครบอายุถูกลบ |
| B3 | F5 `screen_watch` + helper เปิด/ปิดภาพสด + audit | test ด้วย ffmpeg ปลอม: เริ่มเมื่อมีคนดูและมีงานรัน, หยุดและลบไฟล์ภายใน ~31 วินาทีเมื่อไม่มีคนดู, audit หนึ่งแถวต่อการดูหนึ่งรอบ |
| B4 | endpoint ในเว็บ (+ Range) + UI + `install-startup --screen`, `setup.ps1 -Screen`, `uninstall.ps1` + README/MANUAL/TECHNICAL | test ผ่าน HTTP จริง: viewer/`--no-auth` ได้ 403, ไม่มี header ได้ 403, Range ได้ 206 ถูกช่วง; `test_11_install` ผ่าน (BOM/CRLF) |
| B5 | test ทั้งชุด + `ORCH_STRESS=1` มี helper ด้วย + manual checklist ด้วย ffmpeg จริง (เครื่องที่ไม่มี Comodo, session ที่ล็อกอินอยู่) | วิดีโอเล่นได้บน iPhone/Android, ภาพสดจากมือถือ, ปิดหน้าแล้วไม่มี `ffmpeg.exe` ใน Task Manager ภายใน 30 วินาที, บันทึกเรื่องภาพดำเมื่อตัด RDP |

### 9.11 Rollback

- ปิด 2B: `Unregister-ScheduledTask 'Orch Screen (ui)'` (engine และเว็บไม่ได้รับผลกระทบ) แล้วลบโฟลเดอร์ `videos/` และ `screen/` ได้
- โค้ดเก่าเปิด DB v4 ได้ ตาราง `screen_helper` ถูกมองข้าม

### 9.12 สิ่งที่ต้องยืนยันกับ ffmpeg จริงตอน B2/B3

ผลการลองกับ ffmpeg 9.1 (Gyan full build จาก winget) บน TEST-PC ที่ล็อกอินอยู่ (session 1) เมื่อ 2026-11-28 โดยเรียกโค้ดของ Orch เอง:
- ✅ `video_command` ทั้งชุด (gdigrab + crop + libx264 + fragmented MP4) รันได้จริง และการส่ง `q` ทาง stdin ทำให้ไฟล์ปิดสมบูรณ์ (หยุดภายใน 0.5–0.7 วินาที)
- ✅ `-atomic_writing` ของ image2 muxer มีใน build นี้
- ✅ ไฟล์ที่ถูก kill กลางทางเปิดได้ (ffprobe) **หลังแก้คำสั่งตาม §9.4** (คำสั่งเดิมเปิดไม่ได้) ยังไม่ได้ลองเล่นใน Safari จริง
- ✅ เว็บอ่าน `screen/<queue>.jpg` ชนกับตอน rename: ให้อีก thread อ่านทุก 20 ms นาน 30 วินาที ffmpeg ของภาพสดไม่ตาย
  ได้ 13 เฟรม และไม่มี error ใน log ครั้งที่อ่านไม่สำเร็จ (ก่อนเฟรมแรกและช่วงที่กำลัง rename) เว็บตอบ 204 "รอภาพ" ตามปกติ
- ✅ end to end: engine `ui` + `orch.py screen` จริง งานที่ Dead มีวิดีโอเปิดได้ (8.2 วินาที) งานที่สำเร็จไม่มีไฟล์
  ภาพสดขึ้นระหว่างที่มีคนดูและถูกลบหลังงานจบ ไม่มี `ffmpeg.exe` ค้าง
- ⏳ CPU ของ gdigrab ที่ 5 fps วัดได้ประมาณ 17% ของ 1 core บนเครื่อง dev แต่ยังไม่ได้วัดบนเครื่องที่รัน UiPath (ถ้า robot ช้าลง ให้ลดเป็น 2 fps)
- ⏳ เล่นวิดีโอและดูภาพสดจากมือถือ (iPhone Safari / Android Chrome) ผ่าน Tunnel จริง และจอ RDP ที่ความกว้างเป็นเลขคี่

## 10. แผนการสร้าง (2A) แต่ละ slice รันและตรวจได้ก่อนไป slice ถัดไป

| Slice | งาน | หลักฐานว่าเสร็จ |
|---|---|---|
| S1 | schema v3 + migrate, `remote_run` ใน CLI/GUI/`query`, `web_enqueue`/`web_cancel`/audit, verb `web-user` | test ใหม่ผ่าน, migrate DB v2 สำเนาจริงแล้วนับแถวก่อน/หลังตรงกัน, test เดิมทั้งหมดผ่าน |
| S2 | `orch_web.py` โหมด `--no-auth` (GET ทั้งหมด + หน้าเว็บ) | เปิดเว็บจริงด้วยเบราว์เซอร์และเห็นงานรันสด, test ว่า POST ได้ 403 |
| S3 | ตรวจ JWT + role + POST + CSRF | test ด้วย key ทดสอบ: ไม่มี token / ลายเซ็นปลอม / หมดอายุ / aud ผิด / viewer ยิง POST / ไม่มี header CSRF ต้องโดนปฏิเสธทุกกรณี และ operator สั่งรันกับยกเลิกได้ |
| S4 | `install-startup --web`, `setup.ps1 -Web`, `README`/`MANUAL`/`TECHNICAL` | `test_11_install` ผ่าน (BOM/CRLF), สคริปต์ที่ generate ออกมาตรงกับที่ต้องการ |
| S5 | stress test เพิ่มเว็บ + test ทั้งหมด | `ORCH_STRESS=1` ผ่าน และ test ทั้งชุดผ่าน |

หลัง S5: UAT ด้วย Cloudflare จริงของผู้ใช้ (ต้องผ่าน GATE B เพราะเป็นการเปิดระบบจริงสู่อินเทอร์เน็ต)
รวมทั้งทดสอบล็อกอินด้วย Hotmail ตาม req §8 ข้อ 2

## 11. Rollback

- ปิดเว็บ: `Unregister-ScheduledTask 'Orch Web'` แล้วปิด Tunnel หรือ Access app ใน Cloudflare ซึ่ง engine ไม่ได้รับผลกระทบ
- กลับไปใช้โค้ดเก่า: `orch.py` รุ่นก่อนยังเปิด DB v3 ได้ (คอลัมน์และตารางที่เพิ่มมาจะถูกมองข้าม)
- กลับไปใช้ DB เก่า: restore จาก backup ที่ทำก่อน migrate

## 12. F6 เมนูสลับเครื่อง (2026-11-30, req §10)

**Data shape:** ไม่แก้ schema และไม่แก้ engine ค่าตั้งอยู่ใน environment ของเครื่อง

- `orch.web_sites() -> list[dict]` อ่าน `ORCH_WEB_SITES` คั่นแต่ละเครื่องด้วย `;` และชื่อกับ URL ด้วย `=` คืน `[{"name", "url"}]`
  (ว่าง = `[]`) ตรวจที่ขอบ: ชื่อ 1–40 ตัวอักษร ไม่มีตัวควบคุม, URL ต้องเป็น `https://<host>[:port][/]` เท่านั้น
  (ไม่มี path, query, fragment, user:password), ชื่อและ host ห้ามซ้ำ, ไม่เกิน `WEB_SITES_MAX` (20) ผิดข้อไหน = `OrchError` ระบุข้อนั้น
- `orch_web.serve()` เรียก `web_sites()` ก่อนเปิด port แบบเดียวกับ `audit_days()` ค่าผิด = exit 2 engine ไม่ได้รับผล
- `make_server(..., sites=())` เก็บรายชื่อไว้ใน handler, `/api/state` มี `"sites"` ทุก role ทุกโหมด
- หน้าเว็บ: `<select id="site">` ใน topbar สร้างใหม่เฉพาะเมื่อรายชื่อเปลี่ยน (dropdown ที่เปิดอยู่จะไม่หลุดตอน refresh)
  เลือกเครื่องที่ host ตรงกับ `location.host` ไว้ ถ้าไม่ตรงกับเครื่องไหนเพิ่มตัวเลือก "เครื่องนี้" กดเลือกแล้ว `location.assign(url + "/" + location.hash)`
  และตรวจซ้ำในหน้าเว็บว่า URL ขึ้นต้นด้วย `https://` ก่อนเปลี่ยนหน้า

**ความปลอดภัย:** ไม่เปลี่ยน CSP, CORP, การตรวจ Origin/Host หรือ JWT ไม่มีการดึงข้อมูลข้ามเครื่อง
รายชื่อมาจากผู้ดูแลเครื่อง (`setx /M`) ไม่ได้มาจาก request จึงไม่มี open redirect และการบังคับ `https://` กัน `javascript:` URL
ชื่อเครื่องแสดงด้วย `textContent` ตามกติกาเดิม

**Access:** ใช้ Access application เดียวครอบทุก hostname (ทุกเครื่องใช้ AUD เดียวกัน) หรือแยก application ก็ได้
ถ้าแยก ผู้ใช้อาจต้องผ่านหน้า Access อีกครั้งตอนสลับ (ยังต้องยืนยันใน UAT)

**ทางเลือกที่ไม่เลือก:** URL เดียวแยก path และเว็บกลาง (Hub) ดู `docs/plan.md`

**Rollback:** ลบ `ORCH_WEB_SITES` (`reg delete` หรือ `setx /M ORCH_WEB_SITES ""`) แล้ว restart task `Orch Web` เมนูหายไป
หรือกลับไปใช้โค้ดก่อนหน้า โค้ดเก่าไม่อ่านค่านี้จึงไม่มีผล

**แผน test:** unit ของ `web_sites()` (ค่าถูก/ผิดทุกกรณี), `/api/state` ผ่าน HTTP จริงทั้ง local และ access mode (viewer/operator),
CLI `orch.py web` ค่าผิด = exit 2, กติกาหน้าเว็บ (`node --check`, ไม่มี `innerHTML`), เปิดในเบราว์เซอร์จริงสองเครื่องจำลอง (2 port) ที่ 1280 px และ 390 px
