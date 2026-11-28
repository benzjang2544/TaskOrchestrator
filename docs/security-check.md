# Security check: Phase 2A (หน้าเว็บ S1–S5)

Level: R · ตรวจเมื่อ 2026-11-28 บน branch `phase2-s1-wip` (commit `d143176`) · ผู้ตรวจ: Claude (ตรวจจากโค้ดและ test)
สถานะ: **ผ่านบางส่วน** ข้อที่ยังรอผลจาก test บนเครื่องที่ไม่มี Comodo หรือรอการตัดสินใจ ระบุไว้ในแต่ละข้อ

สัญลักษณ์: ✅ ผ่าน (มีหลักฐาน) · ⏳ รอตรวจ · ⚠️ ความเสี่ยงที่ต้องให้เจ้าของระบบยอมรับ

## 1. ไม่มีความลับในโค้ด, config ใน repo หรือ log — ✅

- `git grep` หาค่าที่เป็น password/secret/token/api key ที่ใส่ไว้ตรง ๆ, ข้อความที่หน้าตาเหมือน JWT (`eyJ...`), base64 ยาว
  และไฟล์ `.env`/`*.pem`/`*.key` ใน repo: **ไม่พบ** (ไม่รวม `tests/` ซึ่งมีแค่ RSA key ทดสอบที่สร้างตอนรัน test)
- Orch ไม่ถือความลับของ Phase 2: token ของ Tunnel อยู่ใน service ของ `cloudflared` ส่วน `ORCH_WEB_TEAM`/`ORCH_WEB_AUD` ไม่ใช่ความลับ
- `web.log` บันทึกแค่ IP, method, path (ตัด query string ออก), status, อีเมล (`orch_web.py`, `_handle`) ไม่บันทึก header, cookie หรือ JWT
- `/api/state` ไม่ส่ง params ของ Job เพราะอาจมี connection string (`_job_info`, ตรวจใน `test_15_web.test_state`)
- ⚠️ ข้อจำกัดเดิมจาก Phase 1: output ของงานที่พิมพ์ความลับออกมาจะอยู่ใน `run_log` และหน้าเว็บแสดง log ให้ทุกคนที่ผ่าน Access รวมถึง viewer
  การป้องกันคือห้ามให้ Job พิมพ์ความลับ (MANUAL §10.3) **ต้องให้เจ้าของระบบยอมรับ** หรือเปลี่ยนให้ดู log ได้เฉพาะ operator (change request)

## 2. ตรวจสิทธิ์ที่ server ไม่ใช่แค่ซ่อนปุ่ม — ✅ จากโค้ดและ test HTTP จริง · ⏳ UAT

- ทุก request ผ่าน `auth.identify()` ก่อนเข้า route (`Handler._handle`) โหมด access ไม่มี JWT ที่ตรวจผ่าน = 401 ทั้งหน้าเว็บและ API
- ตรวจ JWT เอง (`AccessVerifier`): รับเฉพาะ `RS256` (กัน `alg=none` และ HS256 ที่ใช้ public key เป็น secret), ลายเซ็น PKCS#1 v1.5 เทียบทั้งก้อน
  ด้วย `hmac.compare_digest`, `aud`, `iss`, `exp`/`nbf` (เผื่อ 60 วินาที), ต้องมี `email` ไม่เชื่อ header `Cf-Access-Authenticated-User-Email`
- key ของทีมดึงผ่าน HTTPS (`urllib` ตรวจใบรับรองตามค่าเริ่มต้น) จาก `https://<team>/cdn-cgi/access/certs` และ team ต้องเป็นชื่อ host เท่านั้น
- role ตรวจใน `orch.py` (`web_enqueue`/`web_cancel`) ไม่ใช่ในหน้าเว็บ ทุกการปฏิเสธบันทึก `denied` และ Job ต้องเปิด `remote_run` บนเครื่องเท่านั้น
- โหมด `--no-auth` ปฏิเสธ POST ทุกตัวก่อนถึง `orch.py` ถ้าไม่ได้ตั้งค่า Access และไม่ใส่ `--no-auth` เว็บจะไม่ยอมเริ่ม (fail closed)
- หลักฐาน: `TestVerifier` 6/6 และการเรียก route จริงของ `Handler` 19/19 (โหมด access) + 20/20 (โหมด local) ผ่านด้วย `http.server` จำลอง
  ✅ `test_15_web`, `test_16_web_auth` ผ่าน HTTP จริง (2026-11-28 เครื่องที่ไม่มี Comodo, commit `ad65b2d`)
  ⏳ UAT ยิง POST ตรงด้วย JWT ของ viewer จาก Cloudflare จริง (req §9) ยังไม่ได้รัน

## 3. ตรวจ input ที่ขอบ — ✅

| ขอบ | การตรวจ |
|---|---|
| path | route แบบ `fullmatch` เท่านั้น `<id>` ต้องเป็นตัวเลข อย่างอื่น 404 |
| `?after=` | ต้องเป็นตัวเลข ไม่อย่างนั้น 400 |
| body ของ POST | `Content-Length` ต้องเป็นตัวเลขและไม่เกิน 4 KB ไม่อย่างนั้น 413 (body ไม่ถูกใช้) |
| JWT | ไม่เกิน 8 KB, ต้องมี 3 ส่วน, JSON ต้องเป็น object, `exp`/`nbf` ต้องเป็นตัวเลข |
| ชื่อ Job / run id | `orch.py` ตรวจว่ามีอยู่จริง (404) และตรวจกฎ (400) ใน transaction |
| `ORCH_WEB_TEAM` | ต้องเป็นชื่อ host (`TEAM_RE`) |
| CSRF | POST ต้องมี `X-Orch-Request: 1` และ `Origin` (ถ้ามี) ต้องตรงกับ `Host` ไม่ตั้ง CORS header |
| การแสดงผล | หน้าเว็บใช้ `textContent` เท่านั้น (ไม่มี `innerHTML`), CSP `default-src 'self'; frame-ancestors 'none'`, `nosniff`, `no-store`, `Referrer-Policy: no-referrer` |

## 4. ข้อมูลส่วนบุคคล — ✅ · ⚠️ ระยะเวลาเก็บ

- เก็บแค่อีเมล: `web_user` (operator/viewer), `web_audit` (ใคร ทำอะไร เมื่อไร) และ `web.log` (อีเมล + IP)
- ดูรายชื่อและ audit ได้เฉพาะบนเครื่อง (CLI/GUI) หน้าเว็บแสดงแค่อีเมลของคนที่ล็อกอินอยู่
- ⚠️ `web_audit` ไม่ถูก `prune` (ตั้งใจ เพื่อเป็นหลักฐาน) จึงเก็บอีเมลไว้ไม่มีกำหนด ส่วน `web.log` หมุนเวียนที่ 5 MB × 5 ไฟล์
  **ต้องให้เจ้าของระบบกำหนดระยะเวลาเก็บ** ตามนโยบาย PDPA ขององค์กร
- หมายเหตุ: IP ใน `web.log` จะเป็น `127.0.0.1` เสมอเมื่อเข้าผ่าน Tunnel (Orch ไม่อ่าน header IP ของ Cloudflare เพราะปลอมได้ถ้าไม่ผ่าน Tunnel)
  IP จริงดูได้ใน log ของ Cloudflare Access

## 5. Dependencies — ✅

- ฝั่ง Python ใช้ stdlib เท่านั้น ไม่มี package เพิ่ม (`pyodbc` เดิมใช้เฉพาะงาน `sql`)
- โปรแกรมภายนอกแบบ optional: `cloudflared` (อัปเดตผ่าน Cloudflare) และ `ffmpeg` (ยังไม่ใช้ จนกว่าจะทำ 2B)
- Python ที่ใช้ต้องเป็นรุ่นที่ยังได้รับ security update (ตอนนี้บนเครื่อง dev คือ 3.12.10)

## 6. Backup และ restore — ⏳

- มี `tools/backup_db.py` (online backup ของ SQLite) และขั้นตอนใน MANUAL §10.6 และ `docs/runbook.md` §6
- ⏳ **ยังไม่ได้ลอง restore** และยังไม่ได้ backup DB จริงก่อน migrate เป็น v3 (ต้องทำบนเครื่องจริงก่อน GATE B)

## 7. ความเสี่ยงอื่นที่พบระหว่างตรวจ

| ความเสี่ยง | ระดับ | สถานะ |
|---|---|---|
| ไม่มี rate limit: คนที่ผ่าน Access หรือโปรแกรมบนเครื่องที่ต่อ `127.0.0.1` ยิง request ถี่ ๆ ได้ (`ThreadingHTTPServer` เปิด thread ต่อ request) | ต่ำ: ต้องผ่าน Access ก่อน และ request ที่ไม่มี JWT ถูกปฏิเสธก่อนแตะ DB | ⚠️ ยอมรับได้ถ้าเจ้าของระบบเห็นด้วย |
| โปรแกรมอื่นบนเครื่องต่อ `127.0.0.1:8765` ได้โดยไม่ผ่าน Tunnel | ต่ำ: ยังต้องมี JWT ที่ลงลายเซ็นโดย Cloudflare | ✅ ป้องกันโดยการตรวจ JWT |
| ตั้ง Access ผิดแล้วเว็บเปิดโล่ง | กลาง | ✅ เว็บปฏิเสธทุก request ที่ไม่มี JWT อยู่แล้ว และ MANUAL §9.3 ขั้น 10 + runbook §3 ให้ทดสอบด้วย Incognito / ตรวจว่าได้ 401 |
| security software sandbox Python (Comodo) ทำให้ระบบทำงานผิดแบบเงียบ | สูงบนเครื่องที่มีปัญหานี้ | ✅ เป็นเงื่อนไขการติดตั้ง (req §7, MANUAL §1) |
| ผู้ที่เขียน `C:\Orch` ได้ = admin ของเครื่อง (รันงานในนาม SYSTEM) | สูง | ✅ เดิมจาก Phase 1: `setup.ps1` จำกัดสิทธิ์โฟลเดอร์ และเว็บสร้างหรือแก้ Job ไม่ได้ |

## 8. สิ่งที่ต้องตัดสินใจ (ก่อน GATE B)

1. ยอมรับหรือไม่ว่า **viewer เห็น log ของทุก run** (ข้อ 1) หรือจะเปลี่ยนให้เห็นเฉพาะ operator
2. **ระยะเวลาเก็บ `web_audit`** (ข้อ 4)
3. ยอมรับ **การไม่มี rate limit** หรือไม่ (ข้อ 7)
