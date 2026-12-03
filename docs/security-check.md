# Security check: Phase 2 (2A หน้าเว็บ + 2B วิดีโอและหน้าจอสด)

Level: R · ตรวจล่าสุดเมื่อ 2026-11-29 บน branch `phase2-s1-wip` (รีวิวรอบสองถึง commit `03c8786` และแก้แล้ว) · ผู้ตรวจ: Claude (ตรวจจากโค้ด, test, รีวิวหลาย model และการลองกับ ffmpeg จริง)
สถานะ: **ผ่านบางส่วน** เจ้าของระบบตัดสินใจครบแล้ว (หัวข้อ 8) ที่เหลือคือข้อที่ต้องทำบนเครื่องจริง (UAT, restore) ระบุไว้ในแต่ละข้อ

สัญลักษณ์: ✅ ผ่าน (มีหลักฐาน) · ⏳ รอตรวจ · ⚠️ ความเสี่ยงที่ต้องให้เจ้าของระบบยอมรับ

ประวัติการตรวจ:
- 2026-11-28 รอบแรก 2A (commit `d143176`)
- 2026-11-28 รีวิว diff ของ Phase 2 ทั้งหมดด้วย 4 model (pstack `interrogate`) แก้ 7 ข้อใน `a2eafb3` และข้อที่ไม่ต้องตัดสินใจเชิงนโยบายใน `02bdee4` (changelog)
- 2026-11-28 เพิ่ม 2B และหน้าเว็บที่ออกแบบใหม่ (`f924c10`)
- 2026-11-28 เจ้าของระบบตัดสินใจ 5 ข้อในหัวข้อ 8 ทำข้อ 1–2 ในโค้ดแล้ว
- 2026-11-29 รีวิวรอบสองด้วย 4 model (`a3f3bb4..03c8786`: หน้าเว็บใหม่, ffmpeg, ซ่อน output, ลบ audit) ไม่พบข้อร้ายแรง แก้ทุกข้อที่ควรแก้
  (audit ของภาพสดต่อการดูหนึ่งรอบ, จำกัดแถว `denied` ต่ออีเมล, ดึง key ครั้งแรกไม่ค้าง, index ของ `web_audit`, หน้าเว็บ และอื่น ๆ ดู changelog)
  และตัดสิทธิ์อ่านของ Users จาก `logs\` และ `backup\` เหลือเรื่องสิทธิ์อ่าน `orch.db` รอเจ้าของระบบตัดสินใจ (หัวข้อ 8 ข้อ 6)
- 2026-11-29 เจ้าของระบบเลือกยอมรับให้ Users อ่าน `orch.db` ได้ตามเดิม (หัวข้อ 8 ข้อ 6 ทาง ก) ไม่แก้โค้ด

## 1. ไม่มีความลับในโค้ด, config ใน repo หรือ log · ✅

- `git grep` หาค่าที่เป็น password/secret/token/api key ที่ใส่ไว้ตรง ๆ, ข้อความที่หน้าตาเหมือน JWT (`eyJ...`), private key
  และไฟล์ `.env`/`*.pem`/`*.key`/`*.pfx` ใน repo ที่ `f924c10`: **ไม่พบ** (ไม่รวม `tests/` ซึ่งมีแค่ RSA key ทดสอบที่สร้างตอนรัน test)
- Orch ไม่ถือความลับของ Phase 2: token ของ Tunnel อยู่ใน service ของ `cloudflared` ส่วน `ORCH_WEB_TEAM`/`ORCH_WEB_AUD`/`ORCH_FFMPEG`/`ORCH_VIDEO_DAYS` ไม่ใช่ความลับ
- `web.log` บันทึกแค่ IP, method, path (ตัด query string ออก), status, อีเมล ไม่บันทึก header, cookie หรือ JWT
- log ของตัวจับภาพ (`screen-<queue>.log`, `ffmpeg-<queue>.log`) มีแค่เลข run, ชื่อไฟล์ และ error ของ ffmpeg ไม่มีอีเมลหรือภาพ
- `/api/state` ไม่ส่ง params ของ Job เพราะอาจมี connection string (`test_15_web.test_state`)
- ✅ output ของงาน (บรรทัด `OUT` เช่นผลลัพธ์ของงาน `sql`) อาจมีความลับหรือข้อมูลลูกค้า จึง**ดูได้เฉพาะ operator** แบบเดียวกับวิดีโอและหน้าจอสด
  viewer และเว็บแบบ `--no-auth` เห็นเฉพาะบรรทัดของ Orch เอง (เริ่ม จบ สาเหตุ) และหน้าเว็บบอกว่าซ่อนอะไรไว้ (`orch.web_logs`, ตัดสินใจ 2026-11-28)
  หลักฐาน: `test_14_web_access.test_web_logs_hide_job_output_from_viewers`, `test_16_web_auth.test_job_output_only_for_operators`,
  `test_15_web.test_active_runs_and_logs` และลองในเบราว์เซอร์ว่า viewer ไม่เห็นข้อมูลลูกค้าตัวอย่าง
  ข้อควรรู้: CLI และ GUI บนเครื่องยังแสดง output ทั้งหมด (คนที่ใช้ได้คือคนที่มีสิทธิ์บนเครื่องอยู่แล้ว) และห้ามให้ Job พิมพ์ความลับเหมือนเดิม (MANUAL §10.3)

## 2. ตรวจสิทธิ์ที่ server ไม่ใช่แค่ซ่อนปุ่ม · ✅ จากโค้ดและ test HTTP จริง · ⏳ UAT

2A:
- ทุก request ผ่าน `auth.identify()` ก่อนเข้า route โหมด access ไม่มี JWT ที่ตรวจผ่าน = 401 ทั้งหน้าเว็บและ API
- ตรวจ JWT เอง (`AccessVerifier`): รับเฉพาะ `RS256`, ลายเซ็น PKCS#1 v1.5 เทียบทั้งก้อนด้วย `hmac.compare_digest`, `aud`, `iss`, `exp`/`nbf`
  (เผื่อ 60 วินาที), ต้องมี `email` ไม่เชื่อ header `Cf-Access-Authenticated-User-Email` รีวิว 4 model ไม่พบปัญหาในส่วนนี้
- ดึง key ใหม่นอก lock ไม่เกินนาทีละครั้งแม้ดึงไม่สำเร็จ ถ้า Cloudflare มีปัญหา เว็บยังใช้ key เดิมและไม่ค้าง (`test_16_web_auth.test_failed_refresh_keeps_cached_keys_and_backs_off`)
- role ตรวจใน `orch.py` (`_require_operator`) ไม่ใช่ในหน้าเว็บ ทุกการปฏิเสธบันทึก `denied` และ Job ต้องเปิด `remote_run` บนเครื่องเท่านั้น
- โหมด `--no-auth` ปฏิเสธ POST ทุกตัว และถ้าไม่ได้ตั้งค่า Access และไม่ใส่ `--no-auth` เว็บจะไม่ยอมเริ่ม (fail closed)

2B:
- หน้าจอสดและวิดีโอดูได้เฉพาะ operator ในโหมด access: `screen_watch` และ `web_video` ใน `orch.py` ตรวจ role ส่วน viewer, ไม่ล็อกอิน และ `--no-auth` ได้ 403/401
  โดยไม่เปิดการจับภาพ (`test_18_web_screen.test_refusals`, `TestVideoEndpoint.test_refusals_and_missing`)
- `/api/state` ของ viewer ไม่มี `screen` และ `videos` เลย viewer จึงไม่รู้ด้วยซ้ำว่ามีวิดีโอ (`test_operator_sees_screen_and_videos_viewer_does_not`)
- ลองในเบราว์เซอร์จริง: viewer ไม่เห็นแท็บหน้าจอสดและวิดีโอ และปุ่มรัน/ยกเลิกกดไม่ได้ (Playwright 2026-11-28)

หลักฐานรวม: test ทั้งชุด 227 ข้อผ่าน (`f924c10`) รวม `test_14`–`test_18` ผ่าน HTTP จริง
ล่าสุด 2026-11-30: test ทั้งชุด 241 ข้อผ่าน (skip 1) ที่ `a4ee02d` บน TEST-PC หลังแก้ผลรีวิวรอบสอง (schema v5)
2026-11-29 TEST-PC: ยิง request ตรงกับ Orch ที่ติดตั้งจริงโดยใช้ key ของ Access จำลอง ได้ผลตามที่ออกแบบ (ไม่มี token หรือ token ปลอม 401,
viewer 403 ทั้งวิดีโอ หน้าจอสด และสั่งรัน, operator สั่ง Job ที่ไม่เปิด Remote run ถูกปฏิเสธ)
⏳ UAT ยิง request ตรงด้วย JWT ของ viewer จาก Cloudflare จริง (req §9) ยังไม่ได้รัน (ขั้นตอนอยู่ใน MANUAL §9.3 ขั้น 10)

## 3. ตรวจ input ที่ขอบ · ✅

| ขอบ | การตรวจ |
|---|---|
| path | route แบบ `fullmatch` เท่านั้น `<id>`/`<n>` ต้องเป็นตัวเลข อย่างอื่น 404/400 |
| ชื่อ Job ใน URL | ถอดรหัส (`unquote`) ก่อนส่งให้ `orch.py` ซึ่งตรวจว่ามีอยู่จริง (ไม่มีได้ 404 จาก `NotFound`) และตรวจกฎ (ผิดกฎได้ 400) |
| ไฟล์วิดีโอ | เว็บสร้าง path เองจากตัวเลข (`videos/run-<id>-<n>.mp4`) ไม่ใช้ชื่อไฟล์จากผู้ใช้ จึงไม่มี path traversal ไฟล์ `.rec.mp4` ที่ยังไม่ได้ตัดสินจะไม่ถูกส่ง |
| ชื่อคิวของภาพสด | ต้องเป็นคิวที่มี Job หรือ helper อยู่ (ไม่อย่างนั้น 404) และชื่อไฟล์ภาพแปลงอักขระพิเศษเป็น `_` |
| Range | ช่วงเดียวเท่านั้น เกินท้ายไฟล์ได้ 416 แบบอื่นส่งทั้งไฟล์ ไฟล์เปิดก่อนส่ง header (`test_whole_file_and_ranges`) |
| `?after=` / body ของ POST | ต้องเป็นตัวเลข / `Content-Length` ไม่เกิน 4 KB |
| JWT | ไม่เกิน 8 KB, ต้องมี 3 ส่วน, JSON ต้องเป็น object, `exp`/`nbf` ต้องเป็นตัวเลข |
| `ORCH_WEB_TEAM` / `ORCH_VIDEO_DAYS` | ต้องเป็นชื่อ host / จำนวนเต็ม ≥ 1 ไม่อย่างนั้นโปรแกรมไม่เริ่ม (exit 2) |
| CSRF | POST และการขอภาพสดต้องมี `X-Orch-Request: 1` และ `Origin` (ถ้ามี) ต้องตรงกับ `Host` ไม่ตั้ง CORS header |
| DNS rebinding | `--no-auth` บน loopback รับเฉพาะ Host `127.0.0.1` / `localhost` / `[::1]` (`test_15_web.test_host_must_be_this_machine`) |
| การแสดงผล | หน้าเว็บ (ออกแบบใหม่) ใส่ข้อมูลเป็นข้อความเท่านั้น ไม่มี `innerHTML` และ inline style (ตรวจใน `test_15`/`test_18`) CSP `default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'`, `nosniff`, `no-store`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-origin` (เว็บอื่นฝังวิดีโอหรือภาพไม่ได้) |

## 4. ข้อมูลส่วนบุคคลและข้อมูลลูกค้า · ✅

2A:
- เก็บแค่อีเมล: `web_user` (operator/viewer), `web_audit` (ใคร ทำอะไร เมื่อไร) และ `web.log` (อีเมล + IP)
- อีเมลของ operator **ไม่อยู่ใน run data** แล้ว (`queued from web`, `cancelled by web`) เพราะ viewer อ่าน run data ได้ อีเมลอยู่ใน `web_audit` ที่เดียว
- ดูรายชื่อและ audit ได้เฉพาะบนเครื่อง (CLI/GUI) หน้าเว็บแสดงแค่อีเมลของคนที่ล็อกอินอยู่

2B (วิดีโอและภาพสดอาจมีข้อมูลลูกค้าหรือรหัสผ่านบนจอ, req §5 ข้อ 6):
- อัดเฉพาะคิวที่ติดตั้งตัวจับภาพไว้ และ**เก็บเฉพาะงานที่จบเป็น Failed/Dead** งานอื่นลบทันทีหลังจบ (`test_17_screen.TestScreenRecorder.test_keeps_only_failed_and_dead`)
- ลบเองเมื่อครบ `ORCH_VIDEO_DAYS` (ค่าเริ่มต้น 7 วัน) หรือเมื่อ run ถูก prune ไฟล์ที่ยังไม่ได้ตัดสินก็ลบเมื่อครบอายุเช่นกัน
- ภาพสดมีเฉพาะตอนที่มี operator ดูอยู่และงานกำลังรัน ไฟล์ภาพถูกลบเมื่อหยุดดู งานจบ หรือ helper หยุด
- **สิทธิ์ไฟล์:** `setup.ps1` ตั้งให้ `videos\`, `screen\`, `logs\` (มีอีเมลใน `web.log`) และ `backup\` (สำเนา `orch.db`) อ่านได้เฉพาะ
  SYSTEM, Administrators และ user ของ robot (`test_11_install.test_private_acl_for_videos_and_screen`)
  ส่วนที่เหลือของโฟลเดอร์ Orch ผู้ใช้ทั่วไปยังอ่านได้ตามเดิม รวมถึง `orch.db` ซึ่งมี output ของงานและอีเมลใน `web_audit` (เจ้าของระบบยอมรับ หัวข้อ 8 ข้อ 6)
- **audit:** ทุกการดูภาพสดมีแถว `screen` หนึ่งแถวต่อการดูหนึ่งรอบของแต่ละคน (รวม operator คนที่สองที่เข้ามาดูพร้อมกัน,
  `test_each_operator_watching_is_audited` และคนที่ดูต่อเนื่องไม่ได้แถวใหม่ทุก 30 วินาที, `test_operator_extends_and_audits_once_per_viewing`)
  และวิดีโอมีแถว `video` ครั้งแรกที่แต่ละอีเมลเปิดแต่ละไฟล์ เว็บโหลดวิดีโอเมื่อกดเล่นเท่านั้น
- ไม่ส่งไฟล์ออกนอกเครื่องนอกจากตอนที่ operator เปิดดูผ่าน Tunnel และ `tools/backup_db.py` ไม่ backup `videos\`
- ✅ **ระยะเวลาเก็บ `web_audit`:** 1 ปีเป็นค่าเริ่มต้น (`ORCH_AUDIT_DAYS`, ตัดสินใจ 2026-11-28) เว็บลบแถวที่เก่ากว่านั้นตอนเริ่มและทุกชั่วโมง
  และ `orch.py prune` ก็ลบด้วย ถ้าองค์กรมีนโยบาย PDPA ที่กำหนดระยะเวลาอื่น ให้ตั้ง `setx /M ORCH_AUDIT_DAYS <วัน>` แล้วรีสตาร์ท `Orch Web`
  (`test_14_web_access.test_web_audit_retention`, `test_audit_days_setting`, `test_prune_verb_prunes_runs_and_audit`) ส่วน `web.log` หมุนเวียนที่ 5 MB × 5 ไฟล์
- ✅ ระยะเก็บวิดีโอ 7 วัน ยอมรับตามคำแนะนำ (2026-11-28) ลดได้ด้วย `ORCH_VIDEO_DAYS` ถ้าหน้าจอของ robot มีข้อมูลอ่อนไหวมาก
- หมายเหตุ: IP ใน `web.log` จะเป็น `127.0.0.1` เสมอเมื่อเข้าผ่าน Tunnel (Orch ไม่อ่าน header IP ของ Cloudflare เพราะปลอมได้ถ้าไม่ผ่าน Tunnel)
  IP จริงดูได้ใน log ของ Cloudflare Access

## 5. Dependencies · ✅ · ⏳ เวอร์ชันของ ffmpeg บนเครื่องจริง

- ฝั่ง Python ใช้ stdlib เท่านั้น ไม่มี package เพิ่ม (`pyodbc` เดิมใช้เฉพาะงาน `sql`) Python ที่ใช้ต้องเป็นรุ่นที่ยังได้รับ security update (เครื่อง dev: 3.12.10)
- โปรแกรมภายนอกแบบ optional:
  - `cloudflared`: อัปเดตผ่าน Cloudflare
  - `ffmpeg`: ผู้ติดตั้งลงเอง (เช่น `winget install Gyan.FFmpeg`) และ**ต้องอัปเดตเอง** Orch ไม่ได้แจกเพราะ build ทั่วไปเป็น GPL ส่วน Orch เป็น Apache-2.0
    ลองแล้วกับ ffmpeg 9.1 (Gyan full build, 2026-11-28) ffmpeg อ่านแค่หน้าจอและเขียนไฟล์ ไม่เปิด port และไม่รับ input จากเว็บ
    (คำสั่งสร้างจากค่าคงที่ใน `orch.py` และเลข run เท่านั้น)
- ✅ 2026-11-29 TEST-PC ติดตั้งผ่าน `setup-ui.bat -Screen` ด้วย ffmpeg 9.1 (Gyan full build) เครื่องจริงแต่ละองค์กรบันทึกเวอร์ชันใน runbook หัวข้อ 2

## 6. Backup และ restore · ✅

- มี `tools/backup_db.py` (online backup ของ SQLite) และขั้นตอนใน MANUAL §10.6 และ `docs/runbook.md` §6
- ✅ 2026-11-29 TEST-PC backup DB จริงก่อน migrate (schema 2 → 5) และซ้อม restore กับสำเนาแล้ว (runbook หัวข้อ 6)
  ระหว่างซ้อมพบว่าขั้นตอน restore เดิมไม่หยุดหน้าเว็บและตัวจับภาพ และซ่อน error ตอนย้ายไฟล์ แก้ใน MANUAL §10.6.5 แล้ว
- ✅ 2026-11-29 TEST-PC restore จริงตาม MANUAL §10.6.5 ที่แก้แล้ว ข้อมูลครบและระบบกลับมาทำงาน (runbook หัวข้อ 6)
- วิดีโอไม่ถูก backup โดยตั้งใจ (ข้อมูลชั่วคราวที่อาจมีข้อมูลลูกค้า) ถ้าเครื่องเสีย วิดีโอหายไปด้วย

## 7. ความเสี่ยงอื่นที่พบระหว่างตรวจ

| ความเสี่ยง | ระดับ | สถานะ |
|---|---|---|
| ไม่มี rate limit: คนที่ผ่าน Access ยิง request ถี่ ๆ ได้ (`ThreadingHTTPServer` เปิด thread ต่อ request) | ต่ำ | ลดลงแล้ว: การปฏิเสธแบบเดียวกันบันทึก audit ได้ไม่เกินหนึ่งแถวต่อนาที อีเมลหนึ่งได้แถว `denied` ไม่เกิน 10 แถวต่อนาทีไม่ว่าเป้าหมายจะเป็นอะไร เป้าหมายตัดเหลือ 200 ตัวอักษร และตรวจสิทธิ์ด้วยการอ่านก่อน viewer จึงทำให้ `web_audit` โตไม่หยุดหรือแย่ง write lock ไม่ได้ (`test_repeated_denials_are_audited_once_a_minute`, `test_denials_with_new_targets_are_capped_per_email`) ถ้า Cloudflare ดึง key ไม่ได้ request ได้ 503 ทันทีโดยไม่รอกันใน lock (`test_first_fetch_does_not_hold_the_lock`) ✅ ส่วนที่เหลือยอมรับ (2026-11-28) ถ้าต้องการกันเพิ่ม ให้ตั้ง rate limiting rule ใน Cloudflare |
| โปรแกรมอื่นบนเครื่องต่อ `127.0.0.1:8765` ได้โดยไม่ผ่าน Tunnel | ต่ำ | ✅ ยังต้องมี JWT ที่ลงลายเซ็นโดย Cloudflare |
| ตั้ง Access ผิดแล้วเว็บเปิดโล่ง | กลาง | ✅ เว็บปฏิเสธทุก request ที่ไม่มี JWT และ MANUAL §9.3 ขั้น 10 + runbook §3 ให้ทดสอบด้วย Incognito / ตรวจว่าได้ 401 |
| ffmpeg ค้างหรือรันต่อหลัง helper ตาย แล้วอัดจนดิสก์เต็ม | กลาง | ✅ ffmpeg อยู่ใน Job Object แบบ kill-on-close ถ้าใส่ไม่ได้จะไม่รัน ffmpeg เลย (`test_ffmpeg_outside_a_job_object_is_killed`) วิดีโอจำกัดความยาวด้วย `-t` และหยุดเมื่อดิสก์ว่างต่ำกว่า 2,000 MB ระหว่างอัด (`test_low_disk_while_recording_stops_and_keeps_what_was_recorded`) |
| มีคนเปิดภาพสดค้างไว้แล้วลืม | ต่ำ | ✅ ภาพสดหยุดภายใน 30 วินาทีหลังคำขอสุดท้าย หน้าเว็บหยุดขอเมื่อซ่อนแท็บ และหยุดทันทีเมื่องานจบ (`test_off_when_nobody_watches_any_more`) |
| เว็บรันในนาม SYSTEM ซึ่งเห็นได้จากอินเทอร์เน็ตผ่าน Tunnel | กลาง | ✅ รับทราบ (2026-11-28) เป็นการตัดสินใจของ 2A อยู่หลัง Cloudflare Access และตรวจ JWT ทุก request ถ้าเว็บมีช่องโหว่ ผลกระทบคือระดับ SYSTEM การแยกเป็นบัญชีสิทธิ์ต่ำลดความเสี่ยงได้ไม่มาก เพราะบัญชีนั้นต้องเขียน `C:\Orch` ซึ่งเท่ากับ admin อยู่แล้ว ให้พิจารณาใหม่ถ้าจะเปิดเว็บให้คนกลุ่มใหญ่ขึ้น |
| security software sandbox Python (Comodo) ทำให้ระบบทำงานผิดแบบเงียบ | สูงบนเครื่องที่มีปัญหานี้ | ✅ เป็นเงื่อนไขการติดตั้ง (req §7, MANUAL §1) |
| ผู้ที่เขียน `C:\Orch` ได้ = admin ของเครื่อง (รันงานในนาม SYSTEM) | สูง | ✅ เดิมจาก Phase 1: `setup.ps1` จำกัดสิทธิ์โฟลเดอร์ และเว็บสร้างหรือแก้ Job ไม่ได้ user ของ robot (engine แบบ logon) อยู่ในกลุ่มนี้ด้วย |
| หน้าจอดำเมื่อตัดหรือย่อ Remote Desktop | ต่ำ (ไม่ใช่ความปลอดภัย) | ข้อจำกัดที่รู้ (MANUAL §9.4) |

## 8. การตัดสินใจของเจ้าของระบบ (2026-11-28, ข้อ 6 เพิ่ม 2026-11-29)

ผู้ใช้ให้ทำตามคำแนะนำทั้ง 5 ข้อ (changelog 2026-11-28) และข้อ 6 (changelog 2026-11-29):

| # | เรื่อง | ตัดสินใจ | ทำแล้วที่ |
|---|---|---|---|
| 1 | viewer เห็น log ของทุก run | ซ่อน output ของงาน (`OUT`) จาก viewer และ `--no-auth` แต่ยังให้เห็นบรรทัดของ Orch | `orch.web_logs` (หัวข้อ 1) |
| 2 | ระยะเวลาเก็บ `web_audit` | 1 ปี ตั้งได้ด้วย `ORCH_AUDIT_DAYS` | `orch.prune_web_audit`, เว็บลบทุกชั่วโมง, `orch.py prune` (หัวข้อ 4) |
| 3 | rate limit ส่วนที่เหลือ | ยอมรับ ถ้าต้องการเพิ่ม ให้ตั้งที่ Cloudflare | ไม่ต้องแก้โค้ด (หัวข้อ 7) |
| 4 | ระยะเก็บวิดีโอ | 7 วัน (ค่าเริ่มต้นเดิม) | ไม่ต้องแก้โค้ด (หัวข้อ 4) |
| 5 | เว็บรันในนาม SYSTEM | รับทราบ | ไม่ต้องแก้โค้ด (หัวข้อ 7) |
| 6 | `orch.db` (และ `-wal`/`-shm`) อ่านได้โดย Users ทุกคนบนเครื่อง ทั้งที่เว็บซ่อน output ของงานจาก viewer (รีวิวรอบสอง 2026-11-29) | **ยอมรับ (ทาง ก, 2026-11-29)** เพราะเป็นแบบนี้มาตั้งแต่ Phase 1 (Phase 2 เพิ่มแค่อีเมลใน `web_audit`), คนที่ login เข้าเครื่องได้เป็นฝ่าย IT หรือทีมที่ดูแลงาน ไม่ใช่ viewer ที่เข้าผ่าน Cloudflare, admin อ่านได้อยู่ดีไม่ว่าเลือกทางไหน และทางอื่นต้องลอง Phase 1 บนเครื่องจริงใหม่หรือเปลี่ยน SPEC §2 · ควรทบทวนใหม่ถ้าเครื่องมีคนนอกทีม login ได้ หรือ Job เก็บรหัสผ่านใน params แทน `env:` (ตอนนั้นใช้ทาง ข: ให้ Users อ่านได้แค่ไฟล์โปรแกรม) | ไม่แก้โค้ด · `logs\` และ `backup\` ตัดสิทธิ์แล้ว (ตั้งสิทธิ์ที่ `orch.db` อย่างเดียวไม่พอ เพราะ SQLite สร้าง `-wal`/`-shm` ใหม่ซึ่งสืบทอดสิทธิ์จากโฟลเดอร์) · runbook หัวข้อ 9 ตรวจรายชื่อคนที่ login ได้ทุกเดือน · MANUAL §10.3 |

ที่ยังเหลือก่อน GATE B คือข้อที่ต้องทำบนเครื่องจริง: UAT กับ Cloudflare (หัวข้อ 2), ลอง restore (หัวข้อ 6) และบันทึกเวอร์ชันของ ffmpeg (หัวข้อ 5)
