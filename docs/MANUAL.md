# Orch — คู่มือการใช้งานและการตั้งค่า (User Manual)

คู่มือนี้อธิบายการติดตั้ง การสร้างและตั้งค่างาน การดูผล การดูแลระบบ และการแก้ปัญหา
ถ้าต้องการรายละเอียดการทำงานภายใน ดู [TECHNICAL.md](TECHNICAL.md)

---

## สารบัญ

1. [ติดตั้ง](#1-ติดตั้ง)
2. [เริ่มใช้งานใน 5 นาที](#2-เริ่มใช้งานใน-5-นาที)
3. [แนวคิดพื้นฐาน](#3-แนวคิดพื้นฐาน)
4. [สร้างงาน](#4-สร้างงาน)
5. [ตั้งเวลา (Schedule)](#5-ตั้งเวลา-schedule)
6. [ตัวเลือกของงาน](#6-ตัวเลือกของงาน)
7. [ดูผลการรัน](#7-ดูผลการรัน)
8. [จัดการงานและคิว](#8-จัดการงานและคิว)
9. [Engine และการเปิดอัตโนมัติ](#9-engine-และการเปิดอัตโนมัติ)
10. [การตั้งค่าระบบ](#10-การตั้งค่าระบบ)
11. [ใช้งานจาก PowerShell](#11-ใช้งานจาก-powershell)
12. [ย้ายงานจาก Windows Task Scheduler](#12-ย้ายงานจาก-windows-task-scheduler)
13. [แก้ปัญหา](#13-แก้ปัญหา)
14. [สรุปคำสั่ง](#14-สรุปคำสั่ง)

---

## 1. ติดตั้ง

> **ก่อนติดตั้ง: ตรวจโปรแกรมป้องกันไวรัส/ความปลอดภัย**
> โปรแกรมที่ sandbox โปรแกรมที่ไม่รู้จัก (เช่น Comodo Auto-Containment) จะทำให้ Orch ทำงานผิดแบบเงียบ ๆ:
> engine กับ GUI เห็นข้อมูลใน `orch.db` ไม่ตรงกัน, ยกเลิกงานหรือ timeout แล้ว `taskkill` ค้าง, Python ใช้ network ไม่ได้
> (`WSAStartup failed: error code 10107`) และ PowerShell ค้าง
> 1. ใน cmd แบบ Administrator สั่ง `fltmc` แล้วดูว่ามี filter ของ security software ตัวไหนบ้าง (เช่น `cesguard` = Comodo, `FortiShield` = FortiClient)
> 2. ถ้ามี ให้ IT ตั้ง exclusion ใน policy ให้ `python.exe` และ `pythonw.exe` ที่ Orch ใช้ (Comodo: เอา `python.exe` ออกจาก
>    Embedded Code Detection และเพิ่มกฎ Auto-Containment แบบ **Ignore** ไว้บนสุด แล้วสั่ง Reset Containment)
>    เครื่องที่ policy มาจาก Endpoint Manager แก้ในเครื่องเองไม่ได้ผล
> 3. ถ้าโฟลเดอร์ `C:\VTRoot` มีไฟล์ `orch.db*` แปลว่ามีโปรแกรม Orch ถูก sandbox อยู่

### 1.1 ติดตั้งด้วย setup.bat (แนะนำ)

1. แตกไฟล์ zip ของ Orch ไว้ที่ไหนก็ได้ (เช่น Downloads)
2. ดับเบิลคลิก **`setup.bat`** แล้วกด **Yes** ที่หน้าต่าง UAC
3. รอจนขึ้น `ติดตั้งเสร็จแล้ว` แล้วกดปุ่มใดก็ได้เพื่อปิดหน้าต่าง

สิ่งที่ setup ทำให้:
- หา Python 3.10 ขึ้นไปที่ติดตั้งให้ทุกคน (all users) ถ้าไม่มีจะลง Python 3.12 ให้ (Python ที่ติดตั้งแบบรายผู้ใช้จะไม่ถูกนับ เพราะ engine ที่รันในนาม SYSTEM ใช้ไม่ได้)
- ติดตั้ง `pyodbc` ให้ทั้งเครื่อง (ถ้าไม่สำเร็จจะเตือนแล้วติดตั้งต่อ งานอื่นยังใช้ได้ปกติ ยกเว้นงาน `sql` กับ SQL Server)
- คัดลอกโปรแกรมไปที่ `C:\Orch`, สร้าง `orch.db`, ลงทะเบียน engine ของคิว `default` แบบเปิดตอนบูต และสั่งเริ่มทันที
- จำกัดสิทธิ์ของ `C:\Orch`: เขียนได้เฉพาะ SYSTEM, Administrators และ account ที่รัน setup ผู้ใช้อื่นอ่านได้อย่างเดียว
  (engine รัน `orch.py` และงานใน `orch.db` ในนาม SYSTEM ถ้าใครเขียนโฟลเดอร์นี้ได้ ก็สั่งให้เครื่องรันอะไรก็ได้ในนาม SYSTEM)
- สร้างไอคอน **Orch** บน Desktop และใน Start menu สำหรับเปิด GUI
- เพิ่ม `C:\Orch` ลง PATH ของเครื่อง (เปิดหน้าต่าง cmd หรือ PowerShell ใหม่แล้วพิมพ์ `orch query` ได้เลย)

| ต้องการ | ทำอย่างไร |
|---|---|
| ติดตั้งที่อื่น | `setup.bat -InstallDir D:\Orch` |
| เพิ่มคิวสำหรับงาน UI automation | login ด้วย user ของ robot แล้วดับเบิลคลิก `setup-ui.bat` (เท่ากับ `setup.bat -Queue ui -Trigger logon`) ตอน UAC กรอกบัญชี admin คนไหนก็ได้ task จะผูกกับ **user ที่ login อยู่** (ระบุเองได้ด้วย `-User DOMAIN\rpa`) user นั้นไม่ต้องเป็น admin และได้สิทธิ์เขียน `C:\Orch` อัตโนมัติ **จึงมีสิทธิ์เท่า admin ของเครื่อง** (เหมือน `-AllowUser`) |
| ให้ผู้ใช้อื่นใช้ GUI/CLI ได้ | `setup.bat -AllowUser DOMAIN\user` (หลายคนคั่นด้วย `,`) **account นั้นจะมีสิทธิ์เท่า admin ของเครื่อง** เพราะสร้างงานที่รันในนาม SYSTEM ได้ ผู้ใช้ที่ไม่ได้รับสิทธิ์จะเปิด GUI ไม่ได้ |
| อัปเดตเป็นเวอร์ชันใหม่ | แตก zip ใหม่แล้วรัน `setup.bat` ทับ ระบบจะหยุด engine แบบปลอดภัยก่อน และไม่ลบข้อมูลใน `orch.db` (เพิ่มตารางใหม่ให้เองถ้ามี) ต้องใส่ `-AllowUser` ชุดเดิมซ้ำทุกครั้ง และรัน `setup-ui.bat` ของคิว `ui` ด้วย ขั้นตอนเต็มอยู่ที่ [§1.3](#13-ติดตั้งบนเครื่องจริงทีละขั้น-รวมเครื่องที่ใช้-phase-1-อยู่แล้ว) |
| เครื่องไม่มีอินเทอร์เน็ต | วาง `python-3.12.x-amd64.exe` และ `pyodbc-*-cp312-*-win_amd64.whl` ไว้ข้าง `setup.bat` ก่อนรัน |
| ถอนการติดตั้ง | ดับเบิลคลิก `C:\Orch\uninstall.bat` (ลบ task **ของทุกคิว**, ไอคอน และ PATH แต่เก็บ `C:\Orch` และ `orch.db` ไว้) ตอนจบจะแสดงคำสั่ง `setup.bat` ของแต่ละคิวไว้ใช้ติดตั้งกลับ เพราะ setup ติดตั้งครั้งละหนึ่งคิว |
| สร้าง zip ไปติดตั้งเครื่องอื่น | รัน `package.bat` บนเครื่องที่มี git จะได้ `dist\Orch-<วันที่>.zip` |
| มี Orch หลายเครื่องแล้วอยากสลับเครื่องจากหน้าเว็บ | `setx /M ORCH_WEB_SITES "SRV-1=https://...;SRV-2=https://..."` ดู [§9.3.1](#931-บริษัทที่มี-orch-หลายเครื่อง-เมนูสลับเครื่อง) |
| เปิดหน้าเว็บให้ดูและสั่งงานจากนอกเครื่อง | ตั้ง Cloudflare และ `setx /M ORCH_WEB_TEAM/ORCH_WEB_AUD` ก่อน แล้ว `setup.bat -Web` ดู [§9.3](#93-หน้าเว็บจากนอกเครื่อง-cloudflare-tunnel--access) และลำดับทั้งหมดใน [§1.3](#13-ติดตั้งบนเครื่องจริงทีละขั้น-รวมเครื่องที่ใช้-phase-1-อยู่แล้ว) ส่วน ค |

**หลังติดตั้งครั้งแรก:** setup ไม่ได้สร้างงาน backup ฐานข้อมูลให้ ต้องสร้างเองครั้งเดียวตาม [§10.6](#106-backup-และ-restore-ฐานข้อมูล)
(ติดตั้งทับภายหลัง งานนี้ก็ยังอยู่ เพราะ setup ไม่แตะ `orch.db`)

log ของการติดตั้งอยู่ที่ `C:\Orch\logs\setup-<เวลา>.log` และของการถอนการติดตั้งอยู่ที่ `logs\uninstall-<เวลา>.log`

### 1.2 ติดตั้งเอง

1. ติดตั้ง **Python 3.10 ขึ้นไป (แนะนำ 3.12)** จาก python.org โดยเลือก **Customize installation** แล้วติ๊ก
   **"Install Python for all users"** และ **"Add Python to environment variables"**
   (engine ที่เปิดตอนบูตรันในนาม SYSTEM จึงต้องมองเห็น Python และ package ที่ติดตั้งไว้ ห้ามติดตั้งแบบรายผู้ใช้)
2. คัดลอกโฟลเดอร์ Orch ไปไว้บน **ดิสก์ในเครื่อง** เช่น `C:\Orch` (**ห้ามไว้บน network share**)
3. เปิด Command Prompt แล้วสั่ง:
   ```cmd
   cd /d C:\Orch
   python orch.py init
   ```
   ถ้าขึ้น `initialized C:\Orch\orch.db` แปลว่าพร้อมใช้
4. (ถ้าจะใช้งาน SQL กับ SQL Server) ใน Command Prompt แบบ Administrator สั่ง `python -m pip install pyodbc` (ห้ามใช้ `--user`)
   และติดตั้ง *ODBC Driver for SQL Server*

### 1.3 ติดตั้งบนเครื่องจริงทีละขั้น (รวมเครื่องที่ใช้ Phase 1 อยู่แล้ว)

ใช้หัวข้อนี้ตอนติดตั้ง Orch พร้อมหน้าเว็บและตัวจับภาพบนเครื่องที่ใช้งานจริง ทำตามลำดับ และจดผลแต่ละขั้นใน `docs/runbook.md`
ถ้าเครื่องยังไม่เคยมี Orch ให้ข้ามขั้นที่เขียนว่า **(เครื่อง Phase 1)**

> **ยังไม่ได้ลองบนเครื่องจริง:** การอัปเดตจาก Phase 1 และการต่อ Cloudflare จริงเป็นส่วนหนึ่งของ UAT ถ้าขั้นไหนไม่เป็นตามที่เขียน ให้หยุดและจดสิ่งที่เห็นไว้

**สิ่งที่ต้องมีก่อนเริ่ม**
- zip ของ Orch เวอร์ชันใหม่ (สร้างด้วย `package.bat` จาก branch ที่จะติดตั้ง)
- บัญชี Administrator ของเครื่อง และรหัสผ่านของ user ของ robot (ถ้ามีคิว `ui`)
- สำหรับหน้าเว็บ: บัญชี Cloudflare และ domain ที่ใช้ DNS ของ Cloudflare
- ช่วงเวลาที่ไม่มีงานสำคัญรัน เพราะ setup หยุด engine ระหว่างอัปเดต (ปกติไม่เกิน 2–3 นาทีต่อคิว)

#### ส่วน ก: เตรียมเครื่อง

1. ตรวจโปรแกรมป้องกันไวรัสตามกล่องคำเตือนต้นหัวข้อ 1 (`fltmc`) ถ้ามี sandbox ให้ IT ตั้ง exclusion ก่อน
2. **(เครื่อง Phase 1) จดสภาพเดิม** ใน PowerShell แบบ Administrator:
   ```powershell
   Get-ScheduledTask 'Orch*' | Select-Object TaskName, State, @{n='User'; e={$_.Principal.UserId}}
   icacls C:\Orch
   ```
   - รายชื่อ task บอกว่าเครื่องนี้มีคิวอะไรบ้าง และคิวไหนเป็นแบบ logon ของ user ไหน
   - บัญชีใน `icacls` ที่มี `(M)` และไม่ใช่ user ของคิว logon คือคนที่เคยได้ `-AllowUser` **setup ไม่จำค่านี้**
     ต้องใส่ `-AllowUser` ซ้ำตอนอัปเดต ไม่อย่างนั้นคนเหล่านั้นจะเปิด GUI ไม่ได้
3. **(เครื่อง Phase 1) ดูว่าไม่มีงานรันอยู่:** `orch runs --status Running` ถ้ามี ให้รอจนจบ
   (ถ้าไม่รอ งานที่รันอยู่จะกลับเป็น Pending แล้วรันใหม่หลังอัปเดต)
4. **(เครื่อง Phase 1) backup ฐานข้อมูล** ด้วยสคริปต์จาก zip ใหม่ ตาม [§10.6.6](#1066-backup-ก่อนอัปเดตหรือย้ายเครื่อง):
   ```cmd
   python <โฟลเดอร์ที่แตก zip>\Orch\tools\backup_db.py --db C:\Orch\orch.db --dest %USERPROFILE%\Desktop\orch-backup
   ```
   แล้วตรวจว่ามีไฟล์ใหม่ในโฟลเดอร์นั้น
5. **(เครื่อง Phase 1)** ปิดหน้าต่าง GUI ของ Orch ให้หมด (ของทุก user ที่ login อยู่)

#### ส่วน ข: ติดตั้งหรืออัปเดตตัวหลัก (ยังไม่เปิดหน้าเว็บ)

6. แตก zip ใหม่ ดับเบิลคลิก `setup.bat` แล้วกด Yes ที่ UAC
   ถ้าเครื่องมีคนที่เคยได้ `-AllowUser` (ขั้น 2) ให้รันจาก cmd แบบ Administrator แทน: `setup.bat -AllowUser DOMAIN\user1,DOMAIN\user2`
   ถ้าเคยติดตั้งไว้ที่อื่นที่ไม่ใช่ `C:\Orch` ให้ใส่ `-InstallDir` เดิมด้วย
7. ตรวจหน้าสรุปตอนจบ: ต้องขึ้น `ติดตั้งเสร็จแล้ว` และ `engine : ทำงานอยู่`
   ถ้าไม่สำเร็จ setup จะเปิด engine เดิมกลับให้เอง ดูสาเหตุใน `C:\Orch\logs\setup-<เวลา>.log`
   **(เครื่อง Phase 1)** setup อัปเดตฐานข้อมูลเป็นรุ่นใหม่ให้เอง (เพิ่มตารางและคอลัมน์อย่างเดียว ไม่ลบข้อมูล)
   แต่หยุดและเปิดใหม่เฉพาะ engine ของคิว `default` ส่วน engine ของคิวอื่นยังรันโปรแกรมเดิมจนกว่าจะทำขั้น 8
8. **คิว `ui` และคิวอื่น:** ทำทุกคิวที่จดไว้ในขั้น 2
   - คิว `ui`: sign out แล้ว login ด้วย user ของ robot
     - ถ้าใช้วิดีโอและหน้าจอสด: ติดตั้ง ffmpeg (`winget install Gyan.FFmpeg`) แล้วรัน **`setup-ui.bat -Screen`** จาก cmd
       ตอนจบต้องขึ้น `ตัวจับภาพ : ทำงานอยู่` แล้วจดบรรทัดแรกของ `ffmpeg -version` ใน runbook หัวข้อ 2 (รายละเอียดใน [§9.4](#94-วิดีโอของงานที่ล้มเหลวและหน้าจอสด-คิว-ui))
     - ถ้าไม่ใช้: ดับเบิลคลิก `setup-ui.bat` เหมือน Phase 1
   - คิว logon อื่น: `setup.bat -Queue <คิว> -Trigger logon` ขณะ login ด้วย user ของคิวนั้น
   - คิว boot อื่นที่ไม่ใช่ `default`: `setup.bat -Queue <คิว>`
   - ใส่ `-AllowUser` ชุดเดิมทุกครั้ง เพราะ setup ตั้งสิทธิ์ของโฟลเดอร์ใหม่ทุกครั้งที่รัน
9. **ตรวจว่างานเดิมยังทำงานเหมือนเดิม** ก่อนไปต่อ:
   - `Get-ScheduledTask 'Orch*'` ใน PowerShell แบบ Administrator (หน้าต่างธรรมดาไม่เห็น task ของ SYSTEM เช่น `Orch Engine (default)`) ต้องมี task ครบเท่ากับที่จดไว้ในขั้น 2 (บวก `Orch Screen (ui)` ถ้าใส่ `-Screen`) และทุกตัวเป็น `Ready` หรือ `Running`
   - เปิด GUI แถบบนต้องเห็นทุกคิวเป็น `● running`
   - `orch run <job ทดสอบ>` แล้ว `orch runs --limit 5` ต้องเห็น `Succeeded`
   - **(เครื่อง Phase 1)** `orch query` ต้องเห็น Job ครบ และเวลารันถัดไปไม่เปลี่ยน
   - คนที่เคยได้ `-AllowUser` เปิด GUI ได้
10. ถ้ายังไม่มีงาน backup ทุกคืน ให้สร้างตาม [§10.6.2](#1062-ตั้งให้-backup-ทุกคืน-ทำครั้งเดียวหลังติดตั้ง)

หลังขั้น 10 ตัวหลักใช้งานได้เหมือน Phase 1 ทุกอย่าง และหน้าเว็บยังปิดอยู่ จะใช้งานแบบนี้ไปสักระยะก่อนทำส่วน ค ก็ได้

#### ส่วน ค: ต่อหน้าเว็บกับ Cloudflare

หน้าเว็บรับเฉพาะ `127.0.0.1` บนเครื่อง Orch คนนอกเข้าได้ทางเดียวคือผ่าน Cloudflare Tunnel และต้องล็อกอินผ่าน Cloudflare Access ก่อนทุกครั้ง
ไม่ต้องเปิด port ขาเข้าบน firewall แต่เครื่องต้องออกอินเทอร์เน็ตไป Cloudflare ได้

```text
มือถือ / เบราว์เซอร์ --https--> Cloudflare Access (ล็อกอิน) --> Cloudflare Tunnel --> cloudflared บนเครื่อง Orch --> 127.0.0.1:8765 (task Orch Web)
```

11. ทำ [§9.3](#93-หน้าเว็บจากนอกเครื่อง-cloudflare-tunnel--access) ขั้น 1–6 ใน Cloudflare: สร้าง Tunnel, ติดตั้ง `cloudflared` บนเครื่อง Orch,
    ตั้ง public hostname ไปที่ `127.0.0.1:8765`, เลือกวิธีล็อกอิน, สร้าง Access application พร้อม policy ที่ระบุอีเมล
    แล้วคัดลอก Team domain และ AUD tag มา
    **ห้ามข้ามการสร้าง Access application** ถ้าไม่มี Access ใครก็เข้าหน้าล็อกอินถึงเครื่องได้ (Orch ยังตอบ 401 แต่ชั้นป้องกันแรกหายไป)
12. ตั้งค่าบนเครื่อง Orch (cmd แบบ Administrator):
    ```cmd
    setx /M ORCH_WEB_TEAM myteam.cloudflareaccess.com
    setx /M ORCH_WEB_AUD <AUD tag>
    orch web-user operator you@example.com
    ```
    ใส่ `web-user operator` ให้ทุกคนที่ต้องสั่งรันหรือยกเลิกงาน คนอื่นที่ผ่าน Access จะเป็น viewer (ดูอย่างเดียว)
13. เลือก Job ที่ให้สั่งจากเว็บได้: ใน GUI ติ๊ก **Remote run** หรือสั่ง `orch change <job> --remote-run`
    **(เครื่อง Phase 1)** หลังอัปเดต Job เดิมทุกตัวยังไม่ได้ติ๊ก Remote run จึงสั่งรันจากเว็บไม่ได้จนกว่าจะติ๊ก (แต่ยกเลิกจากเว็บได้)
14. เปิดหน้าเว็บ: เปิดหน้าต่าง cmd แบบ Administrator **ใหม่** (หน้าต่างเดิมยังไม่เห็นค่าจาก `setx`) แล้วรัน `setup.bat -Web` จากโฟลเดอร์ zip เดิม
    ใส่ `-AllowUser` ชุดเดิมด้วยถ้ามี setup จะหยุดและเปิด engine คิว `default` ใหม่อีกครั้ง
    ตอนจบต้องขึ้น `หน้าเว็บ : ทำงานอยู่ที่ http://127.0.0.1:8765/`
15. ทดสอบตาม §9.3 ขั้น 10 ให้ครบทุกข้อ: Incognito ต้องเจอหน้าล็อกอินของ Cloudflare ก่อน, อีเมลนอก policy เข้าไม่ได้,
    operator สั่งรันได้และมีแถวใน `orch web-user audit`, viewer กดปุ่มไม่ได้ จากนั้นลองจากมือถือทั้ง iPhone และ Android
16. ถ้าติดตั้งตัวจับภาพไว้ (ขั้น 8) ไล่ checklist "Phase 2B" ใน `README.md` (หน้าจอสดและวิดีโอจากมือถือ)
17. จดผลใน `docs/runbook.md` หัวข้อ 10 แล้วส่งให้เจ้าของระบบอนุมัติ (GATE B)

#### อัปเดตทุกคิวในรอบเดียวด้วย update.bat

เครื่องที่มี Orch อยู่แล้วใช้ `update.bat` แทนขั้น 2–9 ได้ในครั้งเดียว แตก zip ใหม่ แล้วรันจาก cmd แบบ Administrator ในโฟลเดอร์นั้น
(หรือดับเบิลคลิกแล้วกด Yes ที่ UAC) ทำขณะ login ด้วย user ของ robot อยู่ engine คิว `ui` จะเริ่มทันที

```cmd
update.bat                      :: ถามยืนยันก่อนเริ่ม
update.bat -TestJob backup-db   :: ตอนจบสั่งรัน Job นี้หนึ่งครั้งและรอผล
update.bat -NoWait -Yes         :: ไม่รองานที่รันอยู่ ไม่ถาม (งานที่รันอยู่จะกลับเป็น Pending แล้วรันใหม่)
```

สิ่งที่สคริปต์ทำตามลำดับ (บันทึกใน `C:\Orch\logs\update-<เวลา>.log`):
1. อ่านจาก task `Orch Engine (...)` ว่ามีคิวอะไร ติดตั้งที่ไหน คิวไหนเป็น logon ของ user ไหน และจดบัญชีที่เขียนโฟลเดอร์ได้ (คนที่เคยได้ `-AllowUser`) เพื่อใส่ซ้ำให้เอง
2. รอจนไม่มีงานรันอยู่ (ตรวจทุก 15 วินาที)
3. backup `orch.db` ไปที่ `C:\Orch\backup\pre-update-<เวลา>\` ถ้า backup ไม่สำเร็จจะหยุดโดยยังไม่เปลี่ยนอะไร
4. ถ้ามี GUI เปิดอยู่ บอกว่าเป็นของใคร แล้วถามก่อนไปต่อ
5. รัน `setup.ps1` ทีละคิว: คิว boot ก่อน (`default` ก่อนเสมอ) แล้วจึงคิว logon หน้าเว็บและตัวจับภาพที่ติดตั้งไว้ถูกหยุดและเปิดใหม่ด้วย
6. ตรวจว่า task ครบเท่าเดิมและเป็น `Ready` หรือ `Running` ทุกตัว Job ครบ และเวลารันถัดไปไม่เปลี่ยน

สคริปต์ไม่เพิ่มคิว หน้าเว็บ หรือตัวจับภาพที่ยังไม่เคยติดตั้ง ยกเว้นใส่ `-Web` ซึ่งต้องทำส่วน ค ขั้น 11–12 ก่อน
ถ้าจะเพิ่มตัวจับภาพเป็นครั้งแรก ให้ใช้ `setup-ui.bat -Screen` ตามขั้น 8
exit code: 0 = เสร็จและตรวจผ่าน, 2 = อัปเดตแล้วแต่มีบรรทัด `!!` ให้ดู, 1 = ไม่สำเร็จ
ถ้าล้มกลางทาง คิวที่ยังไม่ได้อัปเดตจะทำงานด้วยโปรแกรมเดิมต่อไป แก้สาเหตุแล้วรัน `update.bat` ซ้ำได้

#### ถ้ามีปัญหาหลังอัปเดต (ย้อนกลับ)

| อาการ | ทำอย่างไร |
|---|---|
| หน้าเว็บมีปัญหา แต่งานปกติ | `Disable-ScheduledTask 'Orch Web'; Stop-ScheduledTask 'Orch Web'` (PowerShell แบบ Administrator) งานทั้งหมดทำงานต่อตามปกติ ถ้าสงสัยเรื่องความปลอดภัยให้ปิด Tunnel ใน Cloudflare ด้วย |
| ตัวจับภาพมีปัญหา | `Disable-ScheduledTask 'Orch Screen (ui)'; Stop-ScheduledTask 'Orch Screen (ui)'` engine คิว `ui` ทำงานต่อ |
| ตัวหลักมีปัญหา ต้องกลับไปใช้ Phase 1 | 1) `Unregister-ScheduledTask 'Orch Web' -Confirm:$false` และ `Unregister-ScheduledTask 'Orch Screen (ui)' -Confirm:$false` เพราะโปรแกรม Phase 1 ไม่มีคำสั่ง `web` และ `screen` 2) แตก zip ของ Phase 1 แล้วรัน `setup.bat` และ `setup-ui.bat` ของ zip นั้น (ใส่ `-AllowUser` ชุดเดิม) ข้อมูลใน `orch.db` ใช้ต่อได้ เพราะ Phase 1 ไม่ได้ใช้ตารางที่เพิ่มมา 3) ถ้าข้อมูลเสีย ให้ restore จาก backup ขั้น 4 ตาม [§10.6.5](#1065-restore-กู้ฐานข้อมูลจาก-backup) (ประวัติ run หลังเวลา backup จะหาย) |

## 2. เริ่มใช้งานใน 5 นาที

1. ดับเบิลคลิก **`start_orch.bat`** ระบบจะเปิดหน้าต่าง engine (หน้าต่างดำ ห้ามปิดถ้าต้องการให้งานรัน) และหน้าต่าง GUI
2. ใน GUI แท็บ **Jobs** กด **New** แล้วกรอก:
   - Name: `hello`
   - Type: `command`
   - Params: `{"command": "echo hello"}`
   - Schedules: `every: 1m`
3. กด **Save** แล้วเลือกงาน `hello` และกด **Run now**
4. ไปที่แท็บ **Queue / Runs** จะเห็นแถวสีเขียว `Succeeded` ดับเบิลคลิกเพื่อดู log

ไฟล์ .bat ที่มีให้

| ไฟล์ | ใช้ทำอะไร |
|---|---|
| `start_orch.bat` | เปิด engine ของคิว `default` และ GUI (ใช้ตัวนี้เป็นหลัก) |
| `orch_gui.bat` | เปิดเฉพาะ GUI |
| `orch_engine.bat [คิว]` | เปิดเฉพาะ engine ของคิวที่ระบุ (ไม่ระบุ = `default`) หยุดด้วย Ctrl+C |
| `orch.bat` | พิมพ์ `orch <คำสั่ง>` แทน `python orch.py <คำสั่ง>` (ต้องอยู่ในโฟลเดอร์ Orch) |

## 3. แนวคิดพื้นฐาน

| คำ | ความหมาย |
|---|---|
| **Job (งาน)** | นิยามของสิ่งที่จะรัน เช่น "รันสคริปต์ backup ทุกตี 2" |
| **Run (รอบการรัน)** | การรันงานหนึ่งครั้ง มีเลข ID สถานะ และ log ของตัวเอง |
| **Queue (คิว)** | กลุ่มงานที่รัน **ทีละงาน** ตามลำดับ priority ค่าเริ่มต้นคือ `default` |
| **Engine** | โปรแกรมที่คอยหยิบงานในคิวมารัน **1 engine ต่อ 1 คิว** ถ้าไม่มี engine เปิดอยู่ งานในคิวนั้นจะไม่รัน |

**สถานะของ run**

| สถานะ | สีใน GUI | ความหมาย |
|---|---|---|
| `Pending` | เหลือง | รอคิว (หรือรอเวลา retry) |
| `Running` | ฟ้า | กำลังรัน |
| `Succeeded` | เขียว | สำเร็จ (exit code 0) |
| `Failed` | ส้ม | ล้มเหลว แต่จะ retry ต่อ |
| `Dead` | แดง | ล้มเหลว และหมดสิทธิ์ retry แล้ว |
| `Cancelled` | เทา | ถูกยกเลิก |
| `Skipped` | เทาอ่อน | ถูกข้าม (มีงานเดียวกันรออยู่แล้ว หรือถูกปิดงานไว้) |

**ลำดับการหยิบงานในคิว:** priority มากก่อน → เวลาที่ควรรันเร็วกว่าก่อน → เข้าคิวก่อนได้ก่อน

## 4. สร้างงาน

สร้างงานได้ 2 ทาง คือ **GUI** (แท็บ Jobs → New) หรือ **CLI** (`python orch.py create ชื่องาน --type ชนิด ...`)

### 4.1 `command` — คำสั่งของ Windows (cmd)
```cmd
python orch.py create cleanup --type command --command "del /q C:\temp\*.tmp" --cron "0 3 * * *"
python orch.py create run-bat --type command --command "C:\jobs\nightly.bat" --cwd C:\jobs --every 1h
```
params: `command` (จำเป็น), `cwd`, `env`, `encoding`

### 4.2 `powershell`
```cmd
python orch.py create report --type powershell --file C:\jobs\report.ps1 --args "-Month 9" --cron "0 7 1 * *"
python orch.py create disk --type powershell --command "Get-PSDrive C | Select Used,Free" --every 30m
```
params: `file` + `args` **หรือ** `command` (ต้องมีอย่างใดอย่างหนึ่ง) ระบบเรียกด้วย `-NoProfile -NonInteractive -ExecutionPolicy Bypass`

### 4.3 `python`
```cmd
python orch.py create etl --type python --file C:\jobs\etl.py --args "--full" --cwd C:\jobs --cron "0 2 * * *"
```
params: `file` (จำเป็น), `args` ใช้ Python ตัวเดียวกับที่รัน engine และ output เป็น UTF-8

> ถ้า `args` ขึ้นต้นด้วย `-` ให้เขียนแบบ `--args="-x 1"`

### 4.4 `sql`
```cmd
python orch.py create load-sales --type sql --conn env:SALES_DB --query-file C:\sql\load.sql --cron "30 1 * * *"
python orch.py create purge --type sql --conn env:SALES_DB --query "DELETE FROM log WHERE dt < DATEADD(day,-90,GETDATE())"
```
- `conn`: แนะนำให้ใช้ **`env:ชื่อตัวแปร`** เพื่อไม่ให้รหัสผ่านถูกเก็บใน DB (ดู[หัวข้อ 10.3](#103-ความลับ-connection-string-และตัวแปรแวดล้อม))
  หรือใช้ `sqlite:C:\path\file.db` สำหรับ SQLite
- `query` หรือ `query-file` (อย่างใดอย่างหนึ่ง) ถ้าสำเร็จจะ commit ถ้า error จะ rollback
- **ห้ามมี `GO`** ถ้าต้องแบ่ง batch ให้แยกเป็นหลายงานแล้วต่อกันด้วย `--after`

### 4.5 `http`
```cmd
python orch.py create api-health --type http --url https://api.example.com/health --expect 200 --every 5m
python orch.py create webhook --type http --url https://hooks.example.com/x --method POST ^
    --header "Content-Type: application/json" --body "{\"text\":\"done\"}" --after etl
```
params: `url` (จำเป็น), `method`, `headers`, `body`, `expect` (เช่น `200,201`, `2xx`, `200-299` ค่าเริ่มต้น 2xx), `timeout` (วินาที ค่าเริ่มต้น 30)
ถ้า status ไม่ตรงกับ `expect` จะถือว่าล้มเหลว

### 4.6 ใส่ params ทั้งก้อนเป็น JSON
ใช้ได้ทุกชนิดงาน และเป็นวิธีเดียวที่ใส่ `env` หรือ `encoding` ผ่าน CLI ได้:
```cmd
python orch.py create legacy --type command --params "{\"command\": \"C:/old/run.exe\", \"env\": {\"MODE\": \"prod\"}, \"encoding\": \"utf-8\"}"
```
> ใน Command Prompt การใส่ `\` ใน JSON มักทำให้ JSON ผิดรูปแบบ ให้ใช้ `/` แทนใน path (Windows รับได้) หรือแก้ params ผ่าน GUI

ใน GUI ให้พิมพ์ JSON ลงกล่อง **Params** ได้เลย (ระบบเติม template ให้ตามชนิดงาน) โดย path ต้องเขียน `\\` เช่น `"C:\\old\\run.exe"` ตามกติกาของ JSON

### 4.7 งาน UiPath และ RPA อื่น ๆ

**หลักการ:** Orch จะรู้ผลของงานได้ ก็ต่อเมื่อคำสั่งที่ใช้ **รอจนงานเสร็จแล้วคืน exit code**
(0 = สำเร็จ, ค่าอื่น = ล้มเหลว)

ห้ามใช้ shortcut ที่สร้างจาก UiPath Assistant (`... - UiPath.lnk`) หรือคำสั่ง `start` เพราะ shortcut แบบนี้
เป็นลิงก์ `uipath-assistant://` แค่สั่งให้ Assistant เริ่มงาน แล้วจบทันที ผลคือ:
- Orch ขึ้น Succeeded ภายใน 1 วินาที แม้ robot จะ error
- งานถัดไปในคิวเริ่มทั้งที่ robot ยังทำงานอยู่
- retry, timeout และ `--after` ใช้ไม่ได้

ให้เรียก `UiRobot.exe execute` แทน คำสั่งนี้รอ robot ทำจนเสร็จ แล้วพิมพ์ output arguments ของ workflow เป็น JSON (เช่น `{}`):
```cmd
python orch.py create rpa-sort --type command --queue ui --timeout 600 --retry 0 ^
    --command "\"%LOCALAPPDATA%\Programs\UiPath\Studio\UiRobot.exe\" execute --process-name \"ชื่อ process\""
```
- `--process-name` ใช้ชื่อเดียวกับที่เห็นใน UiPath Assistant หรือจะใช้ `--package-id <id>`, `--file <x.nupkg>` แทนก็ได้
- ส่งค่าเข้า workflow ได้ด้วย `--input "{\"arg\": 1}"`
- ตำแหน่งของ `UiRobot.exe` ขึ้นกับวิธีติดตั้ง UiPath ให้ตรวจดูก่อน (เครื่องที่ติดตั้ง Studio แบบ per-user อยู่ที่ `%LOCALAPPDATA%\Programs\UiPath\Studio\`)
- งานที่ต้องใช้หน้าจอต้องอยู่คิว `ui` เท่านั้น (ดู [9.2](#92-ตั้งให้-engine-เปิดเองตอนเปิดเครื่อง-แนะนำสำหรับเครื่องที่ใช้งานจริง))

> **ข้อจำกัด: Cancel และ timeout หยุด robot ไม่ได้**
> ตัวที่รัน robot จริง (`UiPath.Executor.exe`) ถูกเปิดโดย service ของ UiPath ไม่ใช่ process ลูกของ `UiRobot.exe`
> พอ Orch kill งาน robot จึงยังทำงานต่อจนจบ Orch แสดง Cancelled หรือ Failed แต่ไม่รู้ผลจริงของ robot
> - ถ้าจะหยุด robot จริง ให้หยุดจาก UiPath Assistant ด้วย
> - ตั้ง `--timeout` ให้เผื่อเวลามาก ๆ (เช่น 5–10 เท่าของเวลาปกติ) ถ้าหมดเวลาแล้ว robot ยังไม่จบ
>   งานถัดไปในคิวจะเริ่มซ้อนกับ robot ตัวเดิม และ `UiRobot.exe` จะล้มด้วย `ForegroundJobAlreadyRunning`
>   จนกว่า robot ตัวเดิมจะจบ ถ้าจะตั้ง timeout ให้ทุกงานในคิวพร้อมกัน ให้ดับเบิลคลิก `set_timeout.bat`
>   (ตั้งทุกงานในคิว `ui` เป็น 18000 วินาที = 5 ชม.) หรือสั่ง `set_timeout.bat <วินาที> <คิว|all>`
>   ถ้ามีงานที่กำลัง Running อยู่ งานนั้นยังใช้ค่าเดิม ค่าใหม่จะเริ่มใช้ตั้งแต่รอบถัดไป
> - ถ้า retry ทำงานหลัง timeout robot อาจถูกรันซ้อนกันสองรอบ ถ้า process รันซ้ำแล้วเกิดความเสียหายได้ ให้ตั้ง `--retry 0`

> **Source ในหน้า Jobs ของ UiPath Orchestrator และเรื่อง license**
> - งานที่ Orch รันจะขึ้น Source เป็น **Command Line** เสมอ เพราะเริ่มจาก `UiRobot.exe execute` ถือเป็นเรื่องปกติ
>   และเปลี่ยนเป็น Assistant หรือ Manual ไม่ได้ (Assistant ต้องมีคนกดเอง ส่วน Manual ต้องสั่งผ่าน Orchestrator ซึ่งสั่ง robot แบบ Attended ไม่ได้)
> - license แบบ Attended มีไว้ให้ robot ทำงานโดยมีคนดูอยู่ที่เครื่อง ถ้าจะใช้ Attended รันงานตามเวลาโดยไม่มีคนเฝ้า
>   (เช่น ใช้เครื่อง robot ที่ล็อกอินอัตโนมัติ) ให้ถามตัวแทน UiPath ก่อนว่าเงื่อนไข license อนุญาตหรือไม่

**RPA หรือโปรแกรมอื่น:** ใช้หลักการเดียวกัน ถ้าโปรแกรมมี CLI ที่รอจนเสร็จแล้วคืน exit code ก็ใช้ได้เลย
(Python/Selenium ใช้ชนิด `python`, .exe ทั่วไปใช้ชนิด `command`)
ส่วนโปรแกรมที่สั่งงานได้แค่ผ่าน URL หรือ shortcut จะได้แค่ "สั่งแล้วจบ" Orch จะไม่รู้ผลจริง

## 5. ตั้งเวลา (Schedule)

งานหนึ่งมีได้หลาย schedule ใน CLI ใส่ `--cron`, `--every`, `--at` ซ้ำได้ และมี `--startup`
ใน GUI ใส่ในกล่อง **Schedules** บรรทัดละหนึ่งรายการ เช่น:
```
cron: 0 2 * * *
every: 10m
at: 2026-12-31 23:00
startup
```
งานที่ไม่มี schedule ยังสั่งรันเองได้ (Run now) หรือรันต่อจากงานอื่นด้วย `--after`

### 5.1 cron — `นาที ชั่วโมง วันที่ เดือน วันในสัปดาห์`

| ตัวอย่าง | ความหมาย |
|---|---|
| `*/5 * * * *` | ทุก 5 นาที |
| `0 * * * *` | ต้นชั่วโมงทุกชั่วโมง |
| `0 2 * * *` | ทุกวันเวลา 02:00 |
| `30 8 * * 1-5` | จันทร์–ศุกร์ เวลา 08:30 |
| `0 18 * * 5` | ทุกวันศุกร์ เวลา 18:00 |
| `0 0 1 * *` | วันที่ 1 ของทุกเดือน เวลาเที่ยงคืน |
| `0 9 1,15 * *` | วันที่ 1 และ 15 เวลา 09:00 |
| `0 6 * 1,4,7,10 *` | วันละครั้งเวลา 06:00 เฉพาะเดือนแรกของแต่ละไตรมาส |
| `0 9 15 * 1` | วันที่ 15 **หรือ** ทุกวันจันทร์ เวลา 09:00 (ถ้าระบุทั้งวันที่และวันในสัปดาห์ จะนับแบบ "หรือ") |

- วันในสัปดาห์: 0 หรือ 7 = อาทิตย์, 1 = จันทร์ … 6 = เสาร์ (ใช้ตัวเลขเท่านั้น ยังไม่รองรับชื่อ `MON`)
- รูปแบบที่ใช้ได้: `*`, `5`, `1,15`, `1-5`, `*/10`, `0-30/10`, `5/10` (ตั้งแต่ 5 ทีละ 10)

### 5.2 every — ทุก ๆ ช่วงเวลา
`30s`, `5m`, `2h`, `1d` หรือตัวเลขวินาที เช่น `90` รอบแรกเริ่มหลังสร้างงานไปหนึ่งช่วง และแต่ละรอบนับต่อจากรอบก่อนพอดี (เวลาไม่เลื่อนสะสม)

### 5.3 at — ครั้งเดียว
`YYYY-MM-DD HH:MM` หรือ `YYYY-MM-DD HH:MM:SS` ต้องเป็นเวลาในอนาคต หลังรันแล้ว schedule นี้จะปิดตัวเอง

### 5.4 startup
รันทุกครั้งที่ engine ของคิวนั้นเริ่มทำงาน (เช่น หลังเปิดเครื่อง ถ้าตั้ง engine ให้เปิดตอน boot)

### 5.5 รอบที่พลาด (engine ปิดอยู่หรือเครื่องดับ)
รอบที่ช้าไม่เกิน 90 วินาทีถือว่าตรงเวลาและรันเสมอ ส่วนรอบที่ช้ากว่านั้นทำตามตัวเลือก `--missed`:

| ค่า | ผลลัพธ์ | เหมาะกับ |
|---|---|---|
| `run_once` (ค่าเริ่มต้น) | รันชดเชย 1 ครั้ง | งานส่วนใหญ่ เช่น sync หรือ report |
| `skip` | ไม่รันชดเชย | งานที่ผูกกับเวลา เช่น แจ้งเตือนตอน 8 โมง |
| `run_all` | รันชดเชยทุกรอบที่พลาด | งานที่ทุกรอบสำคัญ **ต้องใช้คู่กับ `--dedup allow`** |

## 6. ตัวเลือกของงาน

| CLI | ช่องใน GUI | ค่าเริ่มต้น | คำอธิบาย |
|---|---|---|---|
| `--queue` | Queue | `default` | คิวของงาน งานในคิวเดียวกันรันทีละงาน |
| `--priority` | Priority | 5 | ค่ามากรันก่อน (ใช้ค่าเท่าไรก็ได้ เช่น 1–9) |
| `--timeout` | Timeout (s) | 3600 | เกินเวลานี้จะ kill ทั้งโปรเซสและลูกหลานทั้งหมด (0 = ไม่จำกัด) |
| `--retry` | Max retry | 0 | จำนวนครั้งที่ลองใหม่เมื่อล้มเหลว |
| `--retry-delay` | Retry delay (s) | 60 | เวลารอก่อน retry ครั้งแรก |
| `--backoff` | Retry backoff | 2.0 | ตัวคูณเวลารอ: ครั้งที่ n รอ `delay × backoff^(n-1)` |
| `--dedup` | Dedup | `skip` | เมื่อถึงรอบใหม่แต่รอบเดิมยังรออยู่ ดูตารางด้านล่าง |
| `--missed` | Missed | `run_once` | ดู[หัวข้อ 5.5](#55-รอบที่พลาด-engine-ปิดอยู่หรือเครื่องดับ) |
| `--after` | After job | — | รันต่อจากงานนี้ (`--after ""` = ยกเลิก) |
| `--after-on` | After on | `success` | `success` = เมื่องานก่อนหน้าสำเร็จ, `failure` = เมื่อล้มเหลวจนหมดสิทธิ์ retry, `always` = ทั้งสองกรณี |
| `--desc` | Description | — | คำอธิบาย |
| `--disabled` | Enabled (ติ๊กออก) | เปิด | ปิดงานไว้ schedule จะไม่ทำงาน แต่ยังสั่ง Run now ได้ |
| `--remote-run` / `--no-remote-run` | Remote run | ปิด | อนุญาตให้ operator สั่งรันงานนี้จากเว็บ (Phase 2) ต้องเปิดจากเครื่องนี้เท่านั้น งานที่ปิดอยู่ (`--disabled`) สั่งจากเว็บไม่ได้ |

**dedup (การรันซ้ำซ้อน)**

| ค่า | เมื่อถึงรอบใหม่แต่รอบเดิมยัง `Pending` |
|---|---|
| `skip` | รอบใหม่ถูกบันทึกเป็น `Skipped` |
| `coalesce` | รอบเดิมถูกบันทึกเป็น `Skipped` แล้วรอบใหม่เข้าคิวแทน |
| `allow` | เข้าคิวทุกรอบ |

การสั่ง Run now และการ retry ไม่ผ่าน dedup เสมอ

**ตัวอย่าง retry:** `--retry 3 --retry-delay 30 --backoff 2` → ถ้าล้มเหลวจะลองใหม่หลัง 30, 60 และ 120 วินาที (รวมทั้งหมด 4 รอบ)
ระหว่างรอ retry งานอื่นในคิวรันแซงได้

**ตัวอย่าง chain:**
```cmd
python orch.py create extract   --type python --file C:\etl\extract.py --cron "0 1 * * *"
python orch.py create transform --type python --file C:\etl\transform.py --after extract
python orch.py create alert     --type http --url https://hooks.example.com/fail --method POST --after transform --after-on failure
```

**แก้ไขงาน:** `python orch.py change ชื่องาน <เฉพาะ flag ที่ต้องการเปลี่ยน>`
- ถ้าใส่ schedule flag ใด ๆ (`--cron`/`--every`/`--at`/`--startup`) schedule เดิม **ทั้งหมด** จะถูกแทนที่
- การลบ schedule ทั้งหมดของงาน ทำได้ใน GUI เท่านั้น (ลบข้อความในกล่อง Schedules ให้ว่าง) หรือใช้ `disable` แทน
- ถ้าเปลี่ยน `--type` ต้องใส่ params ของชนิดใหม่ด้วย
- เปลี่ยนชื่องานไม่ได้ ถ้าต้องการชื่อใหม่ให้สร้างงานใหม่แล้วลบงานเดิม

## 7. ดูผลการรัน

### CLI
```cmd
python orch.py query                          :: รายการงาน พร้อม schedule และเวลารันถัดไป
python orch.py runs                           :: 50 run ล่าสุด
python orch.py runs --status Dead --limit 20  :: เฉพาะที่ล้มเหลว
python orch.py runs --job etl --queue default
python orch.py logs 123                       :: log ของ run #123
python orch.py logs 123 --follow              :: ดู log ต่อเนื่องจนงานจบ
```
ในช่อง `ERROR` ของ `runs` ข้อความที่พบบ่อยได้แก่ `exit code N`, `timeout after Ns`, `cancelled by user`, `engine lost`,
`dedup(skip): มีงานรออยู่แล้ว #id`, `coalesced by #id`, `job disabled` และ `definition deleted`

### GUI
- **แถบบน**: สถานะ engine ของแต่ละคิว (● running / ○ stopped, `(stopping)` ระหว่างที่กำลังหยุด) และบอกถ้าคิวถูก pause
- **แท็บ Queue / Runs**: 200 run ล่าสุด กรองด้วยช่อง Status และ Queue ได้ ดับเบิลคลิก (หรือกด Open log) เพื่อดู log
- **แท็บ Log**: ถ้างานยังรันอยู่ log ใหม่จะต่อท้ายเองทุก 2 วินาที บรรทัด WARN เป็นสีส้ม

### เว็บ (Phase 2 ยังไม่ผ่าน UAT)
`python orch.py web --no-auth` แล้วเปิด `http://127.0.0.1:8765/` บนเครื่องเดียวกัน (โหมดนี้ดูได้อย่างเดียว)
ถ้าไม่ใส่ `--no-auth` เว็บต้องได้รับการล็อกอินผ่าน Cloudflare Access (ตั้ง `ORCH_WEB_TEAM` และ `ORCH_WEB_AUD`) แล้วคนที่เป็น operator
(`orch.py web-user operator EMAIL`) จะสั่งรัน Job ที่เปิด Remote run และยกเลิกงานได้ ขั้นตอนตั้ง Cloudflare ทีละขั้นอยู่ที่ [§9.3](#93-หน้าเว็บจากนอกเครื่อง-cloudflare-tunnel--access)

หน้าเว็บมี 3 เมนู (บนคอมอยู่ด้านซ้าย บนมือถืออยู่ด้านล่าง):

| เมนู | ใช้ทำอะไร |
|---|---|
| **ภาพรวม** | ตัวเลขของวันนี้ (ล้มเหลว / กำลังรัน / รอคิว / สำเร็จ) กดตัวเลขเพื่อดูรายการ, สถานะ engine และตัวจับภาพของแต่ละคิว, งานที่ล้มเหลวล่าสุด |
| **งาน** | งานที่กำลังรัน รอคิว และ 50 run ล่าสุด กรองตามสถานะหรือคิว และค้นหาชื่องานหรือเลข run ได้ |
| **สั่งรัน** | Job ที่เปิด Remote run แยกกลุ่มตามคิว พร้อมผลครั้งล่าสุด กด **รัน** แล้วยืนยันอีกครั้ง ถ้า engine ของคิวหยุดอยู่จะมีคำเตือน |

กดงานไหนก็ได้เพื่อเปิด**แผงรายละเอียด** ที่มีเวลา, error, ปุ่ม **ยกเลิกงาน** และแท็บ **Log** (ต่อท้ายเองระหว่างที่งานรัน)
viewer และหน้าเว็บแบบ `--no-auth` เห็นเฉพาะบรรทัดของ Orch ใน Log (เริ่ม จบ สาเหตุ) แต่ไม่เห็น output ของงาน เพราะอาจมีข้อมูลลูกค้า ส่วน operator เห็นครบ
ทุกคำสั่งและการดูหน้าจอหรือวิดีโอจากเว็บถูกบันทึกใน `orch.py web-user audit` และเก็บไว้ 1 ปี (เปลี่ยนได้ด้วย `setx /M ORCH_AUDIT_DAYS <วัน>` แล้วรีสตาร์ท `Orch Web`)
operator ที่ติดตั้งตัวจับภาพไว้ตาม [§9.4](#94-วิดีโอของงานที่ล้มเหลวและหน้าจอสด-คิว-ui) จะเห็นแท็บ **หน้าจอสด** (เมื่องานกำลังรัน) และ **วิดีโอ** (งานที่ล้มเหลว) ด้วย
หน้าเว็บอัปเดตเองทุก 3 วินาทีตอนที่เปิดแท็บอยู่ ป้ายมุมขวาบนบอกว่าข้อมูลอัปเดตเมื่อไร ถ้าเกิน 10 วินาทีจะเป็นสีส้ม "ข้อมูลเก่า"
เวลาทั้งหมดเป็นเวลาของเครื่อง Orch และใช้ปุ่มย้อนกลับของเบราว์เซอร์กลับไปเมนูก่อนหน้าได้

**ระดับของบรรทัด log:** `OUT` = output ของงาน, `INFO` = เหตุการณ์ปกติ (เริ่ม/จบ), `WARN` = เหตุการณ์ที่ควรดู (timeout, kill, retry, output ยาวเกินแล้วถูกตัด)
แต่ละรอบเก็บ output ได้สูงสุด 5,000 บรรทัด และ 2,000 ตัวอักษรต่อบรรทัด

## 8. จัดการงานและคิว

| ต้องการ | CLI | GUI |
|---|---|---|
| รันทันที | `run ชื่องาน` | Jobs → Run now |
| ยกเลิก run | `end RUN_ID` | Queue / Runs → Cancel run |
| ปิด/เปิดงาน | `disable ชื่องาน` / `enable ชื่องาน` | Jobs → Enable/Disable |
| ลบงาน | `delete ชื่องาน` | Jobs → Delete |
| หยุดคิวชั่วคราว | `pause --queue Q` | เลือก Queue ในช่องกรอง (หรือเลือก run) → Pause queue |
| เดินคิวต่อ | `resume --queue Q` | Resume queue |
| หยุด engine อย่างปลอดภัย | `stop-engine --queue Q` | เลือก Queue → Stop engine |
| ล้างประวัติเก่า | `prune --days 30` | — |

- **ยกเลิก:** run ที่ยัง `Pending` จะถูกยกเลิกทันที ส่วนที่ `Running` จะถูก kill ภายในประมาณ 2 วินาที
- **Pause:** งานที่กำลังรันจะรันต่อจนจบ แต่ engine จะไม่หยิบงานใหม่จนกว่าจะ resume
- **ลบงาน:** ประวัติการรันยังอยู่ แต่ลบงานที่มีงานอื่นรันต่อจากมัน (`--after`) ไม่ได้ ต้องแก้งานเหล่านั้นก่อน
- **เปิดงานกลับ:** รอบที่ผ่านไประหว่างปิดงานจะไม่ถูกรันชดเชย
- **ประวัติ:** run ที่จบแล้วเกิน 30 วันจะถูกลบอัตโนมัติทุกชั่วโมง (ขณะที่ engine เปิดอยู่)

## 9. Engine และการเปิดอัตโนมัติ

### 9.1 เปิดและปิดเอง
```cmd
python orch.py engine --queue default       :: หรือ orch_engine.bat default
```
- หยุดด้วย **Ctrl+C** หรือ `python orch.py stop-engine --queue default` (สั่งจากหน้าต่างอื่นหรือจากปุ่ม Stop engine ใน GUI ก็ได้)
  ถ้ามีงานกำลังรัน งานจะถูก kill แล้วคืนกลับเป็น `Pending` (ไม่นับเป็นการล้มเหลว) และจะรันใหม่เมื่อเปิด engine
- `stop-engine` รอให้ engine หยุดจริงไม่เกิน 60 วินาที (เปลี่ยนได้ด้วย `--wait SEC` และ `--wait 0` คือไม่รอ)
- ถ้าเปิด engine ของคิวเดียวกันซ้ำ ตัวที่สองจะออกทันทีด้วยข้อความ `already running`
- ถ้ามีหลายคิว ต้องเปิด engine แยกตัวละคิว: `orch_engine.bat default`, `orch_engine.bat ui`

### 9.2 ตั้งให้ engine เปิดเองตอนเปิดเครื่อง (แนะนำสำหรับเครื่องที่ใช้งานจริง)
> ถ้าติดตั้งด้วย `setup.bat` ขั้นตอนนี้ทำให้แล้ว (คิว `default` แบบ boot) และใช้ `setup.bat -Queue Q -Trigger boot|logon` เพื่อเพิ่มคิวได้
> ส่วนขั้นตอนข้างล่างใช้เมื่อติดตั้งเอง

1. เปิด **Command Prompt แบบ Run as administrator**
2. ดูสคริปต์ก่อน (ยังไม่ติดตั้งอะไร):
   ```cmd
   cd /d C:\Orch
   python orch.py install-startup --queue default --trigger boot
   ```
3. ติดตั้งจริง:
   ```cmd
   python orch.py install-startup --queue default --trigger boot --apply
   ```
4. ตรวจผล: เปิด Task Scheduler จะมี task ชื่อ **Orch Engine (default)** หรือใน PowerShell:
   ```powershell
   (Get-ScheduledTask 'Orch Engine (default)').Settings.ExecutionTimeLimit    # ต้องได้ PT0S
   (Get-ScheduledTask 'Orch Engine (default)').Triggers.Count                 # ต้องได้ 2
   Start-ScheduledTask 'Orch Engine (default)'                               # เริ่มทันทีโดยไม่ต้องรีสตาร์ท
   ```

| ตัวเลือก | ทำงานเมื่อ | สิทธิ์ของงาน | ใช้กับ |
|---|---|---|---|
| `--trigger boot` | เปิดเครื่อง (ไม่ต้องมีคน login) | SYSTEM | งานเบื้องหลังทั่วไป: SQL, script, HTTP |
| `--trigger boot --user DOMAIN\svc` | เปิดเครื่อง | account ที่ระบุ (ถามรหัสผ่านตอนติดตั้ง) | งานที่ต้องเข้า network share หรือใช้สิทธิ์ของ account นั้น |
| `--trigger logon [--user U]` | user login | user คนนั้น ใน session ของเขา | **งาน UI automation** (ต้องเห็นหน้าจอ) |

- งานทุกตัวในคิวรันด้วยสิทธิ์ของ account ที่เปิด engine ถ้าต้องใช้หลาย account ให้แยกเป็นหลายคิว และติดตั้ง engine แยกกัน
- **งาน UI automation** ให้แยกไว้คิวของตัวเอง (เช่น `ui`) แล้วใช้ `--trigger logon` เครื่องต้องตั้ง auto-login และห้าม lock หน้าจอ
  ห้ามใช้ `boot` กับงานประเภทนี้
- task แบบ logon รันได้เฉพาะตอนที่เจ้าของ task login อยู่ ถ้า GUI ขึ้น `ui: ○ stopped` ทั้งที่ user ของ robot login อยู่ ให้ตรวจว่า task ผูกกับใคร
  `(Get-ScheduledTask 'Orch Engine (ui)').Principal.UserId` (PowerShell แบบ Administrator) ถ้าไม่ใช่ user ของ robot ให้รัน
  `setup.bat -Queue ui -Trigger logon -User DOMAIN\rpa` ใหม่ หมายเหตุ: `install-startup --trigger logon` ที่ไม่ใส่ `--user` จะใช้บัญชีที่รันคำสั่ง
  ซึ่งตอนรันแบบ Administrator มักเป็นบัญชี admin ไม่ใช่ user ของ robot
- engine ที่เปิดจาก Task Scheduler ไม่มีหน้าต่าง ให้ดู log ที่ `logs\engine-<คิว>.log` หรือดูสถานะที่แถบบนของ GUI
- task มี trigger สองตัว: ตอนบูต (หรือตอน logon) และอีกตัวที่ทำซ้ำทุก 5 นาที ถ้า engine ตาย (crash หรือถูก kill) จะถูกเปิดใหม่ภายใน 5 นาที
  ระหว่างที่ engine ยังรันอยู่ การเปิดซ้ำจะถูกข้าม และ task ไม่มีเวลาหมดอายุ (ไม่ถูกหยุดที่ 72 ชั่วโมง)
- **การหยุด engine ที่ติดตั้งไว้**
  - หยุดชั่วคราว (เช่น ให้ engine อ่านตัวแปรแวดล้อมใหม่): `python orch.py stop-engine --queue default` แล้ว engine จะกลับมาเองภายใน 5 นาที
    (หรือสั่ง `Start-ScheduledTask 'Orch Engine (default)'` ทันที)
  - หยุดถาวร หรือตอนอัปเดตไฟล์ `orch.py`: ใช้ PowerShell แบบ Administrator
    ```powershell
    Disable-ScheduledTask 'Orch Engine (default)'      # กันไม่ให้ trigger ที่ทำซ้ำเปิด engine ใหม่
    python C:\Orch\orch.py stop-engine --queue default
    # ... อัปเดตไฟล์ ...
    Enable-ScheduledTask 'Orch Engine (default)'; Start-ScheduledTask 'Orch Engine (default)'
    ```
  - **อย่าใช้ End ใน Task Scheduler, `Stop-ScheduledTask` หรือ kill ใน Task Manager** เพราะเป็นการหยุดแบบกะทันหัน
    งานที่รันอยู่จะจบเป็น `engine lost` (นับเป็น attempt) และโปรเซสของงานอาจค้างต่อ ส่วนการ reboot ก็ให้ผลแบบเดียวกัน
    จึงควรสั่ง `stop-engine` ก่อน reboot ถ้ามีงานสำคัญกำลังรัน
- **PATH ของ SYSTEM:** งาน `command` ของ engine แบบ boot เห็นเฉพาะ PATH ระดับเครื่อง ไม่เห็น PATH ของ user
  ให้ใส่ path เต็มของโปรแกรม (เช่น `"C:\Program Files\Python312\python.exe" C:\jobs\x.py`) หรือใช้งานชนิด `python` ซึ่งใช้ interpreter ตัวเดียวกับ engine
- **ยกเลิกการติดตั้ง:** `Unregister-ScheduledTask -TaskName 'Orch Engine (default)' -Confirm:$false` (PowerShell แบบ Administrator)
- ถ้าย้ายโฟลเดอร์ Orch หรือเปลี่ยนตำแหน่ง DB ต้องสั่ง `install-startup ... --apply` ใหม่ เพราะ task จำ path เดิมไว้

### 9.3 หน้าเว็บจากนอกเครื่อง (Cloudflare Tunnel + Access)

> **Phase 2 ยังไม่ผ่าน UAT:** ขั้นตอนนี้ยังไม่ได้ลองครบกับบัญชี Cloudflare จริง ชื่อเมนูเขียนตามหน้า dashboard ที่เห็นเมื่อ 2026-11-29
> (Zero Trust รวมอยู่ในเมนูซ้ายของ `dash.cloudflare.com` แล้ว) ถ้าหาเมนูไม่เจอ ให้ใช้ช่อง **Quick search** มุมซ้ายบนพิมพ์ชื่อเมนู

หน้าเว็บของ Orch (`orch.py web`) รับเฉพาะ `127.0.0.1` เครื่องไม่ต้องเปิด port ขาเข้า คนนอกเข้าได้ทางเดียวคือผ่าน Cloudflare Tunnel
และต้องล็อกอินผ่าน Cloudflare Access ก่อนทุกครั้ง Orch ตรวจ token ของ Access เองอีกชั้น
ใครเข้าเว็บได้กำหนดใน Access policy ส่วนใครสั่งรันหรือยกเลิกได้กำหนดใน Orch (`web-user operator`) คนอื่นที่ผ่าน Access เป็น viewer (ดูอย่างเดียว)

**สิ่งที่ต้องมี:** บัญชี Cloudflare (Zero Trust แบบฟรีใช้ได้ไม่เกิน 50 คน), domain ที่ใช้ DNS ของ Cloudflare และสิทธิ์ Administrator บนเครื่อง Orch

0. **เตรียมบัญชี (ครั้งแรกครั้งเดียว):**
   - **Domain:** เมนู **Domains** ต้องมี domain ที่จะใช้ (สถานะ Active) ถ้ายังไม่มี ให้ **Add domain** แล้วเปลี่ยน nameserver ของ domain ตามที่ Cloudflare บอก
     บัญชีที่ไม่มี domain ใช้ Tunnel แบบมีชื่อ (ขั้น 3) ไม่ได้
   - **Zero Trust:** เมนู **Zero Trust → Overview** ถ้าขึ้นหน้า **Welcome to Cloudflare Zero Trust** แปลว่ายังไม่ได้ตั้ง ให้กด **Get started**
     ตั้งชื่อทีม (จะได้ Team domain `<ชื่อทีม>.cloudflareaccess.com`) แล้วเลือกแผน **Free** (หน้านี้อาจขอข้อมูลบัตร ผู้มีสิทธิ์จ่ายเงินขององค์กรต้องเป็นคนกรอก)
   - ถ้าเครื่องมี `cloudflared` ของงานอื่นอยู่แล้ว ให้ดูว่า Tunnel นั้นอยู่ในบัญชีไหน (เมนู **Networking → Tunnels** ของบัญชีนั้นจะเห็นชื่อเครื่องในส่วน connector)
     ถ้าอยู่ในบัญชีนี้ ข้ามขั้น 1–2 แล้วเพิ่ม hostname ในขั้น 3 ให้ Tunnel เดิมได้เลย ไม่ต้อง restart `cloudflared` และไม่กระทบ hostname อื่น
1. **สร้าง Tunnel:** เมนู **Networking → Tunnels → Create Tunnel** เลือก **Cloudflared** ตั้งชื่อ (เช่น `orch-<ชื่อเครื่อง>`)
   แล้วเลือก Windows หน้าเว็บจะให้คำสั่ง `cloudflared.exe service install <token>`
2. **ติดตั้ง `cloudflared` บนเครื่อง Orch:** ดาวน์โหลด `cloudflared-windows-amd64.msi` จากหน้าดาวน์โหลดของ Cloudflare แล้วติดตั้ง
   จากนั้นรันคำสั่งจากขั้น 1 ใน cmd แบบ Administrator **token นี้เป็นความลับ** ห้ามเก็บไว้ในไฟล์ของ Orch, repo หรือ chat
   (Orch ไม่ได้ติดตั้งหรือดูแล `cloudflared` ให้ มันเป็น Windows service ของตัวเอง)
3. **Public hostname ของ Tunnel:** ในหน้าของ Tunnel แท็บ **Public Hostname** (บางรุ่นชื่อ **Published application routes**) ตั้ง subdomain เช่น `orch.example.com`
   ให้ **Service = HTTP** และ **URL = `127.0.0.1:8765`** (ทำขั้น 5 ให้เสร็จก่อนหรือทันทีหลังขั้นนี้ เพื่อไม่ให้ hostname เปิดโดยไม่มีหน้าล็อกอิน)
4. **วิธีล็อกอิน:** เมนู **Zero Trust → Integrations → Identity providers** (รุ่นเก่า: **Settings → Authentication → Login methods**)
   เพิ่ม **Google**, **Microsoft Entra ID** และ/หรือ **One-time PIN**
   (One-time PIN ส่งรหัสทางอีเมล ใช้ได้กับทุกอีเมลรวมถึง Hotmail/Outlook ส่วนตัว)
5. **Access application:** เมนู **Zero Trust → Access controls → Applications → Add an application → Self-hosted** ใส่ domain เดียวกับขั้น 3
   เลือกวิธีล็อกอินจากขั้น 4 แล้วสร้าง policy แบบ **Allow** ที่ระบุอีเมลของคนที่ให้เข้า (หรือ domain อีเมลของบริษัท)
6. **คัดลอกค่า 2 ค่า** (ไม่ใช่ความลับ):
   - **Team domain** เช่น `myteam.cloudflareaccess.com` (ดูที่ **Zero Trust → Settings** หรือจาก URL ของหน้าล็อกอินในขั้น 10)
   - **Application Audience (AUD) Tag** ของ application ในขั้น 5 (หน้า Overview ของ application)
7. **ตั้งค่าบนเครื่อง Orch** (cmd แบบ Administrator; ต้องเป็น `/M` เพราะหน้าเว็บรันในนาม SYSTEM):
   ```cmd
   setx /M ORCH_WEB_TEAM myteam.cloudflareaccess.com
   setx /M ORCH_WEB_AUD <AUD tag>
   cd /d C:\Orch
   python orch.py web-user operator you@example.com
   ```
8. **เปิดงานให้สั่งจากเว็บได้:** ใน GUI ติ๊ก **Remote run** ของ Job ที่ต้องการ หรือ `python orch.py change <job> --remote-run`
   (Job ที่ไม่ได้ติ๊กไว้สั่งรันจากเว็บไม่ได้ แต่ยกเลิกได้)
9. **ติดตั้งหน้าเว็บ:** แตก zip ของ Orch แล้วรัน `setup.bat -Web` (port อื่นใช้ `-WebPort 8800` และต้องแก้ URL ในขั้น 3 ให้ตรง)
   setup จะลงทะเบียน task **Orch Web** (SYSTEM ตอนบูต + เปิดซ้ำทุก 5 นาทีถ้าตาย) แล้วตรวจว่าหน้าเว็บตอบ 401 (= ไม่มี token ถูกปฏิเสธ ซึ่งถูกต้อง)
10. **ทดสอบ (ต้องทำทุกครั้งหลังตั้งค่า):**
    - เปิด `https://orch.example.com` ใน **หน้าต่าง Incognito** ต้องเจอหน้าล็อกอินของ Cloudflare ก่อน ถ้าเห็นหน้า Orch ทันทีแปลว่าขั้น 5 ผิด ให้ปิด Tunnel ก่อนแก้
    - ล็อกอินด้วยอีเมลที่ไม่อยู่ใน policy ต้องเข้าไม่ได้
    - ล็อกอินด้วยอีเมลของ operator ต้องเห็นชื่อของตัวเองมุมบน และกด **รันเดี๋ยวนี้** ได้ จากนั้น `python orch.py web-user audit` ต้องมีบรรทัดของคำสั่งนั้น
    - ล็อกอินด้วยอีเมลที่ผ่าน Access แต่ไม่ได้เป็น operator ต้องกดปุ่มไม่ได้ และไม่เห็นแท็บหน้าจอสดกับวิดีโอ
    - **ยิง request ตรงในนาม viewer:** ล็อกอินเป็น viewer แล้วเปิด Console ของเบราว์เซอร์ (F12) พิมพ์
      `fetch('/api/jobs/<ชื่อ job>/run', {method: 'POST', headers: {'X-Orch-Request': '1'}}).then(r => r.status)` ต้องได้ `403`
    - operator ยกเลิกงานที่ยัง Pending ได้ (เช่น pause คิวด้วย `orch pause --queue <คิว>` ก่อนสั่งรัน แล้วกด **ยกเลิกงาน**) สถานะในเครื่องต้องเป็น `Cancelled`
      แล้ว `orch resume --queue <คิว>`
    - **วิธีล็อกอิน (ตามที่ตัดสินใจไว้ใน req §8):** ลองล็อกอินด้วย Google และด้วยอีเมล Hotmail/Outlook ส่วนตัวผ่าน One-time PIN อย่างละครั้ง
      ถ้าองค์กรใช้ Microsoft Entra ID ให้ลองด้วยบัญชีบริษัทหนึ่งครั้ง
    - ทำจากมือถือที่ปิด Wi-Fi ของบริษัท (ใช้เน็ตมือถือ) เพื่อยืนยันว่าเข้าจากนอกเครือข่ายได้

**ถ้ามีปัญหา:** ดู `C:\Orch\logs\web.log` (บันทึก method, path, status และอีเมล ไม่บันทึก token)
- `401 not signed in: ...` ทุก request: ค่า `ORCH_WEB_AUD` หรือ `ORCH_WEB_TEAM` ไม่ตรงกับ application ในขั้น 5–6
  (แก้ด้วย `setx /M` แล้ว `Stop-ScheduledTask 'Orch Web'; Start-ScheduledTask 'Orch Web'` เพื่อให้อ่านค่าใหม่)
- `503 cannot fetch Cloudflare Access signing keys`: เครื่องออกอินเทอร์เน็ตไป `https://<team>/cdn-cgi/access/certs` ไม่ได้ (proxy/firewall)
- หน้าเว็บไม่ขึ้นเลย: ดูว่า task **Orch Web** ทำงานอยู่ และ `cloudflared` service เป็น Running

**ปิดหน้าเว็บ:** `Disable-ScheduledTask 'Orch Web'; Stop-ScheduledTask 'Orch Web'` (PowerShell แบบ Administrator) และปิด Tunnel หรือ Access application
ใน Cloudflare engine และงานทั้งหมดทำงานต่อตามปกติ ส่วน `uninstall.bat` ลบ task **Orch Web** ให้ด้วย

#### 9.3.1 บริษัทที่มี Orch หลายเครื่อง: เมนูสลับเครื่อง

> **ลองกับ Cloudflare จริงแล้ว 2026-12-03:** 3 เครื่องใน Access application เดียว สลับได้ทุกทางโดยไม่ต้องล็อกอินซ้ำ และแต่ละเครื่องแสดงข้อมูลของตัวเอง

แต่ละเครื่องยังเป็น Orch คนละตัว (Job, คิว, operator และประวัติแยกกัน) และมีหน้าเว็บกับ hostname ของตัวเอง
เมนู **เครื่อง** มุมบนของหน้าเว็บเป็นแค่ทางลัดไปหน้าเว็บของเครื่องอื่น ไม่ได้รวมข้อมูลของหลายเครื่องไว้ในหน้าเดียว

1. ทำขั้น 1–3 ของ §9.3 ให้ทุกเครื่อง **แต่ละเครื่องต้องมี Tunnel ของตัวเอง** (ถ้าติดตั้ง connector ของ Tunnel เดียวกันไว้หลายเครื่อง
   Cloudflare จะสุ่มส่ง request ไปเครื่องไหนก็ได้ แล้วหน้าเว็บจะแสดงข้อมูลสลับเครื่องกัน) และตั้ง hostname คนละชื่อ เช่น `orch1.example.com`, `orch2.example.com`
2. ขั้น 5: สร้าง Access application **เดียว** แล้วเพิ่มทุก hostname ไว้ใน application นั้น ผู้ใช้จะล็อกอินครั้งเดียวแล้วสลับเครื่องได้
   ทุกเครื่องจึงใช้ `ORCH_WEB_AUD` ค่าเดียวกัน (ถ้าต้องการให้แต่ละเครื่องมีรายชื่อคนเข้าต่างกัน ให้แยก application แต่ตอนสลับเครื่องอาจต้องผ่านหน้า Access อีกครั้ง)
3. ขั้น 7: นอกจาก `ORCH_WEB_TEAM` / `ORCH_WEB_AUD` แล้ว ตั้งรายชื่อเครื่อง **เหมือนกันทุกเครื่อง** และตั้ง operator ให้แต่ละเครื่องแยกกัน:
   ```cmd
   setx /M ORCH_WEB_SITES "SRV-1=https://orch1.example.com;SRV-2=https://orch2.example.com"
   ```
   - ชื่อเครื่องยาวได้ 1–40 ตัวอักษร (ภาษาไทยได้) ห้ามซ้ำกัน ลิงก์ต้องเป็น `https://ชื่อเครื่อง` หรือ `https://ชื่อเครื่อง:port` เท่านั้น ไม่เกิน 20 เครื่อง
   - ลิงก์ของเครื่องนี้ต้องเป็นชื่อเดียวกับที่ผู้ใช้เปิดเว็บ (hostname ของ Tunnel) ไม่อย่างนั้นเมนูจะเลือก "เครื่องนี้" แทนชื่อในรายชื่อ
   - `setx` เก็บได้ไม่เกิน 1024 ตัวอักษร ถ้าเกินจะตัดทิ้งพร้อมแค่คำเตือน ให้ใช้ชื่อเครื่องสั้นๆ แล้วตรวจด้วย `echo %ORCH_WEB_SITES%` ในหน้าต่าง cmd ใหม่
   - ค่าที่ผิดทำให้หน้าเว็บไม่เริ่ม (`web.log` บอกว่าผิดตรงไหน) engine ไม่ได้รับผล
4. รีสตาร์ทหน้าเว็บให้อ่านค่าใหม่: `Stop-ScheduledTask 'Orch Web'; Start-ScheduledTask 'Orch Web'`
5. ทดสอบ: เปิดเว็บของเครื่อง 1 ต้องเห็นเมนู **เครื่อง** ที่เลือก SRV-1 ไว้ เลือก SRV-2 แล้วต้องไปที่ `https://orch2.example.com` แท็บเดิม
   และมุมบนต้องเป็นชื่อของคุณ (สิทธิ์ operator ของแต่ละเครื่องดูจากรายชื่อของเครื่องนั้น)

**ปิดเมนู:** `setx /M ORCH_WEB_SITES ""` แล้วรีสตาร์ท **Orch Web**

### 9.4 วิดีโอของงานที่ล้มเหลวและหน้าจอสด (คิว `ui`)

> **Phase 2B ยังไม่ผ่าน UAT:** ลองกับ ffmpeg จริงบนเครื่อง dev แล้ว (B5) แต่ยังไม่ได้ลองบนเครื่องจริงและจากมือถือผ่าน Tunnel

ตัวจับภาพ (`orch.py screen --queue ui`, task **Orch Screen (ui)**) รันใน session ของ user ที่ล็อกอินอยู่คู่กับ engine คิว `ui` โดยไม่ได้แก้ engine

- **วิดีโอ:** อัดหน้าจอทุกครั้งที่คิวมีงานรัน ถ้างานจบเป็น **Failed** หรือ **Dead** จะเก็บไฟล์ไว้ที่ `C:\Orch\videos\run-<id>-<n>.mp4`
  และ log ของ run จะมีบรรทัด `screen recording kept: ...` ถ้างานจบแบบอื่น (สำเร็จ ยกเลิก หรือกลับเป็น Pending) จะลบไฟล์ทิ้ง
  วิดีโอที่เก่ากว่า 7 วันจะถูกลบเอง (เปลี่ยนจำนวนวันด้วย `ORCH_VIDEO_DAYS` ข้างล่าง)
  ถ้าดิสก์ว่างน้อยกว่า 2,000 MB จะไม่อัด และ log ของ run จะมีบรรทัด `screen recording skipped`
- **หน้าจอสด:** operator กด **ดูหน้าจอสด** บนหน้าเว็บ แล้วจะเห็นภาพหน้าจออัปเดตทุก 2 วินาทีขณะคิวมีงานรัน (ดูอย่างเดียว ควบคุมเครื่องไม่ได้)
  เมื่อปิดภาพหรือซ่อนแท็บ เครื่องจะหยุดจับภาพภายในประมาณ 30 วินาที และถ้างานจบก่อนจะหยุดทันที
- **เต็มจอ:** ทั้งหน้าจอสดและวิดีโอมีปุ่ม **เต็มจอ** ใต้ภาพ ระหว่างเต็มจอยังเห็นเวลาของภาพและปุ่มหยุดดู
  ออกด้วย `Esc` หรือปุ่ม **ออกจากเต็มจอ** ถ้างานจบระหว่างดูหน้าจอสด จะออกจากเต็มจอและไปที่แท็บ Log เอง
  เบราว์เซอร์ที่ไม่รองรับ (เช่น iPhone) จะไม่มีปุ่มนี้ วิดีโอยังใช้ปุ่มเต็มจอของตัวเล่นได้
- **ใครดูได้:** เฉพาะ operator ในโหมดล็อกอิน (§9.3) ส่วน viewer และหน้าเว็บแบบ `--no-auth` จะไม่เห็นทั้งสองอย่าง
  การดูทุกครั้งถูกบันทึกใน `python orch.py web-user audit` (action `screen` และ `video`)

**ติดตั้ง:**
1. **ติดตั้ง ffmpeg** (Orch ไม่ได้แถม ffmpeg มาให้ เพราะ build ทั่วไปเป็น license GPL): ล็อกอินเป็น user ของ robot แล้วสั่ง `winget install Gyan.FFmpeg`
   หรือดาวน์โหลด `ffmpeg.exe` มาเอง แล้วตั้ง path ให้ทั้งเครื่องด้วย `setx /M ORCH_FFMPEG C:\Tools\ffmpeg\bin\ffmpeg.exe` (cmd แบบ Administrator)
2. ล็อกอินเป็น user ของ robot แล้วรัน **`setup-ui.bat -Screen`** (เท่ากับ `setup.bat -Queue ui -Trigger logon -Screen`)
   setup จะลงทะเบียน engine คิว `ui` และ task **Orch Screen (ui)** ของ user นั้น แล้วตรวจว่าตัวจับภาพเริ่มทำงาน
   ถ้าไม่พบ ffmpeg setup จะเตือน แต่ไม่หยุดการติดตั้ง
3. (ถ้าต้องการ) เปลี่ยนจำนวนวันที่เก็บวิดีโอ: `setx /M ORCH_VIDEO_DAYS 14` แล้ว `Stop-ScheduledTask 'Orch Screen (ui)'; Start-ScheduledTask 'Orch Screen (ui)'`

**ข้อจำกัด:**
- ถ้าตัดการเชื่อมต่อหรือย่อหน้าต่าง Remote Desktop ภาพที่จับได้อาจเป็นสีดำ (UiPath แบบ Attended ก็ทำงานไม่ได้ในสภาพนี้เช่นกัน)
- วิดีโออาจเริ่มช้ากว่างานประมาณ 1 วินาที และถ้าตัวจับภาพเริ่มใหม่ระหว่างงาน วิดีโอจะแบ่งเป็นหลายส่วน (`วิดีโอ 1`, `วิดีโอ 2`)
- วิดีโอและภาพสดอาจมีข้อมูลลูกค้าหรือรหัสผ่านบนจอ ไฟล์อยู่บนเครื่องนี้เท่านั้น และ `tools\backup_db.py` จะไม่ backup โฟลเดอร์ `videos`
  setup ตั้งสิทธิ์ของ `videos`, `screen`, `logs` (มีอีเมลของผู้ใช้เว็บ) และ `backup` (สำเนา `orch.db`) ให้ผู้ใช้ทั่วไปบนเครื่องเปิดอ่านไม่ได้
  (เข้าได้เฉพาะ SYSTEM, Administrators และ user ของ robot) ถ้าตั้ง `tools\backup_db.py` ให้เก็บที่อื่น ต้องตั้งสิทธิ์โฟลเดอร์นั้นเอง
  ถ้าติดตั้งเองโดยไม่ใช้ setup ต้องตั้งสิทธิ์นี้เอง

**ถ้ามีปัญหา:** ดู `C:\Orch\logs\screen-ui.log` (ตัวจับภาพ เช่น `not started: ffmpeg not found`) และ `C:\Orch\logs\ffmpeg-ui.log` (error ของ ffmpeg)
- หน้าเว็บขึ้นว่า "ตัวจับภาพของคิวนี้ไม่ทำงาน": task **Orch Screen (ui)** ไม่ได้รัน หรือ user ของ task ยังไม่ได้ล็อกอิน
- ตัวจับภาพไม่ยอมเริ่มใน session 0: task ถูกตั้งเป็นแบบ boot/SYSTEM ให้ติดตั้งใหม่ด้วย `setup-ui.bat -Screen`

**ปิดวิดีโอและหน้าจอสด:** `Disable-ScheduledTask 'Orch Screen (ui)'; Stop-ScheduledTask 'Orch Screen (ui)'` (ffmpeg หยุดตาม)
engine และหน้าเว็บทำงานต่อตามปกติ ถ้าไม่ต้องการวิดีโอที่เก็บไว้แล้ว ลบโฟลเดอร์ `C:\Orch\videos` ได้ ส่วน `uninstall.bat` ลบ task นี้ให้ด้วย (แต่ไม่ลบวิดีโอ)

## 10. การตั้งค่าระบบ

### 10.1 ตำแหน่งฐานข้อมูล
ลำดับที่ระบบใช้:
1. `--db PATH` (ใส่ก่อนคำสั่ง เช่น `python orch.py --db D:\orch\orch.db query`)
2. ตัวแปร `ORCH_DB`
3. `orch.db` ในโฟลเดอร์เดียวกับ `orch.py`

ตั้งค่า `ORCH_DB`:

| Shell | คำสั่ง |
|---|---|
| Command Prompt | `set ORCH_DB=D:\orch\orch.db` (ยกเลิกด้วย `set ORCH_DB=`) |
| PowerShell | `$env:ORCH_DB = "D:\orch\orch.db"` |
| ถาวร (ทั้งเครื่อง) | `setx /M ORCH_DB D:\orch\orch.db` (Administrator แล้วเปิดหน้าต่างใหม่) |

> **สำคัญ:** CLI, GUI และ engine ต้องชี้ไปที่ DB **ไฟล์เดียวกัน** ถ้าหน้าต่างหนึ่งตั้ง `ORCH_DB` แต่อีกหน้าต่างไม่ได้ตั้ง
> จะเห็นงานไม่ตรงกัน ดูว่าใช้ไฟล์ไหนอยู่ได้จากชื่อหน้าต่าง GUI และจากบรรทัดแรกของ log engine (`db ...`)
> ส่วน `GUI --db` ใช้ `python orch_gui.py --db PATH`

### 10.2 ไฟล์ log
- log ของแต่ละ run เก็บใน DB ดูด้วย `logs RUN_ID` หรือใน GUI
- log ของ engine อยู่ที่ `logs\engine-<คิว>.log` ข้างไฟล์ DB (หมุนไฟล์ทุก 5 MB เก็บย้อนหลัง 5 ไฟล์)
- log ของหน้าเว็บอยู่ที่ `logs\web.log` และ log ของตัวจับภาพอยู่ที่ `logs\screen-<คิว>.log` + `logs\ffmpeg-<คิว>.log` (§9.4)

### 10.3 ความลับ (connection string) และตัวแปรแวดล้อม
- ใช้ `--conn env:SALES_DB` แทนการใส่ connection string ตรง ๆ ระบบจะอ่านค่าตัวแปรตอนรันงาน
- ตัวแปรต้องอยู่ใน environment **ของ engine** ถ้า engine รันในนาม SYSTEM (boot task) ต้องตั้งเป็นตัวแปรระดับเครื่อง:
  ```cmd
  setx /M SALES_DB "Driver={ODBC Driver 18 for SQL Server};Server=db01;Database=sales;Trusted_Connection=yes;Encrypt=no"
  ```
  จากนั้น **รีสตาร์ท engine** (`python orch.py stop-engine --queue Q` แล้ว `Start-ScheduledTask` หรือรอไม่เกิน 5 นาที)
  เพราะ engine อ่าน environment ตอนเริ่มเท่านั้น
- ตัวแปรเฉพาะงานใส่ใน params `env` ได้ แต่ค่าจะถูกเก็บใน DB แบบข้อความธรรมดา
- `query --json` แสดง params ทั้งหมด ควรจำกัดสิทธิ์การเข้าถึงโฟลเดอร์ Orch
- ผู้ใช้ทุกคนที่ login เข้าเครื่องอ่าน `orch.db` ได้ (params ของ Job, output ของงาน, อีเมลใน `web_audit`) แม้หน้าเว็บจะซ่อน output จาก viewer
  **ห้ามเก็บรหัสผ่านใน params ของ Job** ให้ใช้ `env:` และให้เฉพาะคนในทีม login เข้าเครื่อง Orch ได้
- log ของงาน `http` ตัด query string และ `user:password@` ออกจาก URL แล้ว

### 10.4 ภาษาไทยและ encoding
- `command`/`powershell` อ่าน output ด้วย code page ของเครื่อง (Windows ภาษาไทยใช้ `cp874`) ภาษาไทยจึงแสดงถูกต้องโดยไม่ต้องตั้งค่า
- ถ้าโปรแกรมที่เรียกเขียน output เป็น UTF-8 ให้ใส่ `"encoding": "utf-8"` ใน params
- `python`, `sql`, `http` ใช้ UTF-8 เสมอ
- ใส่ `chcp 65001` ไว้ในคำสั่งเดียวกันไม่ช่วยให้ `echo` ของ cmd เป็น UTF-8
- ถ้าเครื่องไม่ได้ตั้ง locale ภาษาไทย ตัว cmd/PowerShell เองจะเขียนภาษาไทยไม่ได้ ควรใช้งานชนิด `python` แทน

### 10.5 Proxy
งาน `http` ใช้ proxy ของระบบ ถ้าเรียก URL ภายในองค์กรไม่ได้เพราะ proxy ให้ใส่ `"env": {"no_proxy": "*"}` ใน params

### 10.6 Backup และ restore ฐานข้อมูล

`orch.db` เก็บทุกอย่างของ Orch ไว้ในไฟล์เดียว ทั้งงาน, schedule, ประวัติการรัน และ log ของแต่ละ run ถ้าไฟล์นี้เสียหรือหาย
งานทั้งหมดจะหายไปด้วย **setup.bat ไม่ได้สร้างงาน backup ให้** ต้องสร้างเองครั้งเดียวหลังติดตั้งครั้งแรกตามข้อ 10.6.2

#### 10.6.1 สคริปต์ `tools\backup_db.py` ทำอะไร
- คัดลอก `orch.db` ด้วย backup API ของ SQLite **ระหว่างที่ engine ทำงานอยู่ได้เลย** ไม่ต้องหยุด engine หรือรอให้ไม่มีงานรัน
  (ห้าม copy `orch.db` ตรง ๆ ด้วย Explorer หรือ `copy` ระหว่างที่ engine เปิดอยู่ เพราะข้อมูลล่าสุดอาจยังอยู่ใน `orch.db-wal` ไฟล์ที่ได้จึงไม่ครบ)
- ตรวจไฟล์ที่ได้ด้วย `PRAGMA integrity_check` ถ้าไม่ผ่านจะลบไฟล์นั้นทิ้งและจบด้วย error (run จะเป็น Failed/Dead ให้เห็นใน GUI)
- ตั้งชื่อไฟล์ตามวันที่เป็น `orch-YYYYMMDD.db` ถ้ารันซ้ำในวันเดียวกันจะเขียนทับไฟล์ของวันนั้น
- เก็บไว้ **14 ไฟล์ล่าสุด** แล้วลบไฟล์ที่เก่ากว่า (ลบเฉพาะไฟล์ชื่อแบบ `orch-YYYYMMDD.db` ไฟล์อื่นในโฟลเดอร์จะไม่ถูกแตะ)
- setup.bat และ uninstall.bat ไม่แตะโฟลเดอร์ `backup`

| ตัวเลือก | ค่าตั้งต้น | ความหมาย |
|---|---|---|
| `--db PATH` | `ORCH_DB` หรือ `orch.db` ข้าง `orch.py` | DB ที่จะ backup (งานใน Orch ได้ `ORCH_DB` จาก engine อยู่แล้ว จึงไม่ต้องใส่) |
| `--dest DIR` | โฟลเดอร์ `backup` ข้าง DB (`C:\Orch\backup`) | โฟลเดอร์ที่เก็บไฟล์ backup |
| `--keep N` | 14 | จำนวนไฟล์ที่เก็บไว้ (อย่างน้อย 1) |

#### 10.6.2 ตั้งให้ backup ทุกคืน (ทำครั้งเดียวหลังติดตั้ง)
เปิด Command Prompt (ไม่ต้องเป็น Administrator แต่ account ต้องมีสิทธิ์เขียน `C:\Orch` ตาม §1.1) แล้วสั่ง:

```cmd
orch create backup-db --type python --file C:\Orch\tools\backup_db.py --cron "0 1 * * *" --retry 1 --desc "backup orch.db ทุกคืน"
orch run backup-db
orch runs --job backup-db
```

- ไม่ได้ใส่ `--queue` งานจึงอยู่คิว `default` ซึ่ง engine รันในนาม SYSTEM จึงเขียน `C:\Orch\backup` ได้ **อย่าใส่ไว้คิว `ui`**
  เพราะ user ของ robot อาจไม่มีสิทธิ์เขียน และ engine `ui` ทำงานเฉพาะตอนที่ user login อยู่
- `0 1 * * *` คือตี 1 ทุกคืน คิว `default` แยกจากคิว `ui` จึงรันพร้อมงาน RPA ได้โดยไม่ต้องรอกัน
- `orch run backup-db` คือสั่งรันทันที 1 ครั้งเพื่อทดสอบ รอสักครู่แล้ว `orch runs --job backup-db` ต้องเป็น `Succeeded`
  และใน log (`orch logs <RUN_ID>`) ต้องมีบรรทัด `backed up C:\Orch\orch.db -> C:\Orch\backup\orch-YYYYMMDD.db (... bytes)`
- ถ้าสั่ง `create` แล้วได้ error ว่ามีชื่อนี้อยู่แล้ว แปลว่าเคยสร้างไว้ก่อนแล้ว ไม่ต้องทำซ้ำ

ปรับแต่งภายหลัง:

| ต้องการ | คำสั่ง |
|---|---|
| เปลี่ยนเวลา (เช่น 23:30) | `orch change backup-db --cron "30 23 * * *"` (ใส่ schedule ใหม่ใน `change` จะแทนที่ schedule เดิมทั้งหมด) |
| เก็บไว้ 30 ไฟล์ | `orch change backup-db --args="--keep 30"` (ต้องเขียน `--args=` ติดกัน เพราะค่าขึ้นต้นด้วย `-`) |
| เก็บไว้ที่ดิสก์อื่น | `orch change backup-db --args="--dest D:\OrchBackup"` (ใส่หลายตัวพร้อมกันได้ เช่น `--args="--dest D:\OrchBackup --keep 30"`) |
| หยุด backup ชั่วคราว | `orch disable backup-db` แล้วเปิดกลับด้วย `orch enable backup-db` |

#### 10.6.3 ตรวจว่า backup ทำงานอยู่
- CLI: `orch runs --job backup-db --limit 7` ต้องเห็น `Succeeded` ทุกคืน
  ส่วน GUI ให้ดูที่แท็บ Queue / Runs (กรอง queue `default`) และแท็บ Jobs ช่อง next run ต้องเป็นตี 1 ของคืนถัดไป
- เปิด `C:\Orch\backup` ควรมีไฟล์ของทุกวันจนถึงเมื่อวาน และไม่เกิน 14 ไฟล์
- Orch ยังไม่มีระบบแจ้งเตือน ถ้า backup ล้มเหลว run จะเป็น `Dead` ให้เห็นใน GUI เท่านั้น จึงควรเปิดดูเป็นระยะ

#### 10.6.4 เก็บสำเนาไว้นอกเครื่อง
โฟลเดอร์ `backup` อยู่บนดิสก์เดียวกับ `orch.db` ถ้าดิสก์หรือเครื่องเสีย backup ก็จะหายไปพร้อมกัน
จึงควร copy ไปเก็บที่อื่นเป็นระยะ เช่น copy ด้วยมือ หรือใช้ระบบ backup ของบริษัทเก็บโฟลเดอร์ `C:\Orch\backup` รวมไปด้วย

ถ้าจะให้ Orch copy ไป network share เอง ต้องรู้ไว้ว่างานบนคิว `default` รันในนาม SYSTEM
เวลาเข้า network จะใช้ account ของเครื่อง (`DOMAIN\ชื่อเครื่อง$`) share ปลายทางจึงต้องให้สิทธิ์เขียนกับ account นั้นก่อน (ขอฝ่าย IT) ตัวอย่างงาน:

```cmd
orch create backup-copy --type command --command "robocopy C:\Orch\backup \\fileserver\OrchBackup\%COMPUTERNAME% orch-*.db /R:2 /W:30 & if errorlevel 8 (exit /b 1) else (exit /b 0)" --cron "30 1 * * *"
```
(robocopy ใช้ exit code 0–7 สำหรับกรณีที่สำเร็จ ส่วนท้ายของคำสั่งจึงแปลงเป็น 0 = สำเร็จ หรือ 1 = ล้มเหลว
ห้ามเขียนเป็น `%ERRORLEVEL%` เพราะ cmd แทนค่าตัวแปรนี้ก่อน robocopy จะรัน)

#### 10.6.5 Restore (กู้ฐานข้อมูลจาก backup)
ทำเมื่อ `orch.db` เสียหาย (เช่น GUI/CLI ขึ้น `database disk image is malformed`) หรือข้อมูลถูกลบไปโดยไม่ตั้งใจ
ระหว่างที่ restore จะไม่มีงานรัน เปิด **PowerShell แบบ Administrator** แล้วทำตามลำดับ:

1. ปิด task ของ Orch **ทุกตัว** (engine ทุกคิว, `Orch Web` และ `Orch Screen (...)`) เพื่อไม่ให้ trigger ที่ทำซ้ำทุก 5 นาทีเปิดขึ้นมาระหว่างที่ restore
   และปิดหน้าต่าง GUI ทุกหน้าต่าง:
   ```powershell
   Get-ScheduledTask 'Orch *' | Disable-ScheduledTask
   ```
2. หยุด engine ทุกคิวแบบปลอดภัย (งานที่รันอยู่จะกลับไปเป็น `Pending`) แล้วหยุดหน้าเว็บและตัวจับภาพ ซึ่งเปิด `orch.db` ค้างไว้เหมือนกัน:
   ```powershell
   orch stop-engine --queue default
   orch stop-engine --queue ui
   Get-ScheduledTask 'Orch Web', 'Orch Screen (*)' -ErrorAction SilentlyContinue | Stop-ScheduledTask
   ```
   ต้องได้ `engine stopped` หรือ `no running engine` ของทุกคิว
3. ย้ายไฟล์ DB ปัจจุบันออกไปเก็บไว้ (อย่าลบ เผื่อต้องใช้ตรวจสอบ) ต้องย้ายให้ครบทุกไฟล์ที่มี แล้ว copy ไฟล์ backup ที่ต้องการมาแทน:
   ```powershell
   cd C:\Orch
   mkdir broken-db
   Get-Item orch.db, orch.db-wal, orch.db-shm -ErrorAction SilentlyContinue | Move-Item -Destination broken-db\ -ErrorAction Stop
   if (Test-Path orch.db) { throw 'orch.db ยังถูกเปิดอยู่: ดูว่าปิด task และ GUI ครบแล้ว' }
   Copy-Item backup\orch-20261025.db orch.db
   ```
   ถ้าขึ้น error ว่าไฟล์ถูกใช้งานอยู่ (`being used by another process`) แปลว่ายังมีโปรแกรมเปิด DB อยู่ ห้ามข้ามขั้นนี้
4. ตรวจไฟล์ที่ได้: `orch query` ต้องแสดงงานครบ (ถ้า backup มาจาก Orch รุ่นเก่า คำสั่งนี้จะอัปเดตโครงสร้าง DB ให้เอง)
5. เปิด task กลับ แล้วสั่งให้ engine และหน้าเว็บเริ่มทันที:
   ```powershell
   Get-ScheduledTask 'Orch *' | Enable-ScheduledTask
   Start-ScheduledTask 'Orch Engine (default)'
   Get-ScheduledTask 'Orch Web' -ErrorAction SilentlyContinue | Start-ScheduledTask
   ```
   engine ของคิว `ui` และตัวจับภาพจะเปิดเองภายใน 5 นาทีถ้า user ของ robot login อยู่ ตรวจว่าทุกคิวทำงานแล้วได้จากแถบบนของ GUI

ผลของการ restore:
- ประวัติการรันและการแก้ไขงานที่เกิด**หลังเวลาของ backup จะหายไป** ถ้าสร้างหรือแก้งานหลังจากนั้นต้องทำใหม่
- `next_run_at` จะกลับไปเป็นค่าตอน backup รอบที่พลาดไปจะเป็นไปตาม missed policy ของแต่ละงาน (§5.5) งานที่ใช้ `run_all` อาจรันย้อนหลังหลายรอบ
- ถ้าตอน backup มีงานกำลังรันอยู่ engine จะตั้ง run นั้นเป็น `engine lost` แล้ว retry ตามที่ตั้งไว้ (§9) จึงอาจมีงานรันซ้ำ
  ดังนั้นงานต้อง idempotent ตามที่ต้องเป็นอยู่แล้ว

#### 10.6.6 Backup ก่อนอัปเดตหรือย้ายเครื่อง
setup.bat ไม่แตะ `orch.db` อยู่แล้ว แต่ถ้าจะให้มั่นใจขึ้น ให้ backup ก่อนติดตั้งทับ ใช้สคริปต์จากโฟลเดอร์ zip ที่แตกไว้ได้เลย:

```cmd
python <โฟลเดอร์ที่แตก zip>\Orch\tools\backup_db.py --db C:\Orch\orch.db --dest %USERPROFILE%\Desktop\orch-backup
```

ถ้าจะย้ายไปเครื่องใหม่ ให้ติดตั้ง Orch บนเครื่องใหม่ก่อน แล้ว restore ตามข้อ 10.6.5 โดยใช้ไฟล์ backup จากเครื่องเดิม
path ในงาน (เช่น ตำแหน่งสคริปต์หรือ `UiRobot.exe`) ต้องมีอยู่จริงบนเครื่องใหม่ด้วย

## 11. ใช้งานจาก PowerShell

ทุกคำสั่งที่แสดงผลรองรับ `--json` (`query`, `runs`) จึงใช้ร่วมกับ `ConvertFrom-Json` ได้:
```powershell
cd C:\Orch

# งานทั้งหมดและเวลารันถัดไป
python orch.py query --json | ConvertFrom-Json | Format-Table name, job_type, queue, enabled, next_run_at

# run ที่ล้มเหลววันนี้
$today = Get-Date -Format 'yyyy-MM-dd'
python orch.py runs --status Dead --limit 200 --json | ConvertFrom-Json |
    Where-Object { $_.finished_at -like "$today*" } | Format-Table id, job_name, error

# สั่งรันแล้วรอจนจบ
$id = ((python orch.py run etl) -split '#')[1].Split(' ')[0]
python orch.py logs $id --follow

# สร้างงานจากรายการ
@('site-a','site-b') | ForEach-Object {
    python orch.py create "ping-$_" --type http --url "https://$_.example.com/health" --every 5m
}
```
exit code: 0 = สำเร็จ, 2 = ข้อมูลผิดหรือหางานไม่เจอ, 3 = engine ของคิวนั้นรันอยู่แล้ว, 4 = lock ของ engine ถูกยึดไประหว่างทำงาน

## 12. ย้ายงานจาก Windows Task Scheduler

| Task Scheduler | Orch |
|---|---|
| Daily 02:00 | `--cron "0 2 * * *"` |
| Weekly จันทร์ 07:30 | `--cron "30 7 * * 1"` |
| Monthly วันที่ 1 เวลา 06:00 | `--cron "0 6 1 * *"` |
| Repeat every 15 minutes | `--every 15m` (หรือ `--cron "*/15 * * * *"` ถ้าต้องการให้ตรงนาที 0/15/30/45) |
| One time | `--at "2026-12-31 23:00"` |
| At startup | `--startup` (รันเมื่อ engine เริ่ม ถ้าติดตั้ง engine แบบ boot ก็คือตอนเปิดเครื่อง) |
| Start a program `C:\x.bat` | `--type command --command "C:\x.bat" --cwd C:\` |
| Start `powershell -File x.ps1` | `--type powershell --file x.ps1` |
| Stop task if runs longer than | `--timeout` (วินาที) |
| If the task fails, restart every | `--retry` + `--retry-delay` |
| Run whether user is logged on or not | engine แบบ `--trigger boot` |
| Run only when user is logged on | engine แบบ `--trigger logon` (คิวแยก) |

ขั้นตอนแนะนำ:
1. สร้างงานใน Orch โดยใส่ `--disabled` ไว้ก่อน แล้วลองกด Run now จนผลถูกต้อง
2. ปิด (Disable) task เดิมใน Task Scheduler
3. `enable` งานใน Orch แล้วดูผลรอบแรกตามเวลาจริง
4. เมื่อมั่นใจแล้วจึงลบ task เดิม
5. ตรวจว่างานรันซ้ำได้โดยไม่เสียหาย (idempotent) เพราะ Orch อาจรันซ้ำเมื่อมีการ retry หรือการกู้คืนหลัง engine ตาย

## 13. แก้ปัญหา

| อาการ | สาเหตุที่เป็นไปได้ | วิธีแก้ |
|---|---|---|
| งานค้าง `Pending` ไม่รันเลย | ไม่มี engine ของคิวนั้นเปิดอยู่ | ดูแถบบนของ GUI ถ้าเป็น ○ stopped ให้เปิด engine ของคิวนั้น |
| | คิวถูก pause | `resume --queue Q` |
| | เป็นรอบ retry ที่ยังไม่ถึงเวลา `not_before` | รอ หรือดูเวลาใน `runs --json` |
| | งานอื่น priority สูงกว่าหรือรันนานอยู่ | ดูงานที่ `Running` ในคิวเดียวกัน |
| schedule ไม่ทำงาน | งานถูก disable หรือ schedule `at` รันไปแล้ว | `query` ดูช่อง ENABLED และ NEXT RUN |
| `error: job 'x' not found` ทั้งที่เพิ่งสร้าง | ใช้ DB คนละไฟล์ (เช่น ตั้ง `ORCH_DB` ในหน้าต่างเดียว) | ดู[หัวข้อ 10.1](#101-ตำแหน่งฐานข้อมูล) ล้างด้วย `set ORCH_DB=` |
| engine ออกทันทีพร้อม `already running` | มี engine ของคิวนี้เปิดอยู่แล้ว (อาจเป็นตัวที่ Task Scheduler เปิดไว้) | ใช้ตัวเดิม หรือหยุดตัวเดิมด้วย `stop-engine` ก่อน ถ้า engine เดิมตายไปแล้ว lock จะหมดอายุเองใน 30 วินาที |
| `stop-engine`: `no running engine for queue` | ไม่มี engine ของคิวนั้นรันอยู่ (หรือตายไปแล้ว) | ดูแถบบนของ GUI ไม่ต้องทำอะไรเพิ่ม |
| engine กลับมาเองหลัง `stop-engine` | trigger ที่ทำซ้ำทุก 5 นาทีของ task | `Disable-ScheduledTask` ก่อน (ดู[หัวข้อ 9.2](#92-ตั้งให้-engine-เปิดเองตอนเปิดเครื่อง-แนะนำสำหรับเครื่องที่ใช้งานจริง)) |
| งาน `command` ใช้ได้ตอนรันเอง แต่ engine แบบ boot หาโปรแกรมไม่เจอ | SYSTEM ไม่เห็น PATH ของ user | ใส่ path เต็มของโปรแกรม |
| run จบเป็น `Dead` ด้วย `engine lost` | engine ตายระหว่างงานรัน (ไฟดับ, ถูก kill) | ถ้ามี WARN ว่า pid ยังมีชีวิต ให้ตรวจใน Task Manager ว่างานเดิมยังรันอยู่หรือไม่ |
| ภาษาไทยใน log เพี้ยน | encoding ไม่ตรงกับที่โปรแกรมเขียนออกมา | ดู[หัวข้อ 10.4](#104-ภาษาไทยและ-encoding) |
| `sql`: `pyodbc is not installed` | ยังไม่ได้ติดตั้ง หรือติดตั้งแบบ `--user` ซึ่ง SYSTEM มองไม่เห็น | `python -m pip install pyodbc` ใน prompt แบบ Administrator (ด้วย Python ตัวเดียวกับที่รัน engine) |
| `sql`: `environment variable 'X' is not set` | ตัวแปรไม่อยู่ใน environment ของ engine | ดู[หัวข้อ 10.3](#103-ความลับ-connection-string-และตัวแปรแวดล้อม) แล้วรีสตาร์ท engine |
| `sql`: `'GO' batch separators are not supported` | สคริปต์มี `GO` | แยกเป็นหลายงานแล้วต่อด้วย `--after` |
| `http`: `request failed` | DNS, firewall หรือ proxy | ลองใส่ `no_proxy` และทดสอบ URL จากเครื่องเดียวกัน |
| `install-startup --apply` ล้มเหลว | ไม่ได้เปิดแบบ Administrator | เปิด Command Prompt ด้วย Run as administrator |
| ดับเบิลคลิก `setup.bat` แล้วไม่มีอะไรเกิดขึ้น | กด No ที่ UAC หรือ account ไม่มีสิทธิ์ Administrator | รันใหม่แล้วกด Yes หรือให้ผู้ดูแลเครื่องรันให้ |
| setup: `ไม่พบ Python และเครื่องนี้ไม่มี winget` | Windows รุ่นเก่าหรือถูกปิด winget | วาง `python-3.12.x-amd64.exe` ไว้ข้าง `setup.bat` แล้วรันใหม่ |
| setup: winget ล้มเหลว | ไม่มีอินเทอร์เน็ตหรือติด proxy | ใช้ตัวติดตั้ง Python แบบ offline ตามด้านบน |
| setup: `ติดตั้ง pyodbc ไม่สำเร็จ` | ไม่มีอินเทอร์เน็ต | วางไฟล์ `pyodbc-*.whl` ไว้ข้าง `setup.bat` แล้วรันใหม่ (จำเป็นเฉพาะงาน `sql` กับ SQL Server) |
| setup ล้มกลางทางตอนอัปเดต | ดูขั้นที่ล้มใน `logs\setup-*.log` | สคริปต์เปิด engine เดิมกลับให้แล้ว แก้สาเหตุแล้วรัน `setup.bat` ใหม่ |
| PowerShell ปฏิเสธการรันสคริปต์ | นโยบายองค์กร (Group Policy) บังคับ ExecutionPolicy | ให้ IT อนุญาต หรือใช้วิธี[ติดตั้งเอง](#12-ติดตั้งเอง) |
| GUI เปิดไม่ขึ้นเมื่อดับเบิลคลิก `orch_gui.py` | Windows เปิดไฟล์ด้วย editor | ใช้ `orch_gui.bat` แทน |
| งาน `.bat` ที่เปิดโปรแกรมอื่นถูก kill แล้วโปรแกรมนั้นยังค้าง | เกิดได้เฉพาะช่วงสั้น ๆ ทันทีที่งานเริ่ม | kill เองใน Task Manager (ปกติระบบใช้ Job Object ฆ่าลูกหลานทั้งหมดให้แล้ว) |

## 14. สรุปคำสั่ง

```text
python orch.py [--db PATH] <คำสั่ง>

init                                    สร้างฐานข้อมูล
create NAME --type T [params] [options] [schedules]
change NAME [เฉพาะที่ต้องการเปลี่ยน]
query [NAME] [--json]                   รายการงาน
run NAME                                รันทันที
runs [--queue Q] [--status S] [--job NAME] [--limit N] [--json]
end RUN_ID                              ยกเลิก run
logs RUN_ID [--follow]                  ดู log
enable NAME | disable NAME | delete NAME
pause [--queue Q] | resume [--queue Q]
prune [--days N]                        ล้างประวัติ (ค่าเริ่มต้น 30 วัน) และ audit ของเว็บที่เก่ากว่า ORCH_AUDIT_DAYS (ค่าเริ่มต้น 365 วัน)
engine [--queue Q] [--poll 1.0]         รัน engine ของคิว
stop-engine [--queue Q] [--wait SEC]    หยุด engine ของคิวอย่างปลอดภัย (งานที่รันอยู่กลับเป็น Pending)
install-startup --queue Q --trigger boot|logon [--user U] [--apply]
install-startup --web [--port 8765] [--apply]   ลงทะเบียน task 'Orch Web' (SYSTEM ตอนบูต)
install-startup --screen --queue Q [--user U] [--apply]   ลงทะเบียน task 'Orch Screen (Q)' (ตอน logon, ต้องมี ffmpeg)
screen --queue Q [--poll 1.0]           ตัวจับภาพของคิว: วิดีโอของงานที่ล้มเหลว + หน้าจอสด (ต้องรันใน session ที่ล็อกอิน)
web-user list | operator EMAIL | viewer EMAIL | remove EMAIL   สิทธิ์ของผู้ใช้เว็บ (ไม่อยู่ในรายชื่อ = viewer)
web-user audit [--limit N]              ดูว่าใครสั่งอะไรจากเว็บ
web [--no-auth] [--port 8765] [--bind 127.0.0.1]   เปิดหน้าเว็บ (ต้องตั้ง ORCH_WEB_TEAM + ORCH_WEB_AUD หรือใส่ --no-auth = ดูอย่างเดียว)

params : --command --file --args --cwd --conn --query --query-file --url --method
         --body --header K:V (ซ้ำได้) --expect --params JSON
options: --queue --priority --timeout --retry --retry-delay --backoff --dedup allow|skip|coalesce
         --missed skip|run_once|run_all --after JOB --after-on success|failure|always --desc --disabled
         --remote-run | --no-remote-run
schedule: --cron EXPR --every INTERVAL --at 'YYYY-MM-DD HH:MM' --startup (ซ้ำได้)
```

ดูรายละเอียดของแต่ละคำสั่งด้วย `python orch.py <คำสั่ง> --help`
