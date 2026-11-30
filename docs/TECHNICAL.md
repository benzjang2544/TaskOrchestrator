# Orch — เอกสารทางเทคนิค (Technical Documentation)

เอกสารนี้อธิบายการออกแบบและการทำงานภายในของ Orch Phase 1 สำหรับผู้ดูแลระบบและนักพัฒนาที่จะแก้ไขหรือต่อยอดโปรแกรม
ถ้าต้องการวิธีใช้งานและการตั้งค่า ดู [MANUAL.md](MANUAL.md) ส่วนข้อกำหนดต้นฉบับอยู่ที่ [SPEC.md](../SPEC.md)

---

## สารบัญ

1. [ภาพรวม](#1-ภาพรวม)
2. [สถาปัตยกรรม](#2-สถาปัตยกรรม)
3. [โครงสร้างไฟล์และโค้ด](#3-โครงสร้างไฟล์และโค้ด)
4. [Data model](#4-data-model)
5. [วงจรชีวิตของ run](#5-วงจรชีวิตของ-run)
6. [คิว: enqueue, dedup, claim](#6-คิว-enqueue-dedup-claim)
7. [Engine](#7-engine)
8. [Executor: การรันโปรเซสลูก](#8-executor-การรันโปรเซสลูก)
9. [Finalize, retry และ dependency chain](#9-finalize-retry-และ-dependency-chain)
10. [Scheduler](#10-scheduler)
11. [งานชนิด sql และ http (`_exec`)](#11-งานชนิด-sql-และ-http-_exec)
12. [SQLite และ concurrency](#12-sqlite-และ-concurrency)
13. [ความปลอดภัยและความลับ](#13-ความปลอดภัยและความลับ)
14. [GUI](#14-gui)
15. [การลงทะเบียนกับ Task Scheduler](#15-การลงทะเบียนกับ-task-scheduler)
16. [ค่าคงที่และ exit code](#16-ค่าคงที่และ-exit-code)
17. [การทดสอบ](#17-การทดสอบ)
18. [ส่วนที่เพิ่มหรือตีความจาก SPEC](#18-ส่วนที่เพิ่มหรือตีความจาก-spec)
19. [ข้อจำกัดที่รู้](#19-ข้อจำกัดที่รู้)

---

## 1. ภาพรวม

Orch เป็นตัวตั้งเวลารันงานแทน Windows Task Scheduler โดยมีหลักการสำคัญดังนี้

| หลักการ | รายละเอียด |
|---|---|
| Serial queue | งานในคิวเดียวกันรันทีละงานเสมอ คิวต่างกันรันขนานกันได้ (คนละ engine คนละโปรเซส) |
| Stdlib only | Python 3.10+ (แนะนำ 3.12 แบบ all users) ใช้เฉพาะ standard library (`pyodbc` จำเป็นเฉพาะ `sql` ที่ไม่ใช่ sqlite) |
| ฐานข้อมูลเดียว | SQLite โหมด WAL ไฟล์เดียว (`orch.db`) ใช้ร่วมกันระหว่าง CLI, GUI และ engine ทุกตัว |
| ทุกงานเป็นโปรเซสลูก | ทำให้ timeout, cancel และ kill ใช้กลไกเดียวกันทุกชนิดงาน |
| ไม่มี service ของตัวเอง | ใช้ Task Scheduler เป็นแค่ตัวเปิด engine ตอน boot หรือตอน logon |

## 2. สถาปัตยกรรม

```
 ┌──────────────┐   ┌──────────────┐        ┌─────────────────────────────────────────┐
 │ CLI orch.py  │   │ orch_gui.py  │        │ engine (1 โปรเซสต่อ 1 queue)            │
 │ create/run/  │   │ tkinter,     │        │                                         │
 │ end/pause... │   │ refresh 2 s  │        │  main thread = worker loop              │
 └──────┬───────┘   └──────┬───────┘        │    claim_next → run_job → finalize      │
        │ เขียน/อ่าน        │ เขียน/อ่าน       │                                         │
        ▼                  ▼                │  scheduler thread (ทุก 1 วินาที)          │
 ┌─────────────────────────────────────┐    │    scheduler_tick, lock heartbeat (5 s), │
 │           orch.db (SQLite WAL)      │◄──►│    prune (ทุกชั่วโมง)                     │
 │ job_def, schedule, job_run, run_log │    │                                         │
 │ queue_state, engine_lock            │    │  reader thread ต่อ 1 งาน (ไม่แตะ DB)      │
 └─────────────────────────────────────┘    └───────────────┬─────────────────────────┘
                                                            │ Popen (process group ใหม่,
                                                            │ Windows Job Object)
                                                            ▼
                                            ┌─────────────────────────────────────────┐
                                            │ child: cmd / powershell / python /      │
                                            │ orch.py _exec sql|http                   │
                                            └─────────────────────────────────────────┘
```

- **CLI และ GUI ไม่ได้สั่ง engine โดยตรง** ทุกอย่างสื่อสารผ่านตารางใน DB เช่น การสั่ง Run now คือการเพิ่มแถว `Pending` ใน `job_run`
  ส่วนการ cancel คือการตั้ง `cancel_requested=1` แล้ว engine จะอ่านค่าเองภายใน 2 วินาที
- engine หนึ่งตัวดูแลคิวเดียวเท่านั้น ถ้ามีหลายคิวต้องเปิดหลาย engine และ `engine_lock` จะป้องกันไม่ให้คิวเดียวมีสอง engine

## 3. โครงสร้างไฟล์และโค้ด

| ไฟล์ | เนื้อหา |
|---|---|
| `orch.py` | core ทั้งหมด: DB, schedule, jobs, runs, executor, engine, `_exec`, install-startup และ CLI |
| `orch_gui.py` | GUI (tkinter) เรียกฟังก์ชันใน `orch.py` เท่านั้น ไม่มี business logic ของตัวเอง |
| `orch_web.py` | เว็บ (`http.server`, Phase 2) เรียกฟังก์ชันใน `orch.py` เท่านั้น `orch.py web` import แบบ lazy |
| `tools/backup_db.py` | สคริปต์ backup `orch.db` (ใช้เป็นงานชนิด `python` ใน Orch ไม่ได้ import `orch.py`) |
| `tests/` | ชุดทดสอบ `unittest` (`helpers.py` + `test_01` ถึง `test_18`) |
| `*.bat` | ตัวเปิดโปรแกรมสำหรับผู้ใช้ (ASCII + CRLF) |
| `setup.ps1` / `uninstall.ps1` | ตัวติดตั้งและตัวถอนการติดตั้ง (UTF-8 **with BOM** + CRLF เพราะ PowerShell 5.1 อ่านไฟล์ที่ไม่มี BOM เป็น ANSI ทำให้ข้อความภาษาไทยเพี้ยน) |
| `logs/engine-<queue>.log` | log ของ engine (สร้างข้างไฟล์ DB) |
| `logs/screen-<queue>.log` | log ของ screen helper (Phase 2B) |
| `logs/ffmpeg-<queue>.log` | stderr ของ ffmpeg ที่ helper เปิด (`-loglevel error` จึงมีเฉพาะ error) |
| `videos/run-<id>-<n>.mp4` | วิดีโอของ run ที่จบเป็น Failed/Dead (สร้างข้างไฟล์ DB) ส่วน `run-<id>-<n>.rec.mp4` คือไฟล์ที่กำลังอัดหรือยังไม่ได้ตัดสิน |
| `screen/<queue>.jpg` | ภาพสดของคิว (F5) มีเฉพาะตอนที่มีคนดูและคิวมีงานรัน และถูกเขียนทับทุกเฟรม |

`orch.py` เรียงเป็นส่วน ๆ ตามลำดับนี้

| ส่วน | ฟังก์ชัน/คลาสหลัก |
|---|---|
| Time helpers | `now_dt`, `now_str`, `fmt_ts`, `parse_ts`, `add_seconds` |
| Schedules | `CronExpr`, `parse_every`, `validate_schedule`, `next_fire`, `initial_next_run`, `parse_schedule_line`, `format_schedule` |
| Database | `SCHEMA`, `SCHEMA_VERSION`, `db_path`, `connect`, `tx`, `init_db` (สร้างตารางและ migrate), `_Cursor`, `_Connection` |
| Job definitions | `validate_params`, `parse_expect`, `create_job`, `update_job`, `set_enabled`, `_reanchor_schedules`, `delete_job`, `get_job`, `list_jobs` |
| Runs | `_enqueue`, `enqueue`, `claim_next`, `set_paused`, `is_paused`, `cancel_run`, `list_runs`, `get_run`, `get_logs`, `add_log` |
| Executor | `build_command`, `default_encoding`, `execute_process`, `_supervise`, `_reader`, `_flush_logs`, `kill_tree`, `WinJob`, `pid_alive` |
| Lifecycle | `run_job`, `finalize`, `requeue`, `process_one` |
| Scheduler | `scheduler_tick`, `_fire_schedule`, `fire_startup`, `prune`, `SchedulerThread` |
| Engine | `acquire_lock`, `heartbeat_lock`, `release_lock`, `request_engine_stop`, `engine_stop_requested`, `engine_states`, `recover`, `setup_engine_logging`, `run_engine` |
| Screen helper (Phase 2B) | `find_ffmpeg`, `session_id`, `check_screen_session`, `acquire_screen_helper`, `heartbeat_screen_helper`, `release_screen_helper`, `screen_helper_states`, `videos_dir`, `video_days`, `video_files`, `video_command`, `video_seconds`, `settle_videos`, `expire_videos`, `_Ffmpeg`, `ScreenRecorder`, `screen_dir`, `live_image_path`, `live_command`, `screen_watch`, `kept_videos`, `web_video`, `LiveView`, `run_screen_helper` |
| `_exec` | `exec_main`, `exec_sql`, `exec_http`, `resolve_secret`, `split_sqlite_statements`, `redact_url` |
| install-startup | `build_startup_script`, `engine_executable`, `startup_task_name`, `cmd_install_startup` |
| CLI | `build_parser`, `cmd_*`, `main` |

ข้อผิดพลาดที่เกิดจาก input ของผู้ใช้ทั้งหมดจะ raise เป็น `OrchError` แล้ว CLI แปลงเป็นข้อความ `error: ...` พร้อม exit code 2
ส่วน GUI แสดงเป็น messagebox

## 4. Data model

schema อยู่ในตัวแปร `SCHEMA` และถูกสร้างอัตโนมัติเมื่อ `connect()` พบว่า `PRAGMA user_version` น้อยกว่า `SCHEMA_VERSION` (ปัจจุบันคือ 5)

`init_db` ทำงานใน transaction เดียว: สร้างตารางที่ยังไม่มี (`IF NOT EXISTS`) แล้ว migrate ทีละขั้นแบบตรวจก่อนทำ จึงเรียกซ้ำได้
และปลอดภัยถ้าหลายโปรเซสเปิด DB เก่าพร้อมกัน
- v1 → v2: `ALTER TABLE engine_lock ADD COLUMN stop_requested` (ตรวจด้วย `PRAGMA table_info` ก่อน)
- v2 → v3 (Phase 2): `ALTER TABLE job_def ADD COLUMN remote_run` และสร้างตาราง `web_user`, `web_audit`
- v3 → v4 (Phase 2B): สร้างตาราง `screen_helper` (`queue`, `host`, `pid`, `heartbeat`, `watch_until`) แถวละหนึ่ง helper ต่อคิว ไม่แก้ตารางเดิม
- v4 → v5 (หลังรีวิวรอบสอง 2026-11-29): สร้างตาราง `screen_watcher` (`queue`, `email`, `until`) ซึ่งเก็บว่า operator แต่ละคนกำลังดูภาพสดของคิวไหนถึงเมื่อไร
  และ index `ix_web_audit_who (email, action, ts)` กับ `ix_web_audit_ts (ts)` เพราะ `web_audit` เก็บนาน 1 ปีและถูกค้นทุกครั้งที่ปฏิเสธ ดูภาพสด หรือดูวิดีโอ
  ไม่แก้ตารางเดิม `orch.py` รุ่นก่อนจึงยังเปิด DB v5 ได้

engine รุ่นเก่า (v1) ยังใช้ DB v2 ได้ เพราะ `acquire_lock` ระบุชื่อคอลัมน์ และคอลัมน์ใหม่มีค่าเริ่มต้นเป็น 0
ในทำนองเดียวกัน `orch.py` รุ่นก่อน Phase 2 ยังเปิด DB v3 ได้ (มอง `remote_run` และตารางใหม่ข้ามไป) และรุ่นก่อน 2B ก็เปิด DB v4 ได้ (มอง `screen_helper` ข้ามไป) จึงย้อนโค้ดกลับได้โดยไม่ต้อง restore DB

### `job_def` — นิยามงาน

| คอลัมน์ | ค่าเริ่มต้น | ความหมาย |
|---|---|---|
| `id` | auto | PK |
| `name` | — | ชื่องาน (unique) chain อ้างถึงกันด้วยชื่อ จึงเปลี่ยนชื่อไม่ได้ |
| `job_type` | — | `command` / `powershell` / `python` / `sql` / `http` |
| `params` | `{}` | JSON ของ params ตามชนิดงาน |
| `queue` | `default` | คิวที่งานนี้อยู่ |
| `priority` | 5 | ค่ามากรันก่อน |
| `timeout_sec` | 3600 | 0 = ไม่จำกัด |
| `max_retry` | 0 | จำนวนครั้งที่ retry ได้ |
| `retry_delay_sec` | 60 | เวลารอก่อน retry ครั้งแรก |
| `retry_backoff` | 2.0 | ตัวคูณเวลารอของ retry ครั้งถัดไป |
| `dedup_policy` | `skip` | `allow` / `skip` / `coalesce` |
| `missed_policy` | `run_once` | `skip` / `run_once` / `run_all` |
| `after_job` | NULL | ชื่องานที่ต้องจบก่อน (chain) |
| `after_on` | `success` | `success` / `failure` / `always` |
| `enabled` | 1 | 0 = ปิด |
| `description`, `created_at` | | คำอธิบาย และเวลาสร้าง |
| `remote_run` | 0 | 1 = operator สั่งรันงานนี้จากเว็บได้ (schema v3) เปิดได้จาก GUI/CLI บนเครื่องเท่านั้น |

### `schedule` — ตารางเวลา (หลายแถวต่อ job, `ON DELETE CASCADE`)
`kind` (`cron`/`every`/`at`/`startup`), `expr`, `next_run_at`, `last_fire_at`, `enabled`

### `job_run` — แต่ละรอบการรัน (ไม่มี FK ไปที่ `job_def` เพื่อเก็บประวัติไว้ได้แม้ลบงานแล้ว)

| คอลัมน์ | ความหมาย |
|---|---|
| `job_id`, `job_name`, `queue`, `priority` | สำเนาข้อมูลจาก `job_def` ณ เวลาที่เข้าคิว |
| `status` | ดู[หัวข้อ 5](#5-วงจรชีวิตของ-run) |
| `trigger` | `manual`, `web`, `cron`, `every`, `at`, `startup`, `retry`, `after:<JOB>#<RUN_ID>` (`manual`, `web`, `retry` ข้าม dedup) |
| `attempt`, `retry_of` | ครั้งที่ของการลอง และ run ก่อนหน้าที่ retry มา |
| `scheduled_at` | เวลาที่ควรรัน (retry ใช้ค่าเดิมของรอบแรก) |
| `not_before` | ห้ามหยิบก่อนเวลานี้ (ใช้กับ retry) |
| `started_at`, `finished_at`, `heartbeat` | เวลาเริ่ม เวลาจบ และสัญญาณชีพล่าสุด (อัปเดตทุก 5 วินาที) |
| `pid`, `exit_code`, `error` | pid ของโปรเซสลูก, exit code และข้อความ error |
| `cancel_requested` | 1 = ผู้ใช้สั่ง cancel ระหว่างรัน |

index: `(queue, status, priority, scheduled_at, id)` สำหรับการหยิบงาน และ `(job_id, status)` สำหรับ dedup

### ตารางอื่น
- `run_log(id, run_id, ts, level, message)` index `(run_id, id)` โดย `level` เป็น `INFO` / `WARN` / `OUT` (output ของงาน)
- `queue_state(name, paused)` เก็บสถานะ pause ของแต่ละคิว
- `engine_lock(queue, host, pid, heartbeat, stop_requested)` เก็บ engine ที่ถือคิวอยู่ ส่วน `stop_requested=1` คือมีคำขอให้ engine ตัวนั้นหยุด
  (`acquire_lock` ใช้ `INSERT OR REPLACE` engine ตัวใหม่จึงเริ่มด้วย 0 เสมอ)
- `web_user(email, role)` บทบาทของผู้ใช้เว็บ (`operator` / `viewer`) อีเมลเก็บเป็นตัวพิมพ์เล็ก อีเมลที่ไม่มีในตารางนับเป็น `viewer`
- `web_audit(id, ts, email, action, target, result)` บันทึกทุกคำสั่งจากเว็บ `action` เป็น `run` / `cancel` / `denied`
  (คำสั่งที่ถูกปฏิเสธก็บันทึกด้วย) `prune` ไม่ลบตารางนี้

เวลาทั้งหมดเก็บเป็นข้อความ `YYYY-MM-DD HH:MM:SS` ตามเวลาท้องถิ่นแบบไม่มี timezone จึงเปรียบเทียบใน SQL แบบ string ได้โดยตรง

## 5. วงจรชีวิตของ run

```
            enqueue (dedup: skip)
   ┌──────────────────────────────► Skipped
   │
 (สร้าง) ──► Pending ──claim_next──► Running ──exit 0──────────────► Succeeded ──► trigger chain (success/always)
              │  ▲                   │
   cancel ────┤  │ graceful shutdown │──cancel_requested───────────► Cancelled
   (Pending)  ▼  └───────────────────┤
          Cancelled                  │──ล้มเหลว, attempt <= max_retry ─► Failed ──► สร้าง run ใหม่ (Pending, retry)
                                     │──ล้มเหลว, หมดสิทธิ์ retry ─────► Dead ─────► trigger chain (failure/always)
                                     └──job ถูก disable (trigger ≠ manual) ─► Skipped
```

"ล้มเหลว" ในที่นี้หมายถึง exit code ≠ 0, timeout, เริ่มโปรเซสไม่ได้, config error, `engine lost` (การกู้คืน) และ `engine error`
ถ้านิยามงานถูกลบไปแล้ว run จะจบเป็น `Dead` ทันทีด้วยข้อความ `definition deleted`

## 6. คิว: enqueue, dedup, claim

### `_enqueue(con, job, trigger, ...)` (ผู้เรียกต้องถือ transaction อยู่แล้ว)
- trigger `manual` และ `retry` ข้าม dedup เสมอ
- `skip`: ถ้ามีงานเดียวกันเป็น `Pending` อยู่ จะเพิ่มแถว `Skipped` พร้อม error `dedup(skip): มีงานรออยู่แล้ว #<id>` เพื่อให้เห็นในประวัติ
- `coalesce`: เพิ่มแถวใหม่แล้วตั้งแถว `Pending` เดิมทั้งหมดเป็น `Skipped` พร้อม error `coalesced by #<newid>`
- dedup ดูเฉพาะสถานะ `Pending` เท่านั้น งานที่กำลัง `Running` ไม่นับ

### `claim_next(con, queue)`
1. pre-check ด้วย SELECT ธรรมดา (ถ้าคิว pause อยู่หรือไม่มีงานให้หยิบ จะไม่ต้องขอ write lock)
2. `BEGIN IMMEDIATE` แล้วตรวจ pause และเลือกงานซ้ำอีกรอบ:
   ```sql
   SELECT * FROM job_run
   WHERE queue=? AND status='Pending' AND (not_before IS NULL OR not_before <= now)
   ORDER BY priority DESC, scheduled_at ASC, id ASC LIMIT 1
   ```
3. เปลี่ยนเป็น `Running` และตั้ง `started_at` กับ `heartbeat`

เพราะ retry ใช้ `not_before` งานอื่นจึงแซงงานที่รอ retry ได้ คิวจึงไม่ติด

### Cancel (`cancel_run`)
`Pending` → `Cancelled` ทันที; `Running` → ตั้ง `cancel_requested=1` แล้ว monitor loop ของ engine จะเห็นภายใน 2 วินาทีและ kill process tree

### สั่งงานจากเว็บ (`web_enqueue`, `web_cancel`)
ทั้งสองตัวตรวจกฎและเขียน `web_audit` ใน transaction เดียวกัน คำสั่งที่ถูกปฏิเสธจะบันทึก `denied` แล้ว raise `OrchError`
- ทุกฟังก์ชันของเว็บ (`web_enqueue`, `web_cancel`, `screen_watch`, `web_video`) เริ่มด้วย `_require_operator` ซึ่งตรวจ role ด้วยการ**อ่าน**ก่อน
  ถ้าไม่ใช่ operator จะ raise `PermissionDenied` และบันทึก `denied` แต่ไม่เขียนซ้ำถ้า (1) มีการปฏิเสธแบบเดียวกัน (อีเมล + เป้าหมาย + ข้อความเดียวกัน)
  ภายใน `DENIED_AUDIT_EVERY` = 60 วินาทีแล้ว หรือ (2) อีเมลนี้มีแถว `denied` ครบ `DENIED_AUDIT_MAX` = 10 แถวในช่วงนั้นแล้ว ไม่ว่าเป้าหมายจะเป็นอะไร
  ข้อ 2 เพิ่มหลังรีวิวรอบสอง (2026-11-29) เพราะ script ที่เปลี่ยนชื่อ Job หรือเลข run ทุกครั้งผ่านข้อ 1 ได้ เป้าหมายทุกแถวตัดเหลือ `AUDIT_TARGET_MAX` = 200 ตัวอักษร
  viewer ที่ยิง request ถี่ๆ จึงไม่ทำให้ `web_audit` โตไม่หยุด และไม่ได้ write lock ของ DB ทุก request
- error ที่มี type: `NotFound` (ไม่มี job/run/ไฟล์) และ `PermissionDenied` เป็น subclass ของ `OrchError` (CLI ยัง exit 2 เหมือนเดิม)
  เว็บแปลงเป็น 404 / 403 ตาม type ส่วน `OrchError` อื่นเป็น 400 ไม่ได้ดูจากข้อความ ชื่อ job ที่มีคำว่า "not found" จึงไม่ทำให้ได้ 404 ผิด
- `web_enqueue(con, name, email)`: ต้องเป็น `operator` และงานต้อง `remote_run=1` และ `enabled=1` จากนั้นเข้าคิวด้วย trigger `web` (ข้าม dedup)
- `web_cancel(con, run_id, email)`: ต้องเป็น `operator` ยกเลิกได้ทุกงานโดยไม่ดู `remote_run` เพราะการยกเลิกไม่ได้สั่งรันอะไรใหม่
  โดย `error` ของ run จะเป็น `cancelled by web`
- อีเมลของคนสั่งอยู่ใน `web_audit` เท่านั้น ส่วน run data (`run_log` = `queued from web`, `job_run.error` = `cancelled by web`) ไม่มีอีเมล
  เพราะ viewer และเว็บแบบ `--no-auth` อ่าน run data ได้ (แก้หลังรีวิว Phase 2 เมื่อ 2026-11-28 เดิมเขียนอีเมลลงไปด้วย)

## 7. Engine

`run_engine(queue, poll)` ทำงานตามลำดับนี้

1. `setup_engine_logging` เขียน log ลง stdout (ถ้ามี console) และ `logs/engine-<queue>.log` (RotatingFileHandler ขนาด 5 MB เก็บ 5 ไฟล์)
2. **`acquire_lock`** ภายใน `BEGIN IMMEDIATE` อ่าน `engine_lock` ถ้ามี engine อื่นที่ heartbeat สดกว่า 30 วินาที จะออกด้วย exit code 3
   ถ้า heartbeat เก่ากว่านั้น (stale) จะยึด lock ต่อพร้อม log WARN และถ้า lock เป็นของเครื่องเดียวกันแต่ pid นั้นไม่มีอยู่แล้ว
   (`pid_alive` เป็น False) จะยึดต่อทันทีโดยไม่รอ 30 วินาที (log `taking over dead engine lock`) เช่น engine แบบ logon ที่ถูกปิดตอน sign out
   แล้ว login กลับภายใน 30 วินาที `pid_alive` ตอบ True เมื่อไม่แน่ใจ (access denied) จึงไม่มีทางยึด lock ของ engine ที่ยังรันอยู่
   lock ของเครื่องอื่นยังใช้เกณฑ์ heartbeat อย่างเดียว
3. ติดตั้ง signal handler สำหรับ `SIGINT`, `SIGTERM`, `SIGBREAK` (Windows)
4. **`recover`** จัดการงานของคิวนี้ที่ค้าง `Running` (engine ก่อนหน้าตาย): log WARN, ถ้า pid ยังมีชีวิตจะ WARN ให้ตรวจสอบเอง
   (**ไม่ kill ให้** เพราะเลข pid อาจถูกนำไปใช้ซ้ำ) แล้ว `finalize(..., "engine lost")` ตามกติกา retry ปกติ
5. **`fire_startup`** นำงานที่มี schedule แบบ `startup` เข้าคิว
6. เริ่ม **`SchedulerThread`** ซึ่งใช้ connection ของตัวเอง ทุก 1 วินาทีจะเรียก `check_stop` และ `scheduler_tick`, ทุก 5 วินาทีเรียก `heartbeat_lock`
   และทุกชั่วโมงเรียก `prune`
7. **worker loop** ใน main thread เรียก `process_one` ซ้ำ ๆ ถ้าไม่มีงานจะรอ `poll` วินาที

ต้องแยก scheduler ไว้คนละ thread เพื่อให้ schedule ยัง fire ได้ระหว่างที่ worker รันงานยาว (SPEC §9 #10)

**Lock ถูกแย่ง:** `heartbeat_lock` อัปเดตด้วย `WHERE queue=? AND pid=? AND host=?` ถ้า rowcount = 0 แปลว่ามี engine อื่นยึดไปแล้ว
engine จะหยุดตัวเองและออกด้วย exit code 4 (ไม่ลบ lock ของคนอื่น)

**Graceful shutdown:** เมื่อได้รับ signal จะตั้ง `stop` event ทำให้ worker ไม่หยิบงานใหม่ ถ้ามีงานรันอยู่จะ kill process tree
แล้ว `requeue` งานกลับเป็น `Pending` (ล้าง `started_at`/`pid` และไม่นับเป็น attempt) พร้อม WARN จากนั้นรอ scheduler thread จบและลบแถว lock

**`stop-engine`:** engine ที่ Task Scheduler เปิดด้วย `pythonw.exe` ไม่มี console จึงรับ Ctrl+C หรือ CTRL_BREAK ไม่ได้
ทางเดียวที่จะหยุดแบบ graceful คือผ่าน DB:
`request_engine_stop` ตั้ง `engine_lock.stop_requested=1` (ถ้าไม่มี lock หรือ heartbeat เก่ากว่า 30 วินาที จะ raise `OrchError`)
แล้ว `check_stop` ใน scheduler thread อ่าน flag ของ lock ตัวเอง (`engine_stop_requested`, `WHERE queue/pid/host`) ทุก tick
ถ้าเจอจะ log `stop requested (stop-engine)` แล้วตั้ง `stop` event จึงเข้าเส้นทาง graceful shutdown เดิมทั้งหมด (exit code 0)
ส่วน `cmd_stop_engine` รอจนแถว lock ของ engine ตัวนั้น (host/pid เดิม) หายไป ถ้าเกิน `--wait` จะ exit 2

**การปิดแบบกะทันหัน** (End ใน Task Scheduler, `Stop-ScheduledTask`, kill ใน Task Manager, reboot) ใช้ `TerminateProcess`
engine จึงไม่มีโอกาส requeue งานที่รันอยู่ งานนั้นจะถูก `recover` ตั้งเป็น `engine lost` ตอนเปิดครั้งถัดไป ส่วนโปรเซสของงาน
ซึ่งอยู่ใน process group และ Job Object ของตัวเอง (ไม่มี KILL_ON_JOB_CLOSE) อาจรันต่อ

**Engine error:** ถ้าเกิด exception ที่ไม่คาดคิดระหว่างรันงาน (เช่น DB ใช้ไม่ได้ชั่วคราว) `_supervise` จะ kill process tree ก่อน
แล้ว `process_one` ปิด run ด้วย `engine error: <รายละเอียด>` ตามกติกา retry คิวจึงไม่มีงานรันซ้อนกัน

### Screen helper (`orch.py screen --queue Q`, Phase 2B)

helper เป็นโปรเซสแยกที่รันใน session ของผู้ใช้ที่ล็อกอินอยู่ ไม่ได้แก้ engine และอ่านสถานะ run จาก `job_run` อย่างเดียว
ถ้า helper ไม่ทำงาน คิวก็ยังรันตามปกติ แค่ไม่มีวิดีโอ (design §9)

- **เริ่ม:** ปฏิเสธ session 0 และกรณีไม่มี ffmpeg (exit 2) ตรวจ `ORCH_VIDEO_DAYS` (exit 2 ถ้าไม่ใช่จำนวนเต็ม ≥ 1)
  แล้วจองแถวใน `screen_helper` (มี helper ของคิวนี้อยู่แล้ว = exit 3) จากนั้นวนทุก `--poll` วินาทีด้วย connection ของตัวเอง
- **อัด (F4):** `ScreenRecorder.tick()` หา run ของคิวที่เป็น `Running` ถ้ายังไม่ได้อัด run นั้นจะเปิด ffmpeg
  (`video_command`: gdigrab 5 fps, libx264 `-tune zerolatency -g 50`, fragmented MP4 ที่ตัด fragment ทุก 1 วินาทีพร้อม `-flush_packets 1`,
  `-t` = timeout ของ Job + 60 วินาที และถ้า timeout เป็น 0 ใช้ 4 ชั่วโมง + 60 ไฟล์ที่ ffmpeg ถูก kill กลางทางจึงยังเปิดได้จนถึงประมาณวินาทีสุดท้าย
  ลองกับ ffmpeg 9.1 จริงแล้ว ดู design §9.4/§9.12)
  ไปที่ `videos/run-<id>-<n>.rec.mp4` โดย `<n>` = เลขส่วนถัดไปของ run นั้น ffmpeg อยู่ใน `WinJob(kill_on_close=True)`
  ถ้า helper ตายหรือถูก kill ffmpeg ก็ตายตาม ถ้าใส่ ffmpeg ลง Job Object ไม่ได้ จะฆ่า ffmpeg ทิ้งและถือว่าเริ่มไม่สำเร็จ
  (ไม่อย่างนั้น ffmpeg จะรันต่อหลัง helper ตาย และภาพสดไม่มี `-t`) ถ้าดิสก์ว่างน้อยกว่า `VIDEO_MIN_FREE_MB` จะไม่อัดและเขียน WARN ลง log ของ run ครั้งเดียว
  ถ้าดิสก์เต็มลง**ระหว่าง**อัด (ตรวจทุก tick) จะหยุด ffmpeg ด้วย `q` และเขียน `screen recording stopped` ลง log ของ run ส่วนที่อัดได้แล้วยังถูกตัดสินตามปกติ
  เพื่อไม่ให้วิดีโอแย่งพื้นที่ของ `orch.db` ซึ่งอยู่บนดิสก์เดียวกัน
- **หยุด:** เมื่อ run นั้นไม่ได้อยู่ในสถานะ `Running` แล้ว helper จะส่ง `q` ทาง stdin ให้ ffmpeg (ffmpeg ปิดไฟล์ให้เรียบร้อย) และรอ `VIDEO_STOP_GRACE`
  ถ้ายังไม่จบจะ `kill_tree` จากนั้นเรียก `settle_videos`
- **ตัดสิน (`settle_videos`):** ไฟล์ `.rec.mp4` ของ run ที่จบแล้ว **ทุกคิว** ถ้าสถานะเป็น `Failed`/`Dead` จะเปลี่ยนชื่อเป็น `.mp4`
  และเพิ่ม log ของ run ว่า `screen recording kept: run-<id>-<n>.mp4` ถ้าเป็นสถานะอื่น (`Succeeded`, `Cancelled`, `Skipped`, กลับเป็น `Pending`)
  หรือ run ถูก prune ไปแล้ว จะลบไฟล์ ส่วนไฟล์ของ run ที่ยัง `Running` จะไม่แตะ (อาจกำลังถูกอัดโดย helper ของคิวนั้น)
  helper คิวไหนก็ตัดสินไฟล์ของคิวอื่นได้ เพราะ run id ไม่ซ้ำกันข้ามคิว ไฟล์ของคิวที่ helper ไม่กลับมาอีก (ถอนการติดตั้ง หรือติดตั้งใหม่โดยไม่ใส่ `-Screen`)
  จึงไม่ค้าง ถ้า helper สองตัวตัดสินไฟล์เดียวกันพร้อมกัน ตัวที่ช้ากว่าจะเห็นว่าไฟล์หายไปแล้วและข้ามไปเฉยๆ
  ไฟล์ที่ตัดสินแล้วไม่มี `.rec` จึงไม่ถูกตัดสินหรือ log ซ้ำ
- **helper เริ่มใหม่ระหว่างที่ run ยังรัน:** ไฟล์ส่วนเดิมยังเป็น `.rec.mp4` และ helper ตัวใหม่อัดส่วนถัดไป (`<n>+1`)
  เมื่อ run จบ ทุกส่วนถูกตัดสินพร้อมกัน ส่วนไฟล์ที่ helper ตัวเก่าทิ้งไว้ของ run ที่จบไปแล้ว จะถูกตัดสินตอน helper ตัวใหม่เริ่ม
- **ffmpeg จบเอง** (error เช่นจับหน้าจอไม่ได้ หรืออัดจนครบ `-t`): helper เขียน WARN ลง `logs/screen-<queue>.log` และไม่เปิดใหม่สำหรับ run เดิม
  (ไม่อย่างนั้นจะเปิด ffmpeg ซ้ำทุกวินาที) ไฟล์ที่ได้ยังถูกตัดสินตามสถานะของ run ตามปกติ
- **ลบตามอายุ (`expire_videos`):** ตอนเริ่มและทุก `VIDEO_EXPIRE_EVERY` ลบไฟล์ `.mp4` ที่ไม่ได้แก้ไขนานกว่า `ORCH_VIDEO_DAYS` (ค่าเริ่มต้น 7 วัน)
  หรือไฟล์ของ run ที่ถูก prune แล้ว และลบไฟล์ `.rec.mp4` ที่เก่ากว่ากำหนดเดียวกันด้วย เว้นแต่ run ของไฟล์นั้นยัง `Running`
- **ภาพสด (F5):** เว็บ (B4) เรียก `screen_watch(con, queue, email)` ทุกครั้งที่หน้าเว็บขอภาพ ฟังก์ชันนี้รับเฉพาะ operator
  (viewer ได้ `OrchError` และมีแถว `denied` ใน `web_audit`) และตั้ง `screen_helper.watch_until = now + LIVE_WATCH_SEC`
  แถว `web_audit` action `screen` ไม่ได้ถูกบันทึกทุกเฟรม แต่บันทึกครั้งเดียวต่อการดูหนึ่งรอบของ operator แต่ละคน: ตาราง `screen_watcher`
  เก็บ `until` ของแต่ละคน (`now + LIVE_WATCH_SEC` ทุกครั้งที่ขอภาพ) ถ้าคนนี้ยังไม่มีแถว หรือแถวหมดอายุแล้ว (ปิดภาพไปนานกว่า 30 วินาที) จึงเป็นการดูรอบใหม่และบันทึกหนึ่งแถว
  แถวที่หมดอายุถูกลบทุกครั้งที่มีคนขอภาพ (รุ่นก่อนหน้าดูจากแถว `screen` ใน 30 วินาทีล่าสุด ซึ่งทำให้คนที่ดูต่อเนื่องได้แถวใหม่ทุก 30 วินาที แก้ 2026-11-29)
  ถ้าคิวไม่มีแถว helper จะไม่เขียนอะไรเลย และคืนค่า `{helper_running, job_running}` ให้เว็บใช้บอกสถานะ
- `LiveView.tick()` เปิด ffmpeg (`live_command`: gdigrab 0.5 fps, ย่อเป็นกว้าง 1280 px, `-update 1 -atomic_writing 1`) เขียนไปที่ `screen/<queue>.jpg`
  เฉพาะตอนที่ `watch_until > now` **และ**คิวมี run ที่ `Running` อยู่ ถ้าเงื่อนไขข้อใดข้อหนึ่งไม่เป็นจริงแล้ว จะหยุด ffmpeg ด้วย `q` และลบภาพ
  ถ้าไม่มีคนดู ภาพจะหยุดภายใน `LIVE_WATCH_SEC` + 1 tick หลังคำขอสุดท้าย ส่วนงานที่จบก่อนจะหยุดทันที
  ภาพที่ค้างจาก helper ที่ตายไปจะถูกลบใน tick ถัดไป ถ้า ffmpeg ของภาพสดจบเอง จะเปิดใหม่หลัง `LIVE_RETRY_SEC` (ไม่เปิดซ้ำทุกวินาที)
- ทั้งวิดีโอและภาพสดใช้ `_Ffmpeg` ตัวเดียวกัน: stderr ไปที่ `logs/ffmpeg-<queue>.log`, อยู่ใน `WinJob(kill_on_close=True)` และหยุดด้วย `q` แล้วรอ `VIDEO_STOP_GRACE`
  ถ้ายังไม่จบจะ kill ระหว่างที่ทั้งสองอย่างทำงานพร้อมกัน จะมี ffmpeg รันอยู่ 2 ตัว
- **หยุด helper แบบ graceful** (CTRL_BREAK): หยุด ffmpeg ทั้งสองตัวด้วย `q` และลบภาพสด แต่ไม่ตัดสินไฟล์วิดีโอ เพราะ run อาจยังรันอยู่ helper ตัวถัดไปจะตัดสินให้
- error ของ SQLite หรือไฟล์ระหว่าง tick จะถูก log และลองใหม่ใน tick ถัดไป helper จึงไม่หยุดเพราะ error ชั่วคราว

## 8. Executor: การรันโปรเซสลูก

### `build_command(job_type, params)` → `{cmd, shell, env, cwd, encoding}`

| ชนิด | คำสั่งที่รันจริง | encoding เริ่มต้น |
|---|---|---|
| `command` | `params.command` ผ่าน shell (`cmd.exe /c` บน Windows) | OEM code page (`GetOEMCP`, เช่น `cp874`) |
| `powershell` | `powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File <file> <args>` หรือ `-Command <command>` | OEM code page |
| `python` | `sys.executable -u <file> <args>` + `PYTHONIOENCODING=utf-8` | utf-8 |
| `sql`, `http` | `sys.executable -u orch.py _exec <type>` + `ORCH_PARAMS=<json>` | utf-8 |

- `env` ใน params จะถูกรวมทับ environment ของ engine ส่วน `encoding` ใน params ใช้ override การ decode output
- `args`: ถ้าเป็น list จะส่งเป็น argv ทีละตัว ถ้าเป็น string บน Windows จะต่อท้าย command line ตามที่พิมพ์มา
  (บน POSIX ใช้ `shlex.split`)
- บน Windows ถ้ามี `pythonw.exe` อยู่ ตัวที่ Task Scheduler เรียกคือ `pythonw.exe` แต่ตัวที่ใช้รันงาน `python` คือ interpreter ตัวเดียวกับ engine

### `execute_process` / `_supervise`
- `Popen(stdin=DEVNULL, stdout=PIPE, stderr=STDOUT)` แบบ bytes บน Windows ใช้ `CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW`
  บน POSIX ใช้ `start_new_session=True`
- บน Windows จะใส่โปรเซสลูกลงใน **Job Object** (`WinJob`) ถ้าสร้างไม่ได้จะ log WARN แล้วรันต่อโดยไม่มี Job Object
- **reader thread** อ่าน output ทีละบรรทัด decode แล้วใส่ `queue.Queue` โดยไม่แตะ DB เอง จำกัด 5,000 บรรทัดต่อรอบ
  และ 2,000 ตัวอักษรต่อบรรทัด ถ้าเกินจะ WARN ครั้งเดียว แต่ยังอ่านทิ้งต่อไปจนหมด เพื่อไม่ให้โปรเซสลูกค้างเพราะ pipe เต็ม
- **monitor loop** ทุก 0.25 วินาที: เขียน log ที่ค้างอยู่ลง `run_log` เป็น batch ใน transaction เดียว ตรวจ stop event, timeout,
  `cancel_requested` (ทุก 2 วินาที) และอัปเดต `heartbeat` (ทุก 5 วินาที)
- เมื่อโปรเซสจบจะรอ reader thread สูงสุด 5 วินาที ถ้ายังมีโปรเซสหลานถือ pipe ไว้ จะ WARN แล้วเลิกอ่าน

### `kill_tree(pid, proc, job)`
- **Windows:** `taskkill /PID <pid> /T /F` ตาม SPEC แล้วตามด้วย `TerminateJobObject`
  `taskkill /T` ตาม tree จาก parent pid จึงหาโปรเซสหลานที่ตัวกลางจบไปก่อนไม่เจอ แต่ Job Object ยังเก็บโปรเซสนั้นไว้
  Job Object ไม่ได้ตั้ง `KILL_ON_JOB_CLOSE` ดังนั้นงานที่จบปกติ หรือ engine ที่ตายไป จะไม่ทำให้โปรเซสที่เหลืออยู่ถูกฆ่า
- **POSIX:** `killpg(SIGTERM)` รอ 3 วินาที แล้ว `killpg(SIGKILL)` ซ้ำเสมอ แม้ leader จะจบไปแล้ว

## 9. Finalize, retry และ dependency chain

`finalize(con, run_id, outcome, exit_code, error)` ทำงานใน transaction เดียว

| ผลลัพธ์ | สถานะ |
|---|---|
| `exited` + exit 0 | `Succeeded` |
| `cancelled` | `Cancelled` |
| อื่น ๆ และ `attempt <= max_retry` | `Failed` + สร้าง run ใหม่: `attempt+1`, `trigger='retry'`, `retry_of`, `scheduled_at` เดิม, `not_before = now + retry_delay_sec × retry_backoff^(attempt-1)` |
| อื่น ๆ และหมดสิทธิ์ retry | `Dead` |

ตัวอย่าง: `--retry 2 --retry-delay 5` (backoff 2) → รอ 5 วินาที แล้ว 10 วินาที รวมทั้งหมด 3 รอบ

**Chain:** เมื่อ run จบเป็น `Succeeded` หรือ `Dead` จะหางานที่ `after_job = ชื่องานนี้` แล้วเข้าคิวตาม `after_on`
(`success` ↔ Succeeded, `failure` ↔ Dead, `always` ↔ ทั้งคู่) ด้วย trigger `after:<ชื่องาน>#<run_id>`
`Cancelled` และ `Failed` (ที่ยังจะ retry ต่อ) ไม่ trigger งานที่ถูก trigger ผ่าน dedup ของตัวเองตามปกติ และอยู่คนละคิวได้

## 10. Scheduler

### cron (`CronExpr`)
- 5 ช่อง `นาที ชั่วโมง วันที่ เดือน วันในสัปดาห์` รองรับ `*`, list (`1,15`), range (`1-5`), step (`*/5`, `1-10/2`, `5/10` = ตั้งแต่ 5 ไปจนสุดช่วงทีละ 10)
- วันในสัปดาห์ 0–7 (0 และ 7 = อาทิตย์) ยังไม่รองรับชื่อ (`MON`, `JAN`)
- ถ้าช่อง dom และ dow ถูกระบุทั้งคู่ (ไม่ได้ขึ้นต้นด้วย `*`) จะใช้ **OR** ตามมาตรฐาน cron
- `next_after` ข้ามทั้งเดือน วัน หรือชั่วโมงที่ไม่ตรง จึงไม่ต้องวนทีละนาที ถ้าหาไม่เจอภายใน 5 ปี (เช่น `0 0 31 2 *`) จะ raise error

### every / at / startup
- `every`: `30s`, `5m`, `2h`, `1d` หรือจำนวนวินาที รอบถัดไป = รอบก่อน + interval (anchor) เวลาจึงไม่เลื่อนสะสม
- `at`: `YYYY-MM-DD HH:MM[:SS]` ถ้าเป็นเวลาในอดีตตอนสร้างจะ error หลัง fire แล้วจะตั้ง `next_run_at=NULL, enabled=0`
- `startup`: fire โดย `fire_startup` ตอน engine ของคิวนั้นเริ่ม

### Missed schedule (`_fire_schedule`) ทำต่อ schedule ที่ `next_run_at <= now` ในแต่ละ tick
1. เก็บเวลา fire ทั้งหมดที่ `<= now` (จำกัด 1,000 รอบ ถ้าเกินจะคำนวณ next ใหม่จาก now)
2. แบ่งเป็น on-time (ช้าไม่เกิน 90 วินาที) กับ missed
3. enqueue on-time ทั้งหมด + missed ตาม policy (`skip` = ไม่เอา, `run_once` = เอาตัวสุดท้าย, `run_all` = เอาทั้งหมด) โดยใช้ `scheduled_at` = เวลา fire เดิม
4. อัปเดต `next_run_at` และ `last_fire_at` (ถ้าเป็น `at` จะตั้ง `enabled=0` ด้วย)

schedule ของงานที่ถูก disable จะไม่ fire เมื่อเปิดงานกลับ (`set_enabled`) schedule แบบ cron/every ที่ `next_run_at` เลยไปแล้วจะถูกคำนวณใหม่จากเวลาปัจจุบัน
ช่วงที่ปิดงานไว้จึงไม่นับเป็นรอบที่พลาด

### Prune
`prune(days)` ลบ `job_run` ที่จบแล้วและ `finished_at` เก่ากว่า N วัน พร้อม `run_log` ของ run นั้นใน transaction เดียว

## 11. งานชนิด sql และ http (`_exec`)

`orch.py _exec sql|http` ถูกดักไว้ใน `main()` ก่อนเข้า argparse จึงไม่แสดงใน `--help`
params ถูกส่งมาทางตัวแปร `ORCH_PARAMS` แล้วตรวจอีกครั้งด้วย `validate_params` exit code: 0 = สำเร็จ, 1 = ล้มเหลวระหว่างรัน, 2 = config ผิด

### sql (`exec_sql`)
- `conn`: `env:VAR` อ่านจาก environment ตอนรัน (`resolve_secret`), `sqlite:<path>` หรือ ODBC connection string (ใช้ `pyodbc`)
- `query` หรือ `query_file` (อ่านเป็น utf-8, รองรับ BOM) ถ้าพบบรรทัด `GO` จะ error ทันที
- sqlite: แยก statement ด้วย `sqlite3.complete_statement` (`;` ใน string ไม่นับเป็นตัวแยก) แล้วรันใน transaction เดียว
- ODBC: `pyodbc.connect(autocommit=False)` รันทั้ง batch แล้ววนอ่านผลทุกชุดด้วย `nextset()`
- พิมพ์ผลลัพธ์แบบคั่นด้วย tab (สูงสุด 200 แถวต่อชุด) และ `N row(s) affected` จากนั้น commit ถ้าเกิด error จะ rollback แล้ว exit 1

### http (`exec_http`)
- `method` ค่าเริ่มต้นเป็น GET (หรือ POST ถ้ามี `body`) ถ้า `body` เป็น object/list จะส่งเป็น JSON และตั้ง `Content-Type` ให้เอง
- `expect`: `"200,201"`, `"2xx"`, `"200-299"` ค่าเริ่มต้นคือ 2xx ถ้า status อยู่นอกช่วงจะ exit 1
- `timeout` ค่าเริ่มต้น 30 วินาที ถ้า URL มี `user:password@` จะแปลงเป็น header `Authorization: Basic` (urllib ไม่รองรับ userinfo ใน URL)
- log แสดงบรรทัด `GET <URL ที่ตัด userinfo และ query string>`, `HTTP <status> <reason>` และ body สูงสุด 4,000 ตัวอักษร
- ใช้ proxy ของระบบตามปกติของ `urllib` ถ้าต้องการปิด ใส่ `env: {"no_proxy": "*"}`

## 12. SQLite และ concurrency

- **ทุก thread มี connection ของตัวเอง** ได้แก่ worker (main), scheduler thread และ GUI (main thread ของ tkinter)
  ส่วน reader thread ไม่แตะ DB
- `connect()` ตั้ง `isolation_level=None` (autocommit), `journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=30000`, `foreign_keys=ON`
- การเขียนทุกครั้งต้องทำผ่าน `with tx(con):` (`BEGIN IMMEDIATE`) โดย `tx` ซ้อนกันไม่ได้
  ฟังก์ชันที่ขึ้นต้นด้วย `_` (`_enqueue`, `_fire_schedule`) จึงถือว่าผู้เรียกถือ transaction อยู่แล้ว
- **`_Cursor.fetchone()` ปิด cursor หลังอ่าน:** SELECT ที่อ่านไม่สุดจะค้าง read transaction ไว้ ทำให้ connection ที่เปิดนานติดอยู่กับ
  snapshot เก่าของ WAL และมองไม่เห็นการเขียนจากโปรเซสอื่น
- `claim_next` และ `scheduler_tick` ทำ pre-check แบบอ่านอย่างเดียวก่อน ตอนที่คิวว่างจึงไม่ขอ write lock
- ผล stress test (`tests/test_12_stress.py`): engine 3 คิว + ตัวอ่านแบบ GUI ทุก 0.2 วินาที + CLI เขียนต่อเนื่อง 30 วินาที
  ไม่พบ `database is locked` ไม่มีงานในคิวเดียวกันรันซ้อนกัน และ output ไม่หาย
  ตั้งแต่ 2B มีคิว `ui` ที่มี engine + screen helper (ffmpeg ปลอม) และ operator ที่ดูภาพสดผ่านเว็บด้วย ผ่าน 3 รอบติดกัน (2026-11-28)

## 13. ความปลอดภัยและความลับ

- ไม่มีการพิมพ์ params ทั้งก้อนลง log (log ของ run มีแค่ชื่องาน, attempt, trigger และ output)
- params ของ `sql`/`http` ส่งให้โปรเซสลูกทาง environment (`ORCH_PARAMS`) ไม่ผ่าน argv จึงไม่ปรากฏใน process list
- `sql` ไม่พิมพ์ connection string และแนะนำให้ใช้ `env:VAR`
- `http` ตัด userinfo และ query string ออกจาก URL ใน log
- **ข้อควรระวัง:** params เก็บเป็นข้อความธรรมดาใน `orch.db` และ `query --json` แสดง params ทั้งหมด ควรจำกัดสิทธิ์การเข้าถึงไฟล์ DB
- งานทุกตัวในคิวรันด้วยสิทธิ์ของ account ที่เปิด engine (ถ้าเป็น boot task ในนาม SYSTEM ก็ได้สิทธิ์ SYSTEM)

## 14. GUI

- `App.refresh()` อ่านข้อมูลหนึ่งรอบ ส่วน `_tick()` เป็น loop ของ `after(2000)` การเรียก `refresh()` หลังบันทึกจึงไม่สร้าง loop ซ้ำ
- `sync_tree()` อัปเดต Treeview **ในที่เดิม** โดยใช้ iid คงที่ (`job-<id>` หรือเลข run id) แถวที่เลือกไว้และตำแหน่ง scroll จึงไม่หาย
- `App.call()` เรียกฟังก์ชันใน `orch.py` แล้วแปลง `OrchError` และ `sqlite3.Error` (เช่น database is locked) เป็น `App.error()`
  ทั้ง `App.error` และ `App.confirm` override ได้ใน test
- ปุ่ม **Stop engine** (แท็บ Queue / Runs) ใช้ `target_queue()` แล้วถามยืนยันก่อนเรียก `request_engine_stop`
  แถบบนแสดง `(stopping)` จาก `engine_states()[...]["stopping"]
- `JobDialog`: เปลี่ยน template ของ params ตามชนิดงานเฉพาะเมื่อผู้ใช้ยังไม่ได้แก้ params
  ตอนแก้ไขงาน ถ้าข้อความ schedule ไม่เปลี่ยนจะส่ง `schedules=None` จึงไม่รีเซ็ต `next_run_at`
- แท็บ Log ต่อท้ายเฉพาะบรรทัดใหม่ (`get_logs(after_id)`) และหยุดดึงเมื่อ run จบแล้ว

### เว็บ (`orch_web.py`, Phase 2 slice S2–S3)
- `make_server(bind, port, auth)` สร้าง `ThreadingHTTPServer` แต่ละ request เปิด `connect()` ของตัวเองแล้วปิด ทุกการเขียนอยู่ใน `web_enqueue`/`web_cancel` (`tx()`)
- โหมด `local` (`--no-auth`): ทุกคนเป็น `viewer` และ POST ถูกปฏิเสธ (403) ก่อนถึง `orch.py`
  ถ้า bind loopback (ค่าเริ่มต้น) header `Host` ต้องเป็น `127.0.0.1:<port>`, `localhost:<port>` หรือ `[::1]:<port>` ไม่อย่างนั้นตอบ 403
  เพื่อกัน DNS rebinding (เว็บอื่นชี้ชื่อของตัวเองมาที่ 127.0.0.1 แล้วอ่าน log ได้ เพราะโหมดนี้ไม่มีการล็อกอิน) ส่วนโหมด `access` ไม่ต้องตรวจเพราะทุก request มี JWT
  และถ้าตั้ง `--bind` เป็นที่อยู่ LAN ไว้เอง ก็ไม่ตรวจ เพราะชื่อที่เข้ามาได้มีหลายแบบ
- โหมด `access` (ค่าปกติ): ต้องตั้ง `ORCH_WEB_TEAM` + `ORCH_WEB_AUD` ไม่อย่างนั้น `orch.py web` exit 2 ทุก request (รวมหน้าเว็บ) ต้องมี JWT
  จาก header `Cf-Access-Jwt-Assertion` หรือ cookie `CF_Authorization` ที่ `AccessVerifier` ตรวจผ่าน ไม่ผ่านตอบ 401 และไม่เชื่อ header `Cf-Access-Authenticated-User-Email` เลย
- `AccessVerifier`: รับเฉพาะ `RS256`, ตรวจลายเซ็น PKCS#1 v1.5 + SHA-256 ด้วย `pow(sig, e, n)` แล้วเทียบทั้งก้อนด้วย `hmac.compare_digest`,
  `aud` ต้องมี `ORCH_WEB_AUD`, `iss` = `https://<team>`, `exp`/`nbf` เผื่อเวลาคลาด `CLOCK_SKEW` = 60 วินาที, ต้องมี `email`, token ไม่เกิน `MAX_TOKEN` = 8 KB
- key ของทีมดึงจาก `https://<team>/cdn-cgi/access/certs` เก็บไว้ `KEYS_TTL` = 1 ชั่วโมง และเจอ `kid` ที่ไม่รู้จักจะดึงใหม่ได้ไม่ถี่กว่า `KEYS_MIN_REFETCH` = 60 วินาที
  ทุกการดึง (รวมครั้งแรก) ทำ**นอก lock** และลองได้ครั้งเดียวต่อ `KEYS_MIN_REFETCH` ไม่ว่าจะสำเร็จหรือล้มเหลว ระหว่างที่ดึงหรือดึงไม่สำเร็จ
  request อื่นใช้ key เดิมต่อ ถ้ายังไม่มี key เลย (ครั้งแรกกำลังดึงอยู่ หรือล้มเหลวไม่ถึง 1 นาที) ตอบ 503 ทันทีโดยไม่รอ
  ถ้า Cloudflare มีปัญหา เว็บจึงไม่ค้างรอ timeout 10 วินาทีทุก request และ thread ไม่กองกัน (แก้ 2026-11-28 และครั้งแรกแก้ 2026-11-29)
- role มาจาก `web_role(email)` ส่วนการตรวจว่าเป็น operator และการบันทึก `denied` ทำใน `orch.py` (`_require_operator`) เว็บแปลง error ตาม type (`PermissionDenied` → 403, `NotFound` → 404, อื่น ๆ → 400)
- GET `/`, `/app.js`, `/app.css`, `/api/state`, `/api/runs/<id>/logs?after=<log_id>` (สูงสุด `MAX_LOG_LINES` = 500 บรรทัด, `more` บอกว่ายังมีต่อ)
- POST `/api/jobs/<name>/run`, `/api/runs/<id>/cancel`: body ไม่เกิน `MAX_BODY` = 4 KB, ต้องมี `X-Orch-Request: 1` และ `Origin` (ถ้ามี) ต้องตรงกับ `Host` แล้วจึงตรวจ role
- `/api/state` ส่งเฉพาะชื่อ คิว enabled และคำอธิบายของ Job ที่เปิด `remote_run` **ไม่ส่ง params** เพราะอาจมี connection string
- ทุก response มี `Content-Security-Policy: default-src 'self'; img-src 'self' blob:` (JS/CSS แยกเป็นไฟล์เพราะ inline ถูกบล็อก ส่วน `blob:` ใช้กับภาพสด), `nosniff`, `no-store`,
  `Cross-Origin-Resource-Policy: same-origin` (เว็บอื่นฝังวิดีโอหรือภาพไม่ได้) และหน้าเว็บแสดงข้อมูลด้วย `textContent` เท่านั้น
- **หน้าจอและวิดีโอ (2B, B4):** ใช้ได้เฉพาะ operator ในโหมด `access` ส่วนโหมด `local` ตอบ 403 ก่อนถึง `orch.py`
  - `/api/state` ของ operator มี `screen: [{queue, helper_running, live}]` และ `videos: [<n>...]` ในแต่ละ run (จาก `kept_videos()`) ส่วน viewer จะไม่มีสองค่านี้เลย
  - GET `/api/screen/<queue>`: ต้องมี `X-Orch-Request: 1` เพราะ request นี้เปิดการจับภาพ (`<img>` จากเว็บอื่นส่ง header นี้ไม่ได้) จากนั้นเรียก `screen_watch` ก่อน (viewer → 403 + `denied` ทุกชื่อคิว จึงเดาไม่ได้ว่าคิวไหนมีอยู่)
    แล้วคิวต้องมี Job หรือ helper อยู่ (ไม่อย่างนั้น 404) ถ้า `screen/<queue>.jpg` อายุไม่เกิน `LIVE_FRESH_SEC` = 10 วินาที ส่งเป็น `image/jpeg`
    ถ้าไม่มี ตอบ 204 พร้อม header `X-Orch-Screen` = `no-helper` / `no-job` / `waiting`
  - GET `/api/runs/<id>/video?n=<n>`: `web_video` ตรวจ operator (viewer → 403 + `denied`) และสร้าง path `videos/run-<id>-<n>.mp4` เอง (`<id>`/`<n>` ต้องเป็นตัวเลข จึงไม่มี path traversal)
    ไฟล์ `.rec.mp4` ที่ยังไม่ได้ตัดสินจะไม่ถูกส่ง (404) audit `video` บันทึกครั้งแรกที่แต่ละอีเมลขอแต่ละไฟล์ (เครื่องเล่นส่ง Range หลายครั้งต่อการดูหนึ่งครั้ง)
    ตรวจด้วยการอ่านก่อน request ที่ตามมาจึงไม่เขียน DB ส่วน operator ที่ขอไฟล์ที่ไม่มีได้ 404 โดยไม่บันทึก audit
  - Range: `byte_range` รับ `bytes=a-b`, `bytes=a-`, `bytes=-n` แบบช่วงเดียว ตอบ 206 + `Content-Range` ถ้าเริ่มเลยท้ายไฟล์ตอบ 416 + `Content-Range: bytes */<size>`
    ส่วน Range ที่อ่านไม่ออกหรือมีหลายช่วงจะถูกมองข้าม และส่งทั้งไฟล์ (200) ตามที่ RFC 9110 อนุญาต ไฟล์ถูกส่งเป็นก้อนละ `FILE_CHUNK` = 64 KB ไม่โหลดทั้งไฟล์เข้าหน่วยความจำ
    ไฟล์เปิด**ก่อน**ส่ง header และใช้ขนาดจากไฟล์ที่เปิดอยู่ (`fstat`) ถ้า `expire_videos` ลบไปแล้วจะตอบ 404 ปกติ (เดิมส่ง header ไปก่อนแล้วจึงเปิดไฟล์ response จึงเสีย)
    ไฟล์ว่าง (0 byte) ที่ขอแบบ Range ได้ 416 + `bytes */0` ระหว่างที่ส่งไฟล์อยู่ Windows จะลบไฟล์นั้นไม่ได้ `expire_videos` จึงลองใหม่ในรอบถัดไป
- **หน้าเว็บ (ออกแบบใหม่ 2026-11-28, changelog):** โครงคล้าย Orchestrator มี 3 view (`#overview`, `#runs`, `#start` บน `location.hash` จึงใช้ปุ่มย้อนกลับได้)
  และแผงรายละเอียดของ run ที่มีแท็บ Log / หน้าจอสด / วิดีโอ เน้นมือถือ (ต่ำกว่า 760 px: เมนูล่าง, ตารางเป็นการ์ด, ปุ่มสูงอย่างน้อย 44 px) และใช้ฟอนต์ของระบบ
  - `refresh()` ดึง `/api/state` ทุก 3 วินาทีเมื่อแท็บแสดงอยู่ และ**วาด view ใหม่เฉพาะเมื่อข้อมูลเปลี่ยน** (เทียบ JSON โดยไม่นับ `now`) ส่วนป้ายความสดอัปเดตทุก 1 วินาที
    (เกิน 10 วินาที หรือดึงไม่ได้ = สีส้ม "ข้อมูลเก่า" พร้อมแถบเตือนและปุ่มลองใหม่)
  - แผงรายละเอียดสร้างครั้งเดียวต่อ run แล้ว `updateDrawer()` อัปเดตเฉพาะหัว ข้อมูล และแท็บ ส่วน log ต่อท้ายจาก `/api/runs/<id>/logs?after=`
    (อ่านทีละครั้ง ไม่ซ้อนกัน ไม่อย่างนั้นบรรทัดจะซ้ำ) ตำแหน่ง scroll ของ log และวิดีโอที่กำลังเล่นจึงไม่หายตอน refresh
  - `/api/state` มี `today` = `run_status_counts(since=เที่ยงคืนของเครื่อง)` (run ที่จบตั้งแต่เที่ยงคืนตามสถานะ + ทุก run ที่ Running/Pending) สำหรับตัวเลขในหน้าภาพรวม
  - หน้าจอสด: ขอภาพทุก 2 วินาทีด้วย `fetch` แสดงผ่าน blob URL มีปุ่มหยุดดู/ดูต่อ และหยุดขอเมื่อแท็บถูกซ่อน เปลี่ยนแท็บ หรือปิดแผง เครื่องจึงหยุดจับภาพภายใน 30 วินาที
  - วิดีโอ: `<video controls preload="none">` จึงโหลด (และบันทึก audit `video`) เมื่อกดเล่นเท่านั้น
  - กติกาเดิมทั้งหมด: ไม่มี inline script/style (CSP `default-src 'self'`), ไม่ใช้ `innerHTML` (ไอคอนสร้างด้วย `createElementNS`, ข้อมูลทุกค่าใส่เป็นข้อความ),
    ไม่มีฟอนต์หรือไฟล์จากที่อื่น ส่วน `fill()` กรอง null และ array แบบเดียวกับ `h()` เพราะ `replaceChildren` จะแสดงเป็นข้อความ "null"
- **log ตามบทบาท (ตัดสินใจ 2026-11-28, security-check §8):** `/api/runs/<id>/logs` เรียก `orch.web_logs(con, run_id, role, after)`
  operator ได้ทุกบรรทัด ส่วน viewer และ `--no-auth` ไม่ได้บรรทัด `OUT` (output ของงาน ซึ่งอาจมีข้อมูลลูกค้า) SQL เป็นตัวกรอง (`get_logs(..., output=False)`)
  และ response มี `output_hidden` ให้หน้าเว็บแสดงข้อความว่าซ่อนอะไรไว้ CLI และ GUI บนเครื่องยังแสดงครบ
- **ระยะเวลาเก็บ `web_audit`:** `orch.audit_days()` อ่าน `ORCH_AUDIT_DAYS` (จำนวนเต็ม ≥ 1, ค่าเริ่มต้น `AUDIT_DAYS_DEFAULT` = 365)
  `serve()` ตรวจค่านี้ก่อนเริ่ม (ผิด = exit 2) แล้วเปิด thread `audit-pruner` ที่เรียก `orch.prune_web_audit` ตอนเริ่มและทุก `AUDIT_PRUNE_EVERY` = 1 ชั่วโมง
  เป็นงานของเว็บไม่ใช่ engine เพราะมีแค่เว็บที่เขียน `web_audit` ค่าที่ผิดจึงหยุดแค่เว็บ ไม่ทำให้คิวหยุดรันงาน
  `orch.py prune` ลบ run เก่าก่อนแล้วจึงลบ audit เก่า ค่า `ORCH_AUDIT_DAYS` ที่ผิดทำให้ exit 2 หลังจากลบ run แล้ว (ไม่ขวางการลบ run)
- **เมนูสลับเครื่อง (F6, design §12):** `orch.web_sites()` อ่าน `ORCH_WEB_SITES` (`ชื่อ=https://host[:port]` คั่นด้วย `;`) ตรวจชื่อ (1–40 ตัวอักษรที่พิมพ์ได้,
  ห้ามซ้ำโดยไม่สนตัวพิมพ์เล็ก-ใหญ่), ลิงก์ (`https://` + host เท่านั้น ไม่มี path/query/fragment/user:password, port 1–65535, host ไม่เกิน 253 ตัวอักษร)
  และไม่เกิน `WEB_SITES_MAX` = 20 `_site_origin()` เขียนลิงก์แบบเดียวกับ origin ของเบราว์เซอร์ (ตัวเล็ก, ตัด `:443`, port ไม่มีเลข 0 นำหน้า) แล้วจึงตรวจซ้ำ
  host ที่ส่วนสุดท้ายเป็นตัวเลขหรือ `0x...` ต้องเป็น IPv4 แบบจุดสี่ส่วน เพราะ URL parser ของเบราว์เซอร์อ่านแบบนั้นเป็น IPv4 (`orch.123` จะทำให้ `new URL` error)
  `test_19` เอาทุกลิงก์ที่ผ่านไปให้ `node` อ่านด้วย `new URL(...).origin` แล้วต้องได้ค่าเดิม
  `serve()` ตรวจก่อนเปิด port (ผิด = exit 2) แล้ว `make_server(..., sites)` ส่งรายชื่อใน `/api/state` เป็น `"sites"` ทุก role และทุกโหมด
  หน้าเว็บสร้าง `<select id="site">` ใหม่เฉพาะเมื่อรายชื่อเปลี่ยน (ข้ามลิงก์ที่ `new URL` อ่านไม่ได้) เลือกเครื่องที่ host ตรงกับ `location.host`
  (ถ้าไม่มีจะเพิ่ม "เครื่องนี้" เช่นเปิดด้วยชื่ออื่นที่ไม่อยู่ในรายชื่อ) ตรวจ `https://` ซ้ำก่อน `location.assign` และตั้งเมนูกลับเป็นเครื่องนี้ก่อนเปลี่ยนหน้า
  ส่วน `pageshow` ที่กลับมาจาก bfcache วาดเมนูใหม่ เมนูจึงไม่ค้างที่ชื่อเครื่องอื่นเมื่อเครื่องนั้นเปิดไม่ได้หรือกด Back
  เป็นแค่ลิงก์: ไม่ได้แก้ CSP, CORP, การตรวจ Origin/Host หรือ JWT และไม่มีการดึงข้อมูลข้ามเครื่อง
- log: `logs/web.log` ข้าง DB บรรทัดละ IP, method, path (ไม่มี query string), status, อีเมล ไม่บันทึก header หรือ cookie

## 15. การลงทะเบียนกับ Task Scheduler

`build_startup_script(queue, trigger, user)` สร้างสคริปต์ PowerShell:

- `New-ScheduledTaskAction -Execute <pythonw.exe> -Argument '"<orch.py>" --db "<orch.db>" engine --queue <Q>'`
  โดยใส่ `--db` เป็น path เต็มเสมอ engine ที่ Task Scheduler เปิด (เช่นในนาม SYSTEM) จึงใช้ DB ไฟล์เดียวกัน
- `New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries`
- trigger ที่สอง `$repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5)`
  (ไม่ใส่ `-RepetitionDuration` จึงทำซ้ำไม่สิ้นสุด ทดสอบบน PowerShell 5.1 / Windows 10 แล้ว) และลงทะเบียนด้วย `-Trigger @($trigger, $repeat)`
  เหตุผลคือ restart-on-failure (`RestartCount`) ไม่ครอบคลุมกรณีโปรเซสที่เริ่มสำเร็จแล้ว crash หรือถูก kill
  ส่วนการเปิดซ้ำระหว่างที่ engine ยังรันอยู่ไม่มีผลเสีย เพราะ `MultipleInstances IgnoreNew` ทำให้ Task Scheduler ไม่เปิดตัวที่สอง
  และถ้ามีตัวที่สองหลุดมาได้ engine lock ก็จะทำให้มันออกด้วย exit code 3
- `boot`: `-AtStartup` + principal `SYSTEM` (ServiceAccount, Highest) หรือ `--user` ซึ่งจะถามรหัสผ่านด้วย `Get-Credential` ตอนรัน
- `logon`: `-AtLogOn -User <user>` + principal แบบ Interactive
- `--screen` (2B, `build_screen_startup_script(queue, user)`): task `Orch Screen (<queue>)` รัน `orch.py --db <DB> screen --queue <Q>`
  เป็น task แบบ `logon` เสมอ (ใช้ `--trigger boot` ไม่ได้ เพราะ session 0 ไม่มีหน้าจอ) ใช้ settings และ trigger ที่ทำซ้ำทุก 5 นาทีชุดเดียวกับ engine
  แถว `screen_helper` ทำหน้าที่เหมือน engine lock ถ้ามีตัวที่สองเริ่มขึ้นมา จะออกด้วย exit code 3 และใช้ `--web` พร้อมกับ `--screen` ไม่ได้
  helper เขียน log ก่อนตรวจ session 0 / ffmpeg / `ORCH_VIDEO_DAYS` เพราะ pythonw ไม่มี console ถ้าไม่เริ่มจะเห็นเหตุผลใน `logs/screen-<queue>.log` เท่านั้น
- ชื่อ task คือ `Orch Engine (<queue>)` ถ้าไม่ใส่ `--apply` จะแค่พิมพ์สคริปต์ออกมา ถ้าใส่จะเขียนเป็นไฟล์ `.ps1` ชั่วคราว รันด้วย
  `powershell -ExecutionPolicy Bypass -File` แล้วลบไฟล์ทิ้ง

ต้องใช้ `Register-ScheduledTask` เพราะ task ที่สร้างด้วย `schtasks` ถูกตั้ง *Stop the task if it runs longer than 72 hours* ไว้เป็นค่าเริ่มต้น

`install-startup --web [--port N]` ใช้ `build_web_startup_script(port)` ซึ่งสร้างสคริปต์ด้วยส่วนเดียวกัน (`_task_script`) ได้ task `Orch Web`
ที่รัน `orch.py --db <db> web --port N` ในนาม SYSTEM ตอนบูต + trigger ทำซ้ำทุก 5 นาทีเหมือน engine
ไม่มี `--no-auth` จึงต้องตั้ง `ORCH_WEB_TEAM`/`ORCH_WEB_AUD` ระดับเครื่องไว้ก่อน ไม่อย่างนั้นเว็บ exit 2 ทันที
ตัวที่สองเริ่มไม่ได้เพราะ `IgnoreNew` และ port ถูกใช้อยู่ (`serve` แปลง `OSError` ตอน bind เป็น `OrchError`)
`--web` ใช้กับ `--trigger logon` หรือ `--user` ไม่ได้ (exit 2) และ engine ยังต้องใส่ `--trigger` เสมอ

### ตัวติดตั้ง (`setup.bat` → `setup.ps1`)

`setup.bat` ตรวจสิทธิ์ด้วย `fltmc` ถ้ายังไม่ใช่ Administrator จะเรียกตัวเองใหม่ด้วย `Start-Process -Verb RunAs`
จากนั้นรัน `setup.ps1` ด้วย `-ExecutionPolicy Bypass` ตัวสคริปต์ไม่มีตรรกะของ Orch เอง แต่เรียกคำสั่งที่มีอยู่แล้วใน `orch.py` เท่านั้น
(`init`, `stop-engine`, `install-startup --apply`) โดยมีขั้นตอนดังนี้

1. **หา Python** จาก `HKLM:\SOFTWARE\Python\PythonCore\<ver>\InstallPath` (เวอร์ชัน ≥ 3.10 ที่สูงที่สุด)
   - ใช้ HKLM เท่านั้น เพราะ Python แบบรายผู้ใช้ลงทะเบียนใน HKCU และ engine ที่รันในนาม SYSTEM ใช้ไม่ได้
   - ถ้าไม่พบ จะลงด้วย `python-3.*-amd64.exe` ที่วางไว้ข้างสคริปต์ หรือ winget (`--scope machine`) ด้วย `InstallAllUsers=1 PrependPath=1`
2. **pyodbc** ติดตั้งด้วย `pip install --find-links <โฟลเดอร์ setup>` แล้วตรวจว่า `pyodbc.__file__` อยู่ใต้ `sys.prefix` (ไม่ใช่ user site)
   ถ้าล้มเหลวจะเตือนแต่ติดตั้งต่อ
3. **อัปเดต:** ถ้ามี task อยู่แล้ว จะ `Disable-ScheduledTask` เพื่อกันไม่ให้ trigger ที่ทำซ้ำเปิด engine ใหม่ระหว่างคัดลอก
   ตามด้วย `stop-engine --wait 60` และ `Stop-ScheduledTask` เผื่อกรณีที่ engine ไม่หยุด
4. **คัดลอก** ด้วย `robocopy /E` (ไม่ใช้ `/MIR` จึงไม่ลบอะไรที่ปลายทาง) โดยยกเว้น `.git __pycache__ logs backup dist` และ `orch.db* python-*.exe *.whl`
   **จำกัดสิทธิ์** (`Set-InstallAcl`): `icacls <dir> /reset` แล้ว `/inheritance:r /grant:r` ให้ SYSTEM และ Administrators = F,
   Users = RX, writers = M (ใช้ SID ของกลุ่ม จึงไม่ขึ้นกับภาษาของ Windows) ตามด้วย `icacls <dir>\* /reset /T`
   writers = account ที่รัน setup + `-AllowUser` + user ของ engine แบบ logon ที่กำลังติดตั้ง + user ของ task logon อื่น ๆ ที่มีอยู่แล้ว
   (`Get-LogonTaskUsers` ไม่นับ task ของคิวที่กำลังลงทะเบียนใหม่) ตัดตัวซ้ำด้วย SID engine แบบ logon รันในนาม user ของมันและต้องเขียน
   `orch.db` กับ `logs` ได้ ถ้าไม่ใส่ user ของ task อื่นไว้ การรัน setup ของคิวอื่นจะทำให้ engine นั้นเขียน DB ไม่ได้
   เพื่อให้ไฟล์ข้างในสืบทอดอย่างเดียว เหตุผล: โฟลเดอร์ใหม่ใต้ `C:\` สืบทอด `Authenticated Users: Modify` มา ทำให้ผู้ใช้ทั่วไปแก้ `orch.py`
   หรือเพิ่มงานใน `orch.db` ให้ engine แบบ boot รันในนาม SYSTEM ได้ (privilege escalation) ผลข้างเคียงคือผู้ใช้ที่ไม่มีสิทธิ์เขียนเปิด DB ไม่ได้
   (SQLite WAL ต้องเขียนไฟล์ `-shm` แม้แค่อ่าน) `uninstall` ไม่คืนสิทธิ์เดิม ทดสอบใน `test_11_install.test_install_acl`
   จากนั้น `Set-PrivateAcl` สร้าง `videos`, `screen`, `logs` และ `backup` แล้วตัดสิทธิ์อ่านของ Users ออก (เหลือ SYSTEM, Administrators = F, writers = M)
   เพราะวิดีโอและภาพสดอาจมีข้อมูลลูกค้า และต้องดูผ่านเว็บที่ตรวจสิทธิ์และบันทึก audit เท่านั้น ส่วน `logs\web.log` มีอีเมลของผู้ใช้เว็บ
   และ `backup` มีสำเนา `orch.db` ทั้งก้อน (`logs`/`backup` เพิ่ม 2026-11-29 ถ้าตั้ง `tools\backup_db.py` ให้เก็บที่อื่น ต้องตั้งสิทธิ์โฟลเดอร์นั้นเอง)
   `orch.db` เองยังอ่านได้โดย Users เพราะสืบทอดจากโฟลเดอร์ติดตั้ง (ดู security-check §8 ข้อ 6) ต้องรันทุกครั้งหลัง `Set-InstallAcl`
   เพราะ `/reset /T` ทำให้โฟลเดอร์ลูกกลับไปสืบทอดสิทธิ์ ทดสอบใน `test_11_install.test_private_acl_for_videos_and_screen`
5. `init` ซึ่งสร้าง DB ใหม่หรือ migrate schema เดิม
6. `install-startup --apply` ซึ่งใช้ `-Force` จึงแทนที่ task เดิมและ task กลับเป็น enabled จากนั้น `Start-ScheduledTask`
   แบบ logon จะส่ง `--user` เสมอ ค่าคือ `-User` หรือ `Get-SessionUser` (เจ้าของ `explorer.exe` ใน session เดียวกับ setup)
   เพราะ setup ที่ยกสิทธิ์ด้วยบัญชี admin อื่นตอน UAC ยังอยู่ใน session ของ user ที่นั่งหน้าจอ แต่ `$env:USERNAME` เป็นบัญชี admin
   ถ้าไม่มี `explorer.exe` (เช่นรันผ่าน remote shell) setup จะหยุดและให้ระบุ `-User` จากนั้นแสดง `Principal.UserId` ของ task ที่ได้
   แล้วรอไม่เกิน 30 วินาทีจน `engine_states()` บอกว่า running และตรวจว่า task มี `PT0S` และ trigger 2 ตัว
7. สร้าง shortcut ใน Desktop และ Start menu ของ all users (`pythonw.exe "<dir>\orch_gui.py" --db "<dir>\orch.db"`)
8. เพิ่มโฟลเดอร์ติดตั้งและโฟลเดอร์ Python ลง machine PATH โดยเขียน registry ตรง ๆ แบบ `REG_EXPAND_SZ` ที่ยังไม่ขยาย `%VAR%`
   (`setx` ตัด PATH ที่ยาวเกิน 1024 ตัวอักษร) แล้วส่ง `WM_SETTINGCHANGE`

**หน้าเว็บ (`-Web`, `-WebPort`)**
- ตรวจ `ORCH_WEB_TEAM`/`ORCH_WEB_AUD` ใน registry ระดับเครื่อง (`HKLM\...\Session Manager\Environment`) ก่อนแก้อะไร ถ้าไม่มีจะหยุดพร้อมบอกคำสั่ง `setx /M`
- ถ้ามี task `Orch Web` อยู่แล้ว (จะใส่ `-Web` หรือไม่ก็ตาม) จะ `Disable` + `Stop` ก่อนคัดลอกไฟล์ แล้วเปิดกลับหลังติดตั้ง เพื่อให้รันโค้ดใหม่
- `-Web` เรียก `install-startup --web --port <WebPort> --apply` แล้ว `Start-ScheduledTask` และรอไม่เกิน 15 วินาทีจน
  `http://127.0.0.1:<port>/api/state` ตอบ **401** (โหมด access ปฏิเสธ request ที่ไม่มี token แปลว่าทำงานและตรวจการล็อกอินอยู่)
  ถ้าได้ 200 จะเตือน เพราะแปลว่าไม่ได้ตรวจการล็อกอิน การอัปเดตที่ไม่ใส่ `-Web` ใช้ port จาก argument ของ task เดิม

**ตัวจับภาพ (`-Screen`, 2B)**
- ใช้ได้กับ `-Trigger logon` เท่านั้น (ไม่อย่างนั้นจะหยุดก่อนแก้อะไร) และตรวจ ffmpeg จาก `ORCH_FFMPEG` ระดับเครื่องหรือ PATH ของ admin
  ถ้าไม่พบจะ**เตือนเท่านั้น** เพราะ helper รันในนาม user ของ engine ซึ่ง PATH อาจต่างจาก admin
- ถ้ามี task `Orch Screen (<queue>)` อยู่แล้ว (จะใส่ `-Screen` หรือไม่ก็ตาม) จะ `Disable` + `Stop` ก่อนคัดลอกไฟล์ แล้วเปิดกลับหลังติดตั้ง
  helper ไม่มีขั้นหยุดแบบ graceful ผ่าน DB การหยุด task จึงฆ่า ffmpeg ด้วย (Job Object แบบ kill-on-close) และ helper ตัวถัดไปจะตัดสินไฟล์ที่ค้าง
- `-Screen` เรียก `install-startup --screen --queue <Queue> --user <user ของ engine> --apply` แล้ว `Start-ScheduledTask`
  และรอไม่เกิน 15 วินาทีจน `screen_helper_states()` บอกว่า running ถ้าไม่ทำงานจะเตือนให้ดู `logs\screen-<queue>.log`
- `robocopy` ยกเว้น `videos` และ `screen` ด้วย และ helper ใช้ ACL ของโฟลเดอร์ติดตั้งที่ให้ user ของ engine แบบ logon เขียนได้อยู่แล้ว

ทุกขั้นถูกบันทึกด้วย `Start-Transcript` ลง `<dir>\logs\setup-<เวลา>.log` ส่วน output ของโปรแกรมภายนอกส่งผ่าน pipeline เพื่อให้ถูกบันทึกด้วย
ถ้าล้มระหว่างอัปเดต จะ enable และ start task เดิมกลับให้ (engine, `Orch Web` และ `Orch Screen (<queue>)`)

`uninstall.ps1` จัดการเฉพาะ task (`Orch Screen (*)`, `Orch Engine (*)` และ `Orch Web`) และ shortcut ที่อ้างถึงโฟลเดอร์ของตัวเองเท่านั้น จึงไม่กระทบ Orch ที่ติดตั้งไว้ที่อื่น
ถ้าคิวไหนมีตัวจับภาพ คำสั่งติดตั้งกลับที่แนะนำจะมี `-Screen` ต่อท้าย ส่วนโฟลเดอร์ `videos` จะไม่ถูกลบ
มันจะหยุด engine แบบปลอดภัย, ลบ task, ไอคอน (ทุกชื่อที่เปิด `orch_gui.py` ของโฟลเดอร์นั้น) และ PATH ของโฟลเดอร์นั้น
แต่ไม่ลบโฟลเดอร์และ `orch.db` โดยบันทึก log ไว้ที่ `<dir>\logs\uninstall-<เวลา>.log`
(ไม่เอาโฟลเดอร์ Python ออกจาก PATH เพราะโปรแกรมอื่นอาจใช้)
`package.bat` ใช้ `git archive HEAD` จึงได้เฉพาะไฟล์ที่ commit แล้ว

## 16. ค่าคงที่และ exit code

| ค่าคงที่ | ค่า | ความหมาย |
|---|---|---|
| `LOG_MAX_LINES` / `LOG_MAX_CHARS` | 5000 / 2000 | จำนวนบรรทัด output สูงสุดต่อรอบ / จำนวนตัวอักษรสูงสุดต่อบรรทัด |
| `MONITOR_INTERVAL` | 0.25 s | รอบของ monitor loop |
| `HEARTBEAT_EVERY` | 5 s | ความถี่ในการอัปเดต heartbeat ของ run |
| `CANCEL_CHECK_EVERY` | 2 s | ความถี่ในการตรวจ `cancel_requested` |
| `POSIX_KILL_GRACE` | 3 s | เวลารอระหว่าง SIGTERM กับ SIGKILL |
| `MISSED_GRACE_SEC` | 90 s | ช้าไม่เกินนี้ถือว่ายังตรงเวลา |
| `MISSED_CAP` | 1000 | จำนวนรอบที่พลาดสูงสุดที่จะไล่คำนวณ |
| `PRUNE_DEFAULT_DAYS` | 30 | อายุประวัติการรันก่อนถูกลบ |
| `LOCK_STALE_SEC` | 30 s | heartbeat ของ lock เก่ากว่านี้ถือว่า engine ตายแล้ว |
| `SchedulerThread.TICK` / `PRUNE_EVERY` | 1 s / 3600 s | ความถี่ของ scheduler / prune |
| `EXEC_MAX_ROWS` / `HTTP_MAX_BODY_CHARS` | 200 / 4000 | แถว SQL ที่พิมพ์ต่อชุด / ความยาว body ของ http ที่ log |
| `SCREEN_STALE_SEC` / `SCREEN_HEARTBEAT_EVERY` | 30 s / 5 s | heartbeat ของ screen helper เก่ากว่านี้ถือว่าไม่ทำงาน / ความถี่ heartbeat |
| `VIDEO_FPS` | 5 | frame ต่อวินาทีของวิดีโอ (F4) |
| `VIDEO_MIN_FREE_MB` | 2000 MB | ดิสก์ว่างน้อยกว่านี้จะไม่อัด |
| `VIDEO_DAYS_DEFAULT` | 7 วัน | อายุของวิดีโอที่เก็บไว้ ถ้าไม่ได้ตั้ง `ORCH_VIDEO_DAYS` |
| `VIDEO_EXTRA_SEC` / `VIDEO_NO_TIMEOUT_SEC` | 60 s / 4 ชั่วโมง | ความยาวสูงสุด = timeout ของ Job + 60 วินาที และใช้ 4 ชั่วโมงแทน timeout ของ Job ที่ไม่จำกัดเวลา (0) |
| `VIDEO_STOP_GRACE` | 5 s | เวลารอ ffmpeg ปิดไฟล์หลังส่ง `q` ก่อนจะ kill |
| `VIDEO_EXPIRE_EVERY` | 3600 s | ความถี่ของการลบวิดีโอตามอายุ |
| `LIVE_WATCH_SEC` | 30 s | คำขอภาพสดแต่ละครั้งเปิดภาพสดไว้นานเท่านี้ |
| `DENIED_AUDIT_EVERY` | 60 s | การปฏิเสธแบบเดียวกัน (อีเมล + เป้าหมาย + ข้อความ) บันทึกใน `web_audit` ได้ไม่เกินหนึ่งแถวต่อช่วงนี้ |
| `DENIED_AUDIT_MAX` | 10 | จำนวนแถว `denied` สูงสุดของอีเมลหนึ่งต่อ `DENIED_AUDIT_EVERY` ไม่ว่าเป้าหมายจะเป็นอะไร |
| `AUDIT_TARGET_MAX` | 200 ตัวอักษร | ความยาวสูงสุดของ `web_audit.target` (มาจาก URL เช่นชื่อ Job) |
| `WEB_SITES_MAX` | 20 | จำนวนเครื่องสูงสุดใน `ORCH_WEB_SITES` |
| `AUDIT_DAYS_DEFAULT` / `AUDIT_PRUNE_EVERY` (เว็บ) | 365 วัน / 3600 s | อายุของแถวใน `web_audit` ถ้าไม่ได้ตั้ง `ORCH_AUDIT_DAYS` / ความถี่ที่เว็บลบแถวเก่า |
| `LIVE_RETRY_SEC` | 30 s | เวลารอก่อนเปิด ffmpeg ของภาพสดใหม่ หลังจากมันจบเอง |
| `LIVE_FPS` / `LIVE_WIDTH` | 0.5 / 1280 px | ภาพสดอัปเดตทุก 2 วินาที / ความกว้างของภาพ |
| `ENGINE_RELAUNCH_MIN` | 5 นาที | ช่วงของ trigger ที่ทำซ้ำใน install-startup |
| `REFRESH_MS` / `RUNS_LIMIT` (GUI) | 2000 / 200 | ความถี่ refresh / จำนวน run ที่แสดง |

| Exit code | ความหมาย |
|---|---|
| 0 | สำเร็จ |
| 2 | input ผิด หรือหา job/run ไม่เจอ (`OrchError` และ error ของ argparse) รวมถึง `stop-engine` ที่ไม่มี engine รันอยู่ หรือ engine ไม่หยุดภายใน `--wait` และ `screen` ที่หา ffmpeg ไม่เจอ รันใน session 0 หรือ `ORCH_VIDEO_DAYS` ไม่ถูกต้อง และ `web` / `prune` ที่ `ORCH_AUDIT_DAYS` ไม่ถูกต้อง และ `web` ที่ `ORCH_WEB_SITES` ไม่ถูกต้อง |
| 3 | `engine` / `screen`: มี engine หรือ helper ของคิวนี้รันอยู่แล้ว |
| 4 | `engine` / `screen`: lock หรือแถวของ helper ถูกตัวอื่นยึดไประหว่างทำงาน |

## 17. การทดสอบ

- ใช้ `unittest` (stdlib) รันด้วย `python -m unittest discover -s tests -p "test_*.py"` (250 test ใช้เวลาประมาณ 2 นาที)
- `tests/helpers.py`: `DBTestCase` สร้างโฟลเดอร์ชั่วคราวและ `ORCH_DB` แยกให้แต่ละ test มี `cli()`, `start_engine()` (เปิด engine เป็น subprocess จริง),
  `stop_engine()` (CTRL_BREAK หรือ SIGTERM), `wait_until()` และ `py_cmd()`
- งานใน test ใช้ `sys.executable -c "..."` จึงรันได้ทุก OS
- test ของ GUI ขับ `App` โดยตรงโดยไม่เรียก `mainloop` และจะถูกข้ามถ้าไม่มีหน้าจอ
- ตัวแปรแวดล้อม: `ORCH_TEST_TMP` (เปลี่ยนโฟลเดอร์ชั่วคราว), `ORCH_STRESS=1` (เปิด stress test), `ORCH_STRESS_SECONDS`
- ตารางจับคู่ SPEC §9 #1–#13 กับชื่อ test อยู่ใน [README.md](../README.md#ทดสอบ)

| ไฟล์ | ครอบคลุม |
|---|---|
| `test_01_foundation` | schema, WAL, `tx`, connection ต่อ thread, snapshot ของ connection ที่เปิดนาน, time helpers |
| `test_02_schedule` | cron (`*/5`, คร่อมเดือนและปี, dom+dow OR, 29 ก.พ.), every, at |
| `test_03_jobs` | CRUD, validation, การตรวจ cycle, CLI create/query/change/delete/enable/disable |
| `test_04_queue` | ลำดับคิว, dedup, pause, cancel ตอน Pending |
| `test_05_executor` | build_command, การจับ output, จำกัดความยาว, timeout, kill tree (รวมโปรเซสหลานที่หลุด tree), cancel, heartbeat |
| `test_06_finalize` | retry/backoff, chain, config error, engine error |
| `test_07_scheduler` | missed policy, cap, at, startup, scheduler thread, prune |
| `test_08_engine` | engine subprocess: lock, recovery, shutdown, schedule ระหว่างงานยาว, Test Plan #2/#4/#7/#11 |
| `test_09_exec` | sql (sqlite) และ http (server ภายในเครื่อง) |
| `test_10_gui` | ตาราง, refresh ในที่เดิม, ปุ่ม, dialog |
| `test_11_install` | สคริปต์ install-startup, `--db`, ไฟล์ .bat, ภาษาไทยผ่าน cmd/PowerShell/Python, engine ผ่าน pythonw, setup/uninstall.ps1 (BOM, parse, ปฏิเสธเมื่อไม่ใช่ Administrator) |
| `test_12_stress` | lock contention (เฉพาะเมื่อตั้ง `ORCH_STRESS=1`): engine 3 คิว + poller แบบ GUI + CLI + เว็บ (process `web --no-auth` ที่ถูก poll แบบแท็บเบราว์เซอร์ และ operator ที่สั่งรัน/ยกเลิกผ่านโหมด access ด้วย JWT ทดสอบ) ตรวจว่าคิวยัง serial, ไม่มี `database is locked`, จำนวนคำสั่งเว็บตรงกับ `web_audit` และ `web.log` ไม่มี 500 · 2B: คิว `ui` มี engine + `orch.py screen` (ffmpeg ปลอมของ `test_17`) งานที่ล้มเหลวทุก 2 วินาทีและงานที่สำเร็จทุก 1 วินาที และ operator ขอภาพสดทุก 0.5 วินาที ตรวจว่าวิดีโอมีเฉพาะ run ที่ Dead (พร้อม log `kept`), ไม่มีไฟล์ `.rec` ค้าง, ภาพสดถูกลบ, ไม่มี ffmpeg ปลอมเหลือ และ `screen-ui.log` ไม่มี error ช่วงของ run ที่ใช้ตรวจ serial นับจากบรรทัด `run #N of` ถึง `finished:` (helper เขียน `screen recording kept` หลังงานจบ) และ test นี้รันบน Windows เท่านั้น |
| `test_13_backup` | `tools/backup_db.py`: ไฟล์ที่ได้ครบ, หา DB จาก `ORCH_DB`, เก็บ N ไฟล์ล่าสุด |
| `test_14_web_access` | Phase 2: migrate v2 → v3, `remote_run`, บทบาทเว็บ, กฎของ `web_enqueue`/`web_cancel` และ audit, CLI `web-user` |
| `test_15_web` | Phase 2 S2: เว็บโหมด `local` ผ่าน HTTP จริง (port สุ่ม): หน้าเว็บ + security header, `/api/state` ไม่ส่ง params, log + ขีดจำกัด 500 บรรทัด, input ผิดได้ 400/404, ทุก POST ได้ 403 โดยไม่มีอะไรเปลี่ยน, `orch.py web` ไม่ยอมเริ่มถ้าไม่ได้ตั้งค่า |
| `test_16_web_auth` | Phase 2 S3: ตรวจ JWT ด้วย RSA key ทดสอบ (สร้างใน test): ไม่มี token / ลายเซ็นปลอม / แก้ payload / alg อื่น / aud, iss ผิด / หมดอายุ / ไม่มี email ต้องได้ 401, cache และการดึง key ใหม่, header อีเมลอย่างเดียวไม่ผ่าน, viewer สั่งไม่ได้ (403 + audit), operator สั่งรันและยกเลิกได้, CSRF |
| `test_17_screen` | Phase 2B B1: migrate v3 → v4 และ v4 → v5 (ตาราง `screen_watcher`, index ของ `web_audit` ที่ query ใช้จริง), หา ffmpeg (`ORCH_FFMPEG` / PATH), ปฏิเสธ session 0, helper หนึ่งตัวต่อคิว (ยึดแถวที่ stale หรือ pid ตายแล้ว), CLI `screen` exit 2 / 3, heartbeat และหยุดด้วย CTRL_BREAK, `WinJob(kill_on_close=True)` ฆ่าลูกเมื่อเจ้าของตาย ส่วนค่าเริ่มต้นไม่ฆ่า · B2 (ใช้ ffmpeg ปลอม: สคริปต์ Python ที่เปิดผ่าน `.bat` บันทึก pid/argv และจบเมื่อได้ `q`): run ที่ Failed/Dead มีไฟล์และ log `screen recording kept`, Succeeded/Cancelled/กลับเป็น Pending ไม่มีไฟล์, ffmpeg ถูกหยุดด้วย `q`, helper ที่ถูก kill ทำให้ ffmpeg ตายตาม และ helper ตัวถัดไปตัดสินไฟล์ที่ค้าง, helper ที่เริ่มใหม่อัดส่วนที่ 2, ดิสก์เต็มได้ WARN ครั้งเดียว, ffmpeg ที่จบเองไม่ถูกเปิดซ้ำ, ลบไฟล์ตามอายุและของ run ที่ถูก prune, engine จริง: run ที่ Dead มีวิดีโอ ส่วน run ที่ Succeeded ไม่มี · B3: `screen_watch` ต่ออายุ 30 วินาที และมี audit `screen` หนึ่งแถวต่อการดูหนึ่งรอบของแต่ละคน (ดูต่อเนื่องนานกว่า 30 วินาทีก็ยังแถวเดียว), viewer ถูกปฏิเสธและมี audit `denied`, คิวที่ไม่มี helper ไม่ถูกเขียน, ภาพสดเปิดเฉพาะตอนที่มีคนดูและมีงานรัน, ปิดทันทีเมื่องานจบ และปิดภายในประมาณ 2 วินาทีหลัง `watch_until` หมด (ภาพถูกลบ), ภาพที่ค้างถูกลบ, ffmpeg ที่จบเองรอก่อนเปิดใหม่, helper จริงเปิดภาพสดและหยุด ffmpeg พร้อมลบภาพตอนหยุด |
| `test_11_install` (เพิ่มใน B4b) | สคริปต์ของ `--screen` (logon, ไม่มี SYSTEM, `screen --queue`), CLI `--screen` ปฏิเสธ `--trigger boot` และ `--web`, `setup.ps1` / `uninstall.ps1` ยังเรียก `--screen` / `Orch Screen` และยังเป็น UTF-8 BOM + CRLF ที่ parse ผ่าน |
| `test_18_web_screen` | Phase 2B B4: ผ่าน HTTP จริง (โหมด access ใช้ JWT ทดสอบ และโหมด `--no-auth`): ภาพสดตอบ 204 พร้อม `no-job`/`waiting`/`no-helper` หรือ 200 `image/jpeg` เมื่อภาพสด, ภาพเก่ากว่า 10 วินาทีได้ 204, audit `screen` หนึ่งแถว, viewer / ไม่มี header / ไม่ล็อกอิน / คิวที่ไม่มี / `--no-auth` ถูกปฏิเสธโดยไม่เปิดการจับภาพ, วิดีโอทั้งไฟล์ (200) และ Range หลายแบบ (206 ตรงช่วง), 416, หลายช่วงได้ทั้งไฟล์, audit `video` หนึ่งแถวต่อไฟล์, viewer 403 + `denied`, ไม่มีไฟล์ / `.rec.mp4` ได้ 404, `/api/state` ของ viewer ไม่มี `screen`/`videos`, CSP มี `img-src 'self' blob:` |

## 18. ส่วนที่เพิ่มหรือตีความจาก SPEC

| เรื่อง | พฤติกรรม | เหตุผล |
|---|---|---|
| ลบงานที่มีงานอื่นอ้างถึงใน `after_job` | ปฏิเสธ | SPEC ไม่ได้กำหนดไว้ และการปล่อยให้ chain ชี้ไปที่งานที่ไม่มีอยู่แย่กว่า |
| เปิดงานกลับหลัง disable | คำนวณ `next_run_at` ใหม่จากเวลาปัจจุบัน (ทั้ง `set_enabled` และ `update_job` เช่น checkbox ใน dialog ของ GUI) | ช่วงที่ปิดงานไว้ไม่ควรนับเป็นรอบที่พลาด |
| Windows Job Object | ใช้ร่วมกับ `taskkill` ตอน kill | ผู้ใช้อนุมัติหลังพบความเสี่ยงตาม §11 (โปรเซสหลานหลุดจาก tree) |
| Engine error | kill tree แล้ว finalize เป็นล้มเหลว | รักษาการรันทีละงาน (§2) |
| `stop-engine` + `engine_lock.stop_requested` (schema v2) | หยุด engine แบบ graceful ผ่าน DB | engine ที่ติดตั้งไว้ (pythonw) รับ signal ไม่ได้ ผู้ใช้อนุมัติแล้ว (เปลี่ยน data model §3) |
| Trigger ที่ทำซ้ำทุก 5 นาทีใน install-startup | เพิ่มจาก `-AtStartup`/`-AtLogOn` | restart-on-failure ไม่ครอบคลุม engine ที่ crash หรือถูก kill ผู้ใช้อนุมัติแล้ว |
| Engine lock ของ pid ที่ตายแล้วบนเครื่องเดียวกัน | ยึดต่อทันทีแม้ heartbeat ยังสด (§4 กำหนดให้รอ 30 วินาที) | sign out แล้ว login กลับเร็วทำให้ engine แบบ logon ไม่เริ่ม และต้องรอ trigger 5 นาที ผู้ใช้อนุมัติแล้ว |
| เปลี่ยน queue ของ job | ย้าย run ที่ยัง `Pending` ไปคิวใหม่ด้วย | ถ้าไม่ย้าย run อาจค้างอยู่ในคิวที่ไม่มี engine |
| `--desc ""` / ลบ description ใน GUI | ล้างค่าเป็น NULL | ทำแบบเดียวกับ `--after ""` |
| `--db` (global flag) | กำหนด DB ได้จาก command line | ให้ task ใน Task Scheduler อ้าง DB ไฟล์เดียวกันได้แน่นอน |
| http: userinfo ใน URL | แปลงเป็น Basic auth และตัดออกจาก log | urllib ไม่รองรับ userinfo และป้องกันรหัสผ่านหลุดลง log |
| `_Cursor.fetchone` ปิด cursor | ป้องกัน snapshot ค้าง | connection ที่เปิดนานต้องเห็นการเขียนจากโปรเซสอื่น |
| ไฟล์ `.bat` | ตัวเปิดโปรแกรมสำหรับผู้ใช้ | ผู้ใช้ขอเพิ่ม |
| `setup.bat` / `uninstall.bat` / `package.bat` | ติดตั้งแบบดับเบิลคลิกครั้งเดียว | ผู้ใช้ขอ (เลือกแทนการทำเป็น .exe ด้วย PyInstaller) |
| `tools/backup_db.py` | backup `orch.db` ทุกคืนผ่านงานใน Orch (MANUAL §10.6) | ผู้ใช้ขอก่อนขึ้น PROD ไม่เพิ่ม verb ใน `orch.py` |
| ชื่อไฟล์วิดีโอระหว่างอัด (2B) | `run-<id>-<n>.rec.mp4` แล้วเปลี่ยนชื่อเป็น `.mp4` เมื่อเก็บ (design §9.4 ใช้ชื่อ `.mp4` ตั้งแต่ต้น) | helper ที่เริ่มใหม่ต้องรู้ว่าไฟล์ไหนยังไม่ได้ตัดสิน และไม่ log `kept` ซ้ำ เว็บ (B4) จึงแสดงเฉพาะไฟล์ที่ตัดสินแล้ว |
| ความยาววิดีโอของ Job ที่ไม่จำกัดเวลา (2B) | ใช้ 4 ชั่วโมง + 60 วินาที แทน timeout + 60 | design §9.4 ไม่ได้กำหนดกรณี timeout 0 และถ้าไม่จำกัดความยาว ไฟล์อาจโตจนดิสก์เต็ม |
| filter `crop` ของวิดีโอ (2B) | ตัดความกว้างและความสูงให้เป็นเลขคู่ก่อนเข้ารหัส | libx264 กับ yuv420p ไม่รับขนาดภาพที่เป็นเลขคี่ (เช่นหน้าจอ RDP บางขนาด) |

## 19. ข้อจำกัดที่รู้

- ไม่รองรับ DST (เวลาท้องถิ่นแบบไม่มี timezone)
- การปิด engine แบบกะทันหัน (End task, kill หรือ reboot) ทำให้งานที่รันอยู่จบเป็น `engine lost` และโปรเซสของงานอาจค้างต่อ ต้องใช้ `stop-engine` ถ้าจะปิดแบบปลอดภัย
- DB ต้องอยู่บน local disk (WAL ใช้บน network share ไม่ได้)
- งานต้อง idempotent เพราะมี retry และการกู้คืน (`engine lost`)
- `sql` ไม่รองรับ `GO` และ `pyodbc` ยังไม่ได้ทดสอบกับ SQL Server จริง
- ใช้งานบน Windows เท่านั้น จึงไม่ได้ทดสอบบน Linux ตาม SPEC §10 (ผู้ใช้ตัดสินใจ 2026-10-26) โค้ดฝั่ง POSIX ยังมีอยู่แต่ไม่เคยรันจริง
- มีช่วงสั้น ๆ ระหว่าง `Popen` กับการใส่โปรเซสลงใน Job Object ถ้าโปรเซสลูกสร้างโปรเซสหลานในช่วงนั้นพอดี โปรเซสหลานนั้นจะอยู่นอก Job Object
- `kill_tree` ฆ่าได้เฉพาะโปรเซสที่เป็นลูกหลานของคำสั่งที่ Orch รัน งานที่ส่งต่อให้ service อื่นรัน (เช่น `UiRobot.exe execute` ซึ่ง `UiPath.Executor.exe` ถูกเปิดโดย UiPath service) จะยังทำงานต่อหลัง Cancel หรือ timeout (ดู MANUAL §4.7)
- ช่อง cron ยังไม่รองรับชื่อวันหรือชื่อเดือน (`MON`, `JAN`)
- ยังเปลี่ยนชื่องานไม่ได้ และยังไม่รองรับ dependency แบบรอหลายงาน (AND)
- ไม่อยู่ในขอบเขต Phase 1: การรันขนานในคิวเดียว, worker หลายเครื่อง, Web UI, credential store, การแจ้งเตือน, per-job run-as

## 20. เลื่อนไป Phase 2

Phase 1 ปิดเมื่อ 2026-10-26 ข้อ Acceptance (SPEC §10) ผ่านบน Windows ยกเว้น 2 ข้อที่ผู้ใช้ตัดสินใจไว้ คือไม่ทดสอบบน Linux
เพราะใช้งานบน Windows เท่านั้น และงานจริงที่ย้ายมามีแต่งาน RPA ยังไม่มีงาน SQL/HTTP ส่วนเรื่องต่อไปนี้เลื่อนไป Phase 2:

| เรื่อง | สถานะตอนปิด Phase 1 |
|---|---|
| setup.bat บนเครื่องที่ไม่มี Python (winget และ offline) | ยังไม่ได้ทดสอบ (เครื่องที่ติดตั้งจริงมี Python อยู่แล้ว) |
| ภาษาไทยในหน้า log ของ GUI | ใน `run_log` และ `orch logs` ถูกต้องแล้ว ยังไม่ได้ตรวจด้วยตาใน GUI |
| งาน `sql` กับ SQL Server จริงผ่าน `pyodbc` และงาน `http` จริง | มี test อัตโนมัติ (sqlite และ server ในเครื่อง) แต่ยังไม่มีงานจริง |
| แจ้งเตือนเมื่องานเป็น `Dead` (อีเมล, LINE, Teams) | ยังไม่มี ต้องเปิดดูใน GUI ทำเองได้ชั่วคราวด้วยงาน `--after-on failure` (MANUAL §6) |
| copy backup ของ `orch.db` ไปเก็บนอกเครื่อง | backup ทุกคืนในเครื่องทำงานแล้ว ส่วนการ copy ออกนอกเครื่องยังเป็นงานที่ผู้ใช้ต้องตั้งเอง (MANUAL §10.6.4) |
| Cancel/timeout ของงานที่ service อื่นเป็นคนรัน (เช่น UiPath Executor) | Orch หยุดได้แค่ `UiRobot.exe` (§19) |
| cron แบบชื่อวัน/เดือน, เปลี่ยนชื่องาน, dependency แบบรอหลายงาน (AND) | ยังไม่รองรับ (§19) |
| non-goal ของ Phase 1 ใน SPEC §1 | รันขนานในคิวเดียว, worker หลายเครื่อง, Web UI, credential store, per-job run-as |
