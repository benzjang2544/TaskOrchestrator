# Phase 2 Design: สั่งงาน Orch ผ่าน Web

Level: R · อ้างอิง `docs/req.md` (อนุมัติ 2026-11-27) · สถานะ: **GATE A ผ่าน 2026-11-27** · S1 เขียนแล้ว (2026-11-27) · S2–S5 เขียนแล้ว (2026-11-28) · S1–S5 รอ test ทั้งชุด (และ `ORCH_STRESS=1`) บนเครื่องที่ไม่มี Comodo (ดู `docs/changelog.md`)

เอกสารนี้ออกแบบ 2A (F1–F3) ละเอียดพอให้เริ่มเขียนโค้ด ส่วน 2B (F4–F5) เป็นโครงร่าง
และจะกลับมาขออนุมัติอีกครั้งก่อนเริ่ม 2B เพราะต้องแก้ส่วน run ของ engine (ดูหัวข้อ 9)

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
- `web_audit` ไม่ถูก `prune` ลบ เพราะเป็นหลักฐานว่าใครสั่งอะไร (มีขนาดเล็ก)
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

## 9. 2B (F4–F5) โครงร่าง รออนุมัติแยกก่อนเริ่ม

- จับภาพต้องทำใน session ของผู้ใช้ที่ล็อกอิน แต่เว็บรันเป็น SYSTEM จึงต้องให้ process ที่อยู่ใน session ผู้ใช้ทำแทน
  ตัวเลือกคือ engine ของคิว `ui` หรือ helper แยก (`orch.py screen --queue ui` ที่เปิดตอนล็อกอิน)
- F5: เว็บเขียนเวลา "มีคนดูถึง" ลง DB ฝั่งที่อยู่ใน session เห็นแล้วเปิด
  `ffmpeg -f gdigrab -i desktop -r 0.5 -update 1 screen-<queue>.jpg` และหยุดเมื่อไม่มีคนดูเกิน 30 วินาที จากนั้นเว็บส่งไฟล์ภาพให้
- F4: ต้องเริ่ม `ffmpeg` พร้อม run และหยุดตอน `finalize` จึงต้องแก้ `run_job` ใน engine ซึ่งขัดกับ "engine เดิม (ไม่แก้)" ใน req
  จะเสนอรายละเอียดและขออนุมัติตอนเริ่ม 2B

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
