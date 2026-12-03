# Orch — Serial-Queue Job Orchestrator (Phase 1)

โปรแกรมตั้งเวลารันงานแทน Windows Task Scheduler มีทั้ง CLI สไตล์ `schtasks` (ส่งผลลัพธ์เป็น `--json` ได้) และ GUI
งานในคิวเดียวกันจะ **รันทีละงาน** ตามลำดับ priority มี retry, timeout พร้อม kill process tree, log ของทุกรอบการรัน
และ dependency แบบ chain

- Python 3.10+ (แนะนำ 3.12) **stdlib เท่านั้น** (`pyodbc` จำเป็นเฉพาะเมื่อใช้งานชนิด `sql` กับฐานข้อมูลที่ไม่ใช่ sqlite)
- เก็บข้อมูลใน SQLite ไฟล์เดียว `orch.db` (โหมด WAL)
- ไม่มี Windows Service ของตัวเอง: ใช้ Task Scheduler เพื่อเปิด engine ตอน boot หรือตอน logon เท่านั้น (ดู [การเปิด engine อัตโนมัติ](#การเปิด-engine-อัตโนมัติ-windows))

## ไฟล์ในโปรเจกต์

| ไฟล์ | หน้าที่ |
|---|---|
| `orch.py` | core + engine + CLI |
| `orch_gui.py` | GUI (tkinter) |
| `start_orch.bat` | เปิด engine ของคิว `default` ในหน้าต่างของมันเอง แล้วเปิด GUI (**ดับเบิลคลิกไฟล์นี้เพื่อเริ่มใช้งาน**) |
| `orch_gui.bat` | เปิดเฉพาะ GUI |
| `orch_engine.bat [QUEUE]` | รัน engine ของคิวที่ระบุในหน้าต่างนี้ (Ctrl+C เพื่อหยุด) |
| `orch.bat` | ตัวเรียก CLI ใช้ `orch query` แทน `python orch.py query` ได้ |
| `setup.bat` / `setup.ps1` | **ติดตั้งหรืออัปเดตแบบดับเบิลคลิกครั้งเดียว** (ดูหัวข้อติดตั้ง) |
| `update.bat` / `update.ps1` | อัปเดตเครื่องที่มี Orch อยู่แล้วทุกคิวในรอบเดียว: backup, รองานที่รันอยู่, รัน `setup.ps1` ทีละคิว แล้วตรวจผล (MANUAL §1.3) |
| `uninstall.bat` / `uninstall.ps1` | ถอนการติดตั้ง (เก็บข้อมูลไว้) |
| `package.bat` | สร้างไฟล์ zip สำหรับส่งไปติดตั้งเครื่องอื่น (`dist\Orch-<วันที่>.zip`) |
| `tools/backup_db.py` | สคริปต์ backup `orch.db` สำหรับตั้งเป็นงานใน Orch (ดู MANUAL §10.6) |
| `tests/` | ชุดทดสอบ (`unittest`) |
| `docs/MANUAL.md` | **คู่มือการใช้งานและการตั้งค่า** (ติดตั้ง, สร้างงาน, schedule, ตัวเลือก, engine, แก้ปัญหา) |
| `docs/TECHNICAL.md` | **เอกสารทางเทคนิค** (สถาปัตยกรรม, data model, การทำงานภายใน, การทดสอบ) |

## ติดตั้ง

**แตก zip แล้วดับเบิลคลิก `setup.bat`** จากนั้นกด Yes ที่หน้าต่าง UAC ครั้งเดียว สคริปต์จะทำให้ทั้งหมด:

- ลง Python 3.12 แบบ all users ถ้ายังไม่มี Python 3.10 ขึ้นไปที่ติดตั้งให้ทุกคน (ใช้ winget หรือตัวติดตั้งที่วางไว้ข้าง ๆ)
- ติดตั้ง `pyodbc` ให้ทั้งเครื่อง
- คัดลอกไฟล์ไปที่ `C:\Orch` แล้วสร้างฐานข้อมูล
- จำกัดสิทธิ์ `C:\Orch` ให้เขียนได้เฉพาะ SYSTEM, Administrators และ account ที่รัน setup (เพิ่มคนอื่นด้วย `-AllowUser`)
- ลงทะเบียน engine ของคิว `default` ให้เปิดเองตอนบูต แล้วสั่งเริ่มทันที
- สร้างไอคอน **Orch** บน Desktop และใน Start menu (เปิด GUI)
- เพิ่ม `C:\Orch` ลง PATH ของเครื่อง เพื่อให้พิมพ์ `orch query` ได้จากทุกโฟลเดอร์

ตอนจบสคริปต์จะสรุปผลให้ และบันทึก log ไว้ที่ `C:\Orch\logs\setup-<เวลา>.log`

- **อัปเดตเวอร์ชัน:** แตก zip เวอร์ชันใหม่แล้วรัน `setup.bat` ทับ สคริปต์จะหยุด engine แบบปลอดภัยก่อน (`stop-engine`) แล้วคัดลอกไฟล์
  โดยไม่แตะ `orch.db` และ log จึงได้งานและประวัติเดิมครบ
- **ตัวเลือก:** `setup.bat -InstallDir D:\Orch`, หรือเพิ่มคิวสำหรับ UI automation ด้วยการ login เป็น user ของ robot
  แล้วดับเบิลคลิก **`setup-ui.bat`** (เท่ากับ `setup.bat -Queue ui -Trigger logon`)
  แบบ logon จะลงทะเบียนให้ **user ที่ login อยู่ตอนรัน setup** (ไม่ใช่บัญชี admin ที่กรอกตอน UAC) หรือระบุเองด้วย `-User DOMAIN\rpa`
  user นั้นไม่ต้องเป็น admin และได้สิทธิ์เขียน `C:\Orch` อัตโนมัติ (คงไว้แม้รัน setup ของคิวอื่นภายหลัง)
- **เครื่องที่ไม่มีอินเทอร์เน็ต:** วาง `python-3.12.x-amd64.exe` (จาก python.org) และ `pyodbc-*-cp312-*-win_amd64.whl` ไว้ข้าง `setup.bat` ก่อนรัน
- **ถอนการติดตั้ง:** ดับเบิลคลิก `C:\Orch\uninstall.bat` ซึ่งจะลบ task, ไอคอน และ PATH แต่ **เก็บ `C:\Orch` และ `orch.db` ไว้**
  (ติดตั้งกลับแล้วได้งานเดิมคืน ถ้าไม่ต้องการข้อมูลแล้วให้ลบโฟลเดอร์เอง)
- **สร้าง zip ไปติดตั้งเครื่องอื่น:** commit ให้เรียบร้อยแล้วรัน `package.bat` (ต้องมี git)

### ติดตั้งเอง (ไม่ใช้ setup.bat)

1. ติดตั้ง Python 3.10 ขึ้นไป (แนะนำ 3.12) โดยเลือก "Install for all users" และ "Add python.exe to PATH"
   (engine ที่รันในนาม SYSTEM ต้องเข้าถึง Python และ `pyodbc` ได้ ห้ามติดตั้งแบบรายผู้ใช้หรือ `pip install --user`)
2. คัดลอกโฟลเดอร์นี้ไปไว้บน **local disk** (ห้ามไว้บน network share เพราะ SQLite WAL ใช้บน share ไม่ได้)
3. `python orch.py init`
4. (ถ้าใช้ `sql` กับ SQL Server) `pip install pyodbc` ใน prompt แบบ Administrator และติดตั้ง ODBC Driver for SQL Server
5. ลงทะเบียน engine ด้วย `install-startup` (ดู[การเปิด engine อัตโนมัติ](#การเปิด-engine-อัตโนมัติ-windows))

ค่าเริ่มต้น DB คือ `orch.db` ข้างไฟล์ `orch.py` เปลี่ยนได้ด้วย `--db PATH` (ใส่ก่อนคำสั่ง) หรือตัวแปร `ORCH_DB`
log ของ engine อยู่ที่ `logs\engine-<queue>.log` ข้างไฟล์ DB

## เริ่มใช้งานเร็ว

```cmd
python orch.py create hello --type command --command "echo hello" --every 5m
python orch.py create nightly --type python --file C:\jobs\etl.py --cron "0 2 * * *" --retry 2 --timeout 1800
python orch.py create report --type powershell --file C:\jobs\report.ps1 --after nightly
python orch.py engine --queue default        :: หรือดับเบิลคลิก orch_engine.bat
python orch.py run hello                     :: สั่งรันทันที
python orch.py runs
python orch.py logs 12 --follow
```

### ตัวอย่างใน PowerShell

```powershell
$jobs = python orch.py query --json | ConvertFrom-Json
$jobs | Select-Object name, job_type, queue, next_run_at

python orch.py runs --status Dead --limit 20 --json | ConvertFrom-Json |
    Format-Table id, job_name, attempt, finished_at, error

python orch.py create api-ping --type http --url https://example.com/health --expect "200,204" --every 1m
python orch.py create load-sales --type sql --conn env:SALES_DB --query-file C:\sql\load.sql --cron "30 1 * * *"
```

## ชนิดงาน (`--type`) และ params

ใส่ params ได้ 2 แบบ: ใส่ทีละ flag (`--command`, `--file`, `--args`, `--cwd`, `--conn`, `--query`, `--query-file`, `--url`,
`--method`, `--body`, `--header k:v`, `--expect`) หรือใส่ทั้งก้อนด้วย `--params '<JSON>'` ถ้าใส่ทั้งสองแบบ ค่าจาก flag จะทับ `--params`
ทุกชนิดรองรับ `env` (object) และ `cwd` ด้วย

| ชนิด | params | หมายเหตุ |
|---|---|---|
| `command` | `command`, `cwd?`, `env?`, `encoding?` | รันผ่าน shell (`cmd.exe`) และ decode output ด้วย OEM code page ของเครื่อง (เครื่องภาษาไทยคือ `cp874`) |
| `powershell` | `file` + `args?` หรือ `command` | เรียกด้วย `-NoProfile -NonInteractive -ExecutionPolicy Bypass` |
| `python` | `file`, `args?` | ใช้ interpreter ตัวเดียวกับที่รัน engine พร้อม `-u` และ `PYTHONIOENCODING=utf-8` |
| `sql` | `conn`, `query` หรือ `query_file` | `conn` เป็น `env:VAR` (แนะนำ), `sqlite:<path>` หรือ ODBC connection string; commit เมื่อสำเร็จ rollback เมื่อ error; **ไม่รองรับ `GO`** |
| `http` | `url`, `method?`, `headers?`, `body?`, `expect?`, `timeout?` | `expect` เช่น `"200,201"`, `"2xx"` หรือ `"200-299"` (ค่าเริ่มต้นคือ 2xx); ถ้า `body` เป็น JSON object จะส่งเป็น JSON |

ทุกงานรันเป็น child process เสมอ งาน `sql`/`http` รันผ่าน `orch.py _exec <type>` และส่ง params ผ่านตัวแปร
`ORCH_PARAMS` ไม่ผ่าน command line; Orch จะไม่พิมพ์ connection string ลง log และ log ของ `http` แสดง URL
โดยตัด query string และ `user:password@` ออก (ถ้าใส่ `user:password@` ใน URL จะส่งเป็น Basic auth ให้)

## Schedule

ใส่ได้หลาย schedule ต่อ job: `--cron`, `--every`, `--at` ใส่ซ้ำได้ และมี `--startup` (ใน GUI ใส่บรรทัดละหนึ่งรายการ)

| ชนิด | ตัวอย่าง | หมายเหตุ |
|---|---|---|
| cron | `*/5 * * * *`, `0 8 * * 1-5`, `0 0 1,15 * *` | 5 ช่อง `m h dom mon dow`; dow 0 และ 7 = อาทิตย์; ถ้าระบุทั้ง dom และ dow จะนับแบบ OR |
| every | `30s`, `10m`, `2h`, `1d`, `90` | รอบถัดไปนับจากเวลารอบก่อนหน้า เวลาจึงไม่เลื่อนสะสม |
| at | `2026-10-01 08:00` | รันครั้งเดียว ถ้าเป็นเวลาในอดีตจะ error |
| startup | — | รันเมื่อ engine ของคิวนั้นเริ่มทำงาน |

**รอบที่พลาด** (engine ปิดอยู่ หรือเครื่องดับ): รอบที่ช้าไม่เกิน 90 วินาทีนับว่าตรงเวลาและรันเสมอ ส่วนรอบที่ช้ากว่านั้นทำตาม `--missed`:
`skip` (ไม่รัน), `run_once` (ค่าเริ่มต้น: รันแค่รอบล่าสุด) หรือ `run_all` (รันทุกรอบ ต้องใช้คู่กับ `--dedup allow`
มิฉะนั้น dedup จะตัดรอบที่เกินทิ้ง)

## พฤติกรรมของคิว

- **1 engine ต่อ 1 queue** และรันทีละงาน ลำดับการหยิบงานคือ `priority` มากก่อน → `scheduled_at` → ลำดับที่เข้าคิว
- **dedup** (`--dedup`): `skip` (ค่าเริ่มต้น: ถ้ามีงานเดียวกันรออยู่แล้ว รอบใหม่จะถูกบันทึกเป็น `Skipped`), `coalesce` (แทนที่ตัวที่รออยู่ด้วยรอบใหม่),
  `allow` (เข้าคิวเสมอ); การสั่งรันเอง (Run now) และการ retry ไม่ผ่าน dedup
- **retry**: `--retry N --retry-delay S --backoff B` รอบที่ n จะรอ `S × B^(n-1)` วินาที ระหว่างรอ งานอื่นแซงคิวได้
  สถานะ `Failed` หมายถึงล้มเหลวแต่ยังจะ retry ต่อ ส่วน `Dead` หมายถึงหมดสิทธิ์ retry แล้ว
- **timeout** (`--timeout`, 0 = ไม่จำกัด) และ **cancel** (`orch end RUN_ID`): kill ทั้ง process tree ด้วย `taskkill /T /F`
  แล้วตามด้วย Windows Job Object ซึ่งเก็บทุกโปรเซสที่งานสร้างไว้ จึงฆ่าโปรเซสหลานที่หลุดจาก tree ได้ (กรณีตัวกลางจบไปก่อน เช่น .bat ที่ใช้ `start`)
  Job Object ใช้ตอนสั่ง kill เท่านั้น: งานที่จบปกติหรือ engine ที่ตายไป จะไม่ทำให้โปรเซสที่เหลืออยู่ถูกฆ่า
- **chain**: `--after A --after-on success|failure|always` เมื่อ A จบเป็น `Succeeded`/`Dead` งานนี้จะเข้าคิว (อยู่คนละ queue ได้)
- **pause/resume** คิว: งานที่รันอยู่จะรันต่อจนจบ แต่ engine จะไม่หยิบงานใหม่
- **ปิด engine อย่างปลอดภัย** (`orch stop-engine --queue Q`, ปุ่ม Stop engine ใน GUI, Ctrl+C / CTRL_BREAK): kill งานที่รันอยู่
  แล้วคืนกลับเป็น `Pending` (ไม่นับเป็น attempt ที่ล้มเหลว) ส่วนการกด End ใน Task Scheduler, kill ใน Task Manager หรือการ reboot
  เป็นการ **ปิดแบบกะทันหัน** ซึ่งให้ผลเหมือน engine ตาย (ดูข้อถัดไป)
- **engine ตายกะทันหัน**: เมื่อเปิดใหม่ งานที่ค้างเป็น `Running` จะถูกตั้งเป็นล้มเหลว (`engine lost`) แล้ว retry ตามกติกา
  ถ้าโปรเซสเดิมยังไม่ตาย จะมี WARN ให้ตรวจสอบด้วยตนเอง (Orch จะไม่ kill ให้ เพราะเลข pid อาจถูกนำไปใช้ซ้ำกับโปรเซสอื่น)
- ประวัติการรันที่เก่ากว่า 30 วันจะถูกลบทุกชั่วโมง หรือสั่งเองด้วย `orch prune --days N`

## คำสั่ง CLI

`init`, `create`, `change` (แก้เฉพาะ flag ที่ระบุ; ถ้าระบุ schedule flag ใด ๆ จะแทนที่ schedule ทั้งชุด; `--after ""` = ล้าง chain),
`query [NAME] [--json]`, `run NAME`, `runs [--queue Q] [--status S] [--job NAME] [--limit N] [--json]`, `end RUN_ID`,
`logs RUN_ID [--follow]`, `enable`/`disable`/`delete NAME`, `pause`/`resume [--queue Q]`, `prune --days N`,
`engine --queue Q [--poll 1.0]`, `stop-engine [--queue Q] [--wait SEC]`, `install-startup --queue Q --trigger boot|logon [--user U] [--apply]`
ดูรายละเอียดด้วย `python orch.py <คำสั่ง> --help`; exit code 2 = input ผิดหรือหา job ไม่เจอ (รวมถึง `stop-engine` ที่ไม่มี engine รันอยู่ หรือ engine ไม่หยุดภายในเวลาที่กำหนด),
3 = มี engine ของคิวนี้รันอยู่แล้ว, 4 = lock ของ engine ถูก engine อื่นยึดไประหว่างทำงาน

## GUI

ดับเบิลคลิก `orch_gui.bat` (หรือ `python orch_gui.py [--db PATH]`)
- **แถบบน**: สถานะ engine ของแต่ละคิวและการ pause
- **แท็บ Jobs**: New / Edit / Run now / Enable-Disable / Delete
- **แท็บ Queue / Runs**: 200 รายการล่าสุด กรองตามสถานะหรือ queue ได้ มี Cancel / Pause / Resume / Stop engine และดับเบิลคลิกเพื่อดู log
- **แท็บ Log**: ถ้างานยังรันอยู่ log ใหม่จะต่อท้ายเอง
- GUI รีเฟรชทุก 2 วินาที และต้องเปิด engine แยกต่างหาก งานถึงจะรันจริง

## การเปิด engine อัตโนมัติ (Windows)

ใช้ Task Scheduler **เป็นแค่ตัวเปิด engine** (หนึ่ง task ต่อหนึ่ง queue) โดยสร้างด้วย `Register-ScheduledTask`
ซึ่งตั้ง `ExecutionTimeLimit = 0` ได้ (task ที่สร้างด้วย `schtasks` จะถูกหยุดหลัง 72 ชั่วโมงตามค่าเริ่มต้น)
ตั้งให้ restart ทุก 1 นาทีได้สูงสุด 999 ครั้ง, `IgnoreNew` และ `StartWhenAvailable` และมี trigger ที่สองซึ่งเปิด engine ซ้ำ **ทุก 5 นาที**
(restart-on-failure ของ Task Scheduler ไม่ครอบคลุมกรณี engine crash หรือถูก kill) ถ้า engine ยังรันอยู่ การเปิดซ้ำจะถูกข้าม (`IgnoreNew` และ engine lock)
ดังนั้น engine ที่ตายจะกลับมาภายในไม่เกิน 5 นาที

```cmd
python orch.py install-startup --queue default --trigger boot          :: พิมพ์สคริปต์ออกมาให้ตรวจก่อน
python orch.py install-startup --queue default --trigger boot --apply  :: ลงทะเบียนจริง (ต้องเปิด prompt แบบ Administrator)
python orch.py install-startup --queue ui --trigger logon --apply
```

- `boot`: เริ่มตอนเปิดเครื่องในนาม `SYSTEM` (หรือ `--user DOMAIN\svc` ซึ่งจะถามรหัสผ่านตอนรันสคริปต์ และไม่เก็บรหัสผ่านไว้ในสคริปต์)
  รันได้แม้ไม่มีใคร login **ห้ามใช้กับงาน UI automation**
- `logon`: เริ่มเมื่อ user login และรันใน session ของ user ใช้กับคิวสำหรับงาน UI automation
  (เครื่องต้องตั้ง auto-login และห้าม lock หน้าจอ) ควรแยกงานประเภทนี้ไว้คิวของตัวเอง
- **สิทธิ์ของงาน**: ทุกงานในคิวรันด้วยสิทธิ์ของ account ที่เปิด engine ของคิวนั้น ถ้าต้องการหลาย account ให้แยกคิวและแยก engine
- engine ที่ Task Scheduler เปิดใช้ `pythonw.exe` จึงไม่มีหน้าต่าง console ให้ดู log ที่ `logs\engine-<queue>.log`
- **หยุด engine ที่ติดตั้งไว้:** `orch stop-engine --queue Q` เป็นการหยุดชั่วคราว เพราะ trigger ที่ทำซ้ำจะเปิด engine ใหม่ภายใน 5 นาที
  ถ้าต้องการให้หยุดถาวร เช่น ตอนอัปเดต `orch.py` ให้สั่ง `Disable-ScheduledTask -TaskName 'Orch Engine (Q)'` ก่อน แล้วค่อย `stop-engine`
  จากนั้นเปิดกลับด้วย `Enable-ScheduledTask` และ `Start-ScheduledTask`
- **PATH ของ SYSTEM:** งาน `command` ของ engine ที่รันในนาม SYSTEM เห็นเฉพาะ PATH ระดับเครื่อง ให้ใส่ path เต็มของโปรแกรม
  (เช่น `"C:\Program Files\Python312\python.exe" C:\jobs\x.py`) หรือใช้งานชนิด `python` ซึ่งใช้ interpreter ตัวเดียวกับ engine เสมอ
- ยกเลิกด้วย `Unregister-ScheduledTask -TaskName 'Orch Engine (default)' -Confirm:$false`

## หน้าเว็บ (Phase 2 กำลังพัฒนา ยังไม่ผ่าน UAT)

`orch_web.py` เป็นหน้าเว็บสำหรับดูงานและให้ operator สั่งรันหรือยกเลิกงานจากมือถือหรือเบราว์เซอร์ โดยเรียกฟังก์ชันใน `orch.py` เท่านั้นแบบเดียวกับ GUI

- `python orch.py web --no-auth` ดูได้อย่างเดียวที่ `http://127.0.0.1:8765/` บนเครื่องเดียวกัน
- ใช้จากนอกเครื่อง: ผ่าน Cloudflare Tunnel + Cloudflare Access (Orch ตรวจ token ของ Access เอง) ตั้ง `setx /M ORCH_WEB_TEAM` / `ORCH_WEB_AUD` (บริษัทที่มีหลายเครื่องตั้ง `ORCH_WEB_SITES` เพื่อให้มีเมนูสลับเครื่อง ดู MANUAL §9.3.1)
  แล้ว `setup.bat -Web` ซึ่งลงทะเบียน task `Orch Web` ขั้นตอนทีละขั้นอยู่ใน `docs/MANUAL.md` §9.3
- สิทธิ์: `orch.py web-user operator EMAIL` สั่งรันและยกเลิกได้ คนอื่นที่ผ่าน Access เป็น viewer และสั่งรันได้เฉพาะ Job ที่เปิด `--remote-run`
- ทุกคำสั่งจากเว็บบันทึกไว้ ดูด้วย `orch.py web-user audit`
- ปิดหน้าเว็บ: `Disable-ScheduledTask 'Orch Web'; Stop-ScheduledTask 'Orch Web'` engine และงานไม่ได้รับผลกระทบ
- วิดีโอของงานที่ล้มเหลวและหน้าจอสดของคิว `ui` (Phase 2B ยังไม่ได้ลองกับ ffmpeg จริง): ติดตั้ง ffmpeg เอง (`winget install Gyan.FFmpeg`)
  แล้ว `setup-ui.bat -Screen` ซึ่งลงทะเบียน task `Orch Screen (ui)` ดูได้เฉพาะ operator บนหน้าเว็บ วิดีโอเก็บ 7 วัน (`ORCH_VIDEO_DAYS`)
  ปิดด้วย `Disable-ScheduledTask 'Orch Screen (ui)'; Stop-ScheduledTask 'Orch Screen (ui)'` รายละเอียดอยู่ใน `docs/MANUAL.md` §9.4
- ดูแลระบบหลังติดตั้ง (เจ้าของ, ตรวจสุขภาพ, backup, ปัญหาที่พบบ่อย, rollback): `docs/runbook.md` · ผลตรวจความปลอดภัย: `docs/security-check.md`
- **แจ้งปัญหา:** ติดต่อเจ้าของระบบตามที่กรอกไว้ใน `docs/runbook.md` §1 ส่วน bug ของโค้ดแจ้งที่ GitHub Issues ของ repo นี้

## ข้อจำกัดที่รู้

- **ไม่รองรับ DST**: เวลาทั้งหมดเก็บเป็นเวลาท้องถิ่นแบบ `YYYY-MM-DD HH:MM:SS` ไม่มี timezone (ประเทศไทยไม่มี DST)
- **DB ต้องอยู่บน local disk** ห้ามไว้บน network share
- **งานต้อง idempotent** (รันซ้ำได้โดยไม่เสียหาย) เพราะมี retry และมีการกู้คืนหลัง engine ตาย งานเดิมจึงอาจถูกรันซ้ำ
- **`sql` ไม่รองรับ `GO`** ถ้าต้องแบ่ง batch ให้แยกเป็นหลาย job แล้วต่อกันด้วย `--after`
- **connection string ควรใช้ `env:VAR`** อย่าใส่รหัสผ่านไว้ใน params ตรง ๆ เพราะ params เก็บเป็นข้อความธรรมดาใน `orch.db`
- **ภาษาไทยใน output ของ `cmd`/PowerShell** decode ด้วย OEM code page ถ้าเครื่องไม่ได้ตั้ง locale ภาษาไทย (OEM ไม่ใช่ `cp874`)
  ตัว `cmd`/PowerShell เองจะแสดงภาษาไทยไม่ได้ ถ้าโปรแกรมที่เรียกเขียน output เป็น UTF-8 ให้ใส่ `"encoding": "utf-8"`
  (หมายเหตุ: ใส่ `chcp 65001` ไว้ใน `command` เดียวกันแล้วตามด้วย `echo` ใช้ไม่ได้ เพราะ `cmd` ยังเขียน output ด้วย OEM code page)
- log ถูกจำกัดที่ 5,000 บรรทัดต่อรอบ และ 2,000 ตัวอักษรต่อบรรทัด
- ยังไม่รองรับการเปลี่ยนชื่อ job (chain อ้างถึงกันด้วยชื่อ) และลบ job ที่มี job อื่นอ้างถึงใน `--after` ไม่ได้
- Phase 1 ยังไม่มี: การรันขนานในคิวเดียว, worker หลายเครื่อง, Web UI, credential store, การแจ้งเตือน (อีเมล/LINE),
  dependency แบบรอหลายงาน (AND), และการกำหนด account รายงาน (per-job run-as)

## ทดสอบ

```cmd
python -m unittest discover -s tests -p "test_*.py"
set ORCH_STRESS=1 && python -m unittest discover -s tests -p "test_12_stress.py"   :: stress test (ประมาณ 40 วินาที)
```
test ของ engine เปิด `orch.py engine` เป็น subprocess จริง ใช้เวลาทั้งชุดประมาณ 1 นาที test ของ GUI จะถูกข้ามเมื่อไม่มีหน้าจอ
stress test (SPEC §11) เปิด engine 3 คิวพร้อมกัน มีตัวอ่านแบบ GUI ทุก 0.2 วินาที และสั่ง CLI เขียนซ้ำ ๆ แล้วตรวจว่าไม่มี `database is locked`,
ไม่มีงานในคิวเดียวกันรันซ้อนกัน และ output ไม่หาย (ตั้ง `ORCH_STRESS_SECONDS` เพื่อเปลี่ยนระยะเวลาได้)
นอกจากนี้ยังมีหน้าเว็บ และคิว `ui` ที่มีตัวจับภาพ (ใช้ ffmpeg ปลอม) ทำงานพร้อมกัน จึงรันได้บน Windows เท่านั้น

**ใช้งานบน Windows เท่านั้น:** Orch ใช้งานจริงและทดสอบบน Windows 10/11 เท่านั้น จึงไม่ทดสอบบน Linux (ผู้ใช้ตัดสินใจ 2026-10-26) โค้ดฝั่ง POSIX (`killpg`, `start_new_session`, SIGTERM) ยังมีอยู่แต่ไม่เคยรันจริง

| SPEC §9 | test |
|---|---|
| #1 ลำดับ priority / FIFO | `test_04_queue` `test_priority_order_and_fifo`, `test_08_engine` `test_priority_order_through_engine` |
| #2 retry + backoff | `test_06_finalize` `test_retry_backoff_then_dead`, `test_08_engine` `TestPlanThroughEngine.test_retry_backoff` |
| #3 timeout kill tree แล้วคิวเดินต่อ | `test_08_engine` `test_timeout_then_next_job`, `test_05_executor` `test_timeout_kills_process_tree` / `test_timeout_kills_orphaned_grandchild` |
| #4 chain | `test_06_finalize` `test_chain_*`, `test_08_engine` `TestPlanThroughEngine.test_chain` |
| #5 dedup skip / coalesce | `test_04_queue` `test_dedup_skip`, `test_dedup_coalesce` |
| #6 cancel งานที่รันอยู่ | `test_08_engine` `test_cancel_running_via_cli` |
| #7 missed schedule | `test_07_scheduler` `test_missed_policies`, `test_08_engine` `TestPlanThroughEngine.test_missed_policies_at_engine_start` |
| #8 engine ตาย (kill -9) แล้วเปิดใหม่ | `test_08_engine` `test_recovery_after_hard_kill` |
| #9 engine ซ้อน | `test_08_engine` `test_second_engine_refused` |
| #10 schedule fire ระหว่างงานยาว | `test_08_engine` `test_scheduler_thread_independent_of_worker` |
| #11 sql / http | `test_09_exec`, `test_08_engine` `TestPlanThroughEngine.test_sql_and_http` |
| #12 graceful shutdown | `test_08_engine` `test_graceful_shutdown_requeues` |
| #13 validation | `test_03_jobs` `test_validation_errors_leave_no_partial_job`, `test_cycle_detection` |

## Manual test checklist (Windows)

ส่วนที่ต้องทดสอบบนเครื่อง Windows จริง (ไม่อยู่ในชุด test อัตโนมัติ) ผลทดสอบเขียนไว้ใต้แต่ละข้อ:

- [ ] **setup.bat บนเครื่องใหม่** (หรือ Windows Sandbox) ที่ยังไม่มี Python ทั้งแบบมีอินเทอร์เน็ต (winget) และแบบ offline:
      ได้ไอคอน Orch, `orch query` ใช้ได้ในหน้าต่างใหม่ และแถบบนของ GUI แสดงว่า engine `default` กำลังทำงาน
      — ผ่านบางส่วน: ติดตั้งบนเครื่องทดสอบเครื่องใหม่ได้ (2026-10-07/08) แต่เครื่องนั้นมี Python 3.11 อยู่แล้ว ยังไม่ได้ทดสอบกรณีที่ไม่มี Python
- [x] **อัปเดตด้วย setup.bat ทับ**: งานและประวัติเดิมยังอยู่ และ engine log มี `stop requested (stop-engine)` ก่อน engine เริ่มใหม่
      — ผ่าน 2026-10-08 เครื่องทดสอบและเครื่องพัฒนา
- [x] **uninstall.bat**: task, ไอคอน และ PATH หายไป ส่วน `orch.db` ยังอยู่
      — ผ่าน 2026-10-07 เครื่องทดสอบ

- [x] **Boot task**: เปิด prompt แบบ Administrator แล้วสั่ง `install-startup --queue default --trigger boot --apply` จากนั้นดูผลว่า `ExecutionTimeLimit` เป็น `PT0S`
      และ `Triggers` เป็น 2 (สคริปต์แสดงทั้งสองค่าตอนจบ หรือดูด้วย `(Get-ScheduledTask 'Orch Engine (default)').Settings.ExecutionTimeLimit`)
      — ผ่าน 2026-10-08 เครื่องทดสอบ และ 2026-10-26 เครื่องพัฒนา
- [x] **รันได้โดยไม่มีคน login**: รีสตาร์ทเครื่องแต่ยังไม่ login แล้วตรวจจากเครื่องอื่นหรือ login ภายหลังว่า `logs\engine-default.log` มีบรรทัด `started`
      และงานที่ตั้ง `every: 1m` มีประวัติการรันช่วงก่อน login
      — ผ่าน 2026-10-26 เครื่องพัฒนา: บูตเสร็จ 11:41:23, engine เริ่ม 11:41:33, งาน `every 1m` รัน 11:41:34 ในนาม SYSTEM ก่อน login (11:42:10)
- [x] **สิทธิ์ของ SYSTEM**: engine ในนาม SYSTEM อ่าน/เขียน `orch.db` และโฟลเดอร์ `logs` ได้ และงานที่เรียกไฟล์ของ user ทำงานได้
      — ผ่าน 2026-10-26 เครื่องพัฒนา (งานที่เรียกสคริปต์ในโฟลเดอร์ของ user และงาน backup ที่เขียน `C:\Orch\backup`)
- [x] **Restart อัตโนมัติ**: kill `pythonw.exe` ของ engine ใน Task Manager แล้วดูว่าภายใน 5 นาที Task Scheduler เปิด engine ขึ้นใหม่
      และ run ที่ค้างอยู่ถูกตั้งเป็น `engine lost` แล้ว retry
      — ผ่าน 2026-10-26 เครื่องพัฒนา: kill 11:33:14 → engine กลับมา 11:35:00, run ที่ค้างเป็น `engine lost` แล้ว retry จน Succeeded
- [x] **stop-engine กับ engine ที่รันในนาม SYSTEM**: ระหว่างงานยาวรันอยู่ สั่ง `orch stop-engine` ต้องได้ `engine stopped`, งานกลับเป็น `Pending`
      และ engine log มี `stop requested (stop-engine)` จากนั้นภายใน 5 นาที engine ต้องกลับมาเองแล้วรันงานนั้นต่อ
      — ผ่าน 2026-10-26 เครื่องพัฒนา: งานกลับเป็น `Pending` (attempt ไม่เพิ่ม), engine กลับมาใน 52 วินาทีแล้วรันจน Succeeded
- [x] **ไม่ถูกหยุดที่ 72 ชั่วโมง**: ปล่อย engine รันต่อเนื่อง ≥ 72 ชั่วโมง ใน engine log ต้องไม่มีการ stop/start ในช่วงนั้น
      — ผ่าน เครื่องทดสอบ: engine `ui` รันต่อเนื่อง 2026-10-08 16:08 → 2026-10-20 14:17
- [x] **Logon task**: `install-startup --queue ui --trigger logon --apply` แล้ว logout/login ตรวจว่า engine ของคิว `ui` เปิดใน session ของ user
      และงาน UI automation (เช่น เปิด Notepad) มองเห็นหน้าต่างได้
      — ผ่าน 2026-10-08 เครื่องทดสอบ: engine `ui` รันในนาม user ของ robot (ไม่ใช่ admin) และงาน UiPath ทำงานได้
- [x] **Kill process tree**: งาน `.bat` ที่เปิดโปรแกรมลูกหลายชั้น เมื่อถูก timeout หรือ `end` ต้องไม่มีโปรเซสลูกค้างใน Task Manager
      — ผ่าน 2026-10-26 เครื่องพัฒนา (.bat → .bat → ping + powershell ทั้ง timeout และ `end`) ส่วนงาน UiPath ดูข้อจำกัดใน MANUAL §4.7
- [ ] **ภาษาไทย**: `echo` ภาษาไทยผ่าน `command`, `Write-Output` ผ่าน `powershell`, `print` ผ่าน `python` ต้องแสดงถูกต้องทั้งใน `orch logs` และ GUI
      — ผ่านบางส่วน 2026-10-26 เครื่องพัฒนา: ภาษาไทยใน `run_log` ถูกต้องทั้ง 3 แบบ (`orch logs`) ยังไม่ได้ตรวจใน GUI
- [x] **ย้ายงานจริง 3–5 งาน** (SQL / Script / HTTP) จาก Task Scheduler มาใช้ แล้วดูผลได้ครบทั้งใน GUI และ CLI
      — ผ่านเฉพาะงาน RPA (UiPath) 5 งานบนเครื่องทดสอบ ยังไม่มีงาน SQL/HTTP จริง
- [x] **ยกเลิก**: `Unregister-ScheduledTask` แล้ว engine ไม่เปิดเองอีกหลังรีสตาร์ท
      — ผ่าน 2026-10-26 เครื่องพัฒนา

### Phase 2B: วิดีโอและหน้าจอสด (B5 ใช้ ffmpeg จริง)

ทำบนเครื่องที่ไม่มี Comodo โดยล็อกอินเป็น user ของ robot ซึ่งติดตั้ง ffmpeg แล้ว (`winget install Gyan.FFmpeg`) และตั้งหน้าเว็บตาม MANUAL §9.3 ไว้แล้ว

- [x] **ติดตั้ง**: `setup-ui.bat -Screen` ต้องจบด้วย `ตัวจับภาพ : ทำงานอยู่` และ `logs\screen-ui.log` มี `screen helper for queue 'ui' started`
      — ผ่าน 2026-11-29 TEST-PC (อัปเดตจาก Phase 1 ตาม MANUAL §1.3, ffmpeg 9.1 Gyan full build)
- [x] **ไม่มี ffmpeg**: ตั้ง `ORCH_FFMPEG` ไปที่ไฟล์ที่ไม่มีอยู่ แล้ว `Start-ScheduledTask 'Orch Screen (ui)'` ต้องเห็น `not started: ORCH_FFMPEG ...` ใน `logs\screen-ui.log`
      — ผ่าน 2026-11-29 TEST-PC (ตั้งเป็นตัวแปรของ user ของ robot แทน `/M`): log ขึ้น `not started: ORCH_FFMPEG 'C:\\nope\\ffmpeg.exe' is not a file`
      task หยุดเอง ไม่มี `ffmpeg.exe` ค้าง engine `ui` ยังรันงานได้ตามปกติ (ไม่มีวิดีโอ) ลบตัวแปรแล้ว `Start-ScheduledTask` ตัวจับภาพกลับมาทำงาน
- [x] **วิดีโอของงานที่ล้มเหลว**: งานคิว `ui` ที่จบด้วย exit code 1 (เช่น `python -c "import time,sys; time.sleep(20); sys.exit(1)"`) ต้องได้ไฟล์ `videos\run-<id>-1.mp4`
      ที่เปิดด้วย Windows Media Player ได้ และเห็นหน้าจอตลอดช่วงที่งานรัน ส่วนงานที่สำเร็จต้องไม่มีไฟล์เหลือ
      — ผ่านบางส่วน 2026-11-28 TEST-PC (ffmpeg 9.1): engine `ui` + `orch.py screen` ที่รันเองใน session ที่ล็อกอิน (ไม่ผ่าน task)
      งานที่ Dead ได้ `run-1-1.mp4` เปิดได้ (ffprobe: h264 1920×1080, 8.2 วินาที) งานที่สำเร็จไม่มีไฟล์ ยังไม่ได้เปิดดูด้วยตา
      — ผ่าน 2026-11-29 TEST-PC ผ่าน task `Orch Screen (ui)`: งานที่ Dead ได้ `run-107-1.mp4` (h264 1920×1080, 20.4 วินาที)
      งานที่สำเร็จถูกลบ (`deleted recording ... (run Succeeded)`) ดูภาพที่วินาที 2, 10 และ 19 แล้วเห็นหน้าจอเปลี่ยนตามเวลา
      และ decode ทั้งไฟล์ไม่มี error (ไม่ได้เปิดด้วย Windows Media Player)
- [x] **ถูก kill กลางทาง**: ระหว่างงานยาวรันอยู่ `Stop-ScheduledTask 'Orch Screen (ui)'` ต้องไม่มี `ffmpeg.exe` ใน Task Manager ภายใน 5 วินาที
      แล้ว `Start-ScheduledTask` อีกครั้ง เมื่องานจบเป็น Failed ต้องได้ทั้ง `run-<id>-1.mp4` (ไฟล์ที่ถูก kill ต้องยังเล่นได้) และ `run-<id>-2.mp4`
      — ผ่านบางส่วน 2026-11-28 TEST-PC: ffmpeg ที่ถูก kill ตอน 5 วินาทีได้ไฟล์ที่เปิดได้ 4 วินาที (ffprobe) หลังแก้คำสั่งใน design §9.4
      (คำสั่งเดิมได้ไฟล์ 36 bytes ที่เปิดไม่ได้) ยังไม่ได้ลองผ่าน `Stop-ScheduledTask`
      — ผ่าน 2026-11-29 TEST-PC ผ่าน task: หลัง `Stop-ScheduledTask` ไม่มี `ffmpeg.exe` ภายใน 3 วินาที และ task กลับมาเองใน 140 วินาที
      งานที่ Dead ได้ `run-109-1.mp4` (9 วินาที ส่วนที่ถูก kill) และ `run-109-2.mp4` (27 วินาที) decode ได้ทั้งคู่
      ส่วนงานที่สำเร็จ ไฟล์ที่ค้างจากการ kill ถูกลบเมื่อตัวจับภาพกลับมา
- [ ] **ดูวิดีโอจากมือถือ**: เปิดหน้าเว็บผ่าน Tunnel ด้วยอีเมล operator แล้วกด **วิดีโอ 1** ต้องเล่นได้และเลื่อนไปช่วงกลางได้ทั้งบน iPhone (Safari) และ Android (Chrome)
- [ ] **หน้าจอสดจากมือถือ**: ระหว่างงานคิว `ui` รันอยู่ กด **ดูหน้าจอสด** ต้องเห็นภาพที่เปลี่ยนทุก 2 วินาที และ `orch.py web-user audit` มีแถว `screen` หนึ่งแถว
      — 2026-11-29 TEST-PC ผ่านจาก Chrome บนเครื่อง (Access จำลอง): เห็นหน้าจอจริงของเครื่อง มีแถว `screen` หนึ่งแถวต่อการดูหนึ่งครั้ง ยังไม่ได้ลองจากมือถือผ่าน Tunnel
- [x] **หยุดจับภาพเมื่อปิด**: ปิดภาพหรือปิดแท็บ แล้วภายใน 30 วินาทีต้องไม่มี `ffmpeg.exe` ตัวที่สองใน Task Manager และไฟล์ `screen\ui.jpg` ต้องหายไป
      — ผ่าน 2026-11-29 TEST-PC ด้วย Chrome บนเครื่อง (หน้าเว็บของ Orch ที่ติดตั้งจริงกับ DB จริง ใช้ key ของ Access จำลอง): ปิดแผงตอน 14:59:41
      ffmpeg ตัวที่สองหยุดและ `ui.jpg` หายตอน 15:00:11 ขณะงานยังรันอยู่ ffmpeg ที่อัดวิดีโอยังทำงานต่อ
- [ ] **viewer**: อีเมลที่ไม่ได้เป็น operator ต้องไม่เห็นส่วน "หน้าจอสด" และปุ่มวิดีโอ
      — 2026-11-29 TEST-PC (Access จำลอง): viewer ได้ 403 ทั้งวิดีโอ หน้าจอสด และสั่งรัน ไม่มี token หรือ token ปลอมได้ 401
      operator สั่งรัน Job ที่ไม่ได้เปิด Remote run ถูกปฏิเสธและมีแถว `denied` ยังไม่ได้ดูหน้าจอของ viewer ผ่าน Cloudflare จริง
- [ ] **ภาพเต็มขนาดและ CPU**: ภาพสดและวิดีโอบนจอ RDP ที่ความกว้างเป็นเลขคี่ (เช่น 1365 px) ต้องไม่ error ใน `logs\ffmpeg-ui.log`
      และ CPU ของ ffmpeg ที่ 5 fps ต้องไม่ทำให้ robot ช้าลงจนเห็นได้ (ถ้าช้า ให้ลด `VIDEO_FPS` เป็น 2)
      — วัดได้ 2026-11-28 TEST-PC (จอ 1920×1080): ffmpeg ใช้ CPU ประมาณ 17% ของ 1 core ยังไม่ได้วัดบนเครื่องที่รัน UiPath และยังไม่ได้ลองจอที่กว้างเป็นเลขคี่
- [ ] **RDP ถูกย่อหรือตัด**: บันทึกว่าภาพที่ได้เป็นสีดำหรือไม่ (ข้อจำกัดที่รู้อยู่แล้ว ตาม MANUAL §9.4)

## สถานะ

- **Phase 1** ปิดแล้วเมื่อ 2026-10-26 และใช้งานจริงบน Windows แล้ว ข้อที่ยังไม่ได้ทำและเรื่องที่เลื่อนไป Phase 2
  อยู่ใน [docs/TECHNICAL.md §20](docs/TECHNICAL.md#20-เลื่อนไป-phase-2)
- **Phase 2** (สั่งงานผ่านเว็บ) เขียนโค้ดเสร็จแล้วเมื่อ 2026-11-28 ทั้ง 2A (เว็บ: ดูสถานะ, สั่งรัน, ยกเลิก ผ่าน Cloudflare Access)
  และ 2B (วิดีโอของงานที่ล้มเหลวและหน้าจอสดของคิว `ui`) test ทั้งชุดผ่าน (241 test, skip 1) และ `ORCH_STRESS=1` ผ่าน
  ยังเหลือ: ติดตั้งบนเครื่องจริง, UAT ผ่าน Tunnel จากมือถือ, checklist ด้านบนที่ยังไม่ติ๊ก และ GATE B
  ดู [docs/design.md](docs/design.md), [docs/runbook.md](docs/runbook.md) และ [docs/security-check.md](docs/security-check.md)

## License

Apache License 2.0 ดูไฟล์ [LICENSE](LICENSE)
