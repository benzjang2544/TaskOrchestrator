# คำขอถึงฝ่าย IT: ตั้ง Cloudflare Tunnel + Access ให้หน้าเว็บของ Orch

เขียนเมื่อ 2026-11-29 · ผู้ขอ: `<ชื่อผู้ขอ>` · เครื่อง: `TEST-PC` (ช่วงทดสอบ ก่อนย้ายไปเครื่องจริง)

## ขอเพื่ออะไร

Orch (ตัวจัดคิวงานอัตโนมัติ รวมถึงงาน UiPath) มีหน้าเว็บให้ดูสถานะงาน สั่งรัน และยกเลิกงานจากมือถือ โดยไม่ต้อง Remote Desktop
หน้าเว็บรันบนเครื่อง Orch และรับเฉพาะ `127.0.0.1:8765` คนนอกต้องเข้าผ่าน Cloudflare Tunnel และล็อกอินผ่าน Cloudflare Access เท่านั้น

- ไม่ต้องเปิด port ขาเข้าบน firewall เพราะ `cloudflared` ต่อออกไปหา Cloudflare เอง
- Orch ตรวจ token ของ Access อีกชั้น (ลายเซ็น RS256, AUD, issuer และวันหมดอายุ) และตอบ 401 ทุก request ที่ไม่มี token
- ใช้ Cloudflare Zero Trust แบบ Free ได้ (ไม่เกิน 50 คน)

## สิ่งที่ขอให้ IT ทำ

0. **ถ้าบัญชียังไม่เคยใช้ Zero Trust:** เมนู Zero Trust → Overview → **Get started** ตั้งชื่อทีมแล้วเลือกแผน Free
1. **Hostname:** subdomain บน domain ของบริษัทที่ใช้ DNS ของ Cloudflare เช่น `orch-test.<domain>`
2. **Tunnel:** เครื่อง `TEST-PC` มี service `cloudflared` แบบ token รันอยู่แล้ว (ของ project อื่น)
   - ถ้า Tunnel นั้นอยู่ในบัญชีของบริษัท ให้เพิ่ม public hostname ในข้อ 1 เข้าไปใน Tunnel นั้น
     โดยตั้ง **Service = HTTP** และ **URL = `127.0.0.1:8765`** ไม่ต้อง restart `cloudflared` และไม่กระทบ hostname อื่น
   - ถ้าไม่ใช่ ให้สร้าง Tunnel ใหม่แล้วติดตั้ง connector บนเครื่องเอง **ไม่ต้องส่ง token ของ Tunnel ให้ผู้ขอ**
3. **วิธีล็อกอิน:** Google และ One-time PIN (และ Microsoft Entra ID ถ้าบริษัทใช้) เมนู Zero Trust → Integrations → Identity providers
4. **Access application (ต้องทำก่อนหรือพร้อมกับข้อ 2):** Self-hosted ครอบ hostname ในข้อ 1
   ให้ policy แบบ **Allow** ระบุอีเมลรายคน ห้ามใช้ "Everyone"
   - `<อีเมล operator 1>`
   - `<อีเมล viewer สำหรับทดสอบ (ถ้ามี)>`
5. **อนุญาตให้เครื่องออกไปที่** `https://<team>.cloudflareaccess.com/cdn-cgi/access/certs` (ถ้ามี proxy หรือ firewall ขาออก)

## ค่าที่ขอให้ส่งกลับ (ไม่ใช่ความลับ)

| ค่า | ตัวอย่าง |
|---|---|
| Hostname | `orch-test.<domain>` |
| Team domain | `<team>.cloudflareaccess.com` |
| Application Audience (AUD) Tag ของ application ในข้อ 4 | ตัวอักษรยาวประมาณ 64 ตัว |

## วิธีตรวจว่าตั้งถูก (IT ทำได้ทันทีหลังตั้ง)

1. เปิด `https://orch-test.<domain>` ในหน้าต่าง Incognito ต้องเจอหน้าล็อกอินของ Cloudflare ก่อน
   ถ้าเห็นหน้าอื่นทันทีโดยไม่ต้องล็อกอิน ให้ลบ hostname ออกก่อน แล้วตรวจข้อ 4
2. ล็อกอินด้วยอีเมลที่ไม่อยู่ใน policy ต้องเข้าไม่ได้
3. ล็อกอินด้วยอีเมลใน policy จะเห็น `502 Bad Gateway` ถ้าผู้ขอยังไม่ได้เปิดหน้าเว็บของ Orch ซึ่งถือว่าถูกต้อง

## หลังได้ค่า ผู้ขอทำต่อเองบนเครื่อง

`setx /M ORCH_WEB_TEAM` / `ORCH_WEB_AUD`, กำหนด operator และรัน `setup.bat -Web` ตาม `docs/MANUAL.md` §1.3 ส่วน ค
ถ้าจะปิดหน้าเว็บ IT ปิด hostname หรือ Access application ได้ทันที งานของ Orch บนเครื่องทำงานต่อตามปกติ

รายละเอียดเพิ่มเติม: `docs/MANUAL.md` §9.3 และ `docs/security-check.md`
