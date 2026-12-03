<#
  Orch update: update an existing Orch install in one run (run via update.bat, which asks for Administrator).
  It does what docs\MANUAL.md §1.3 steps 2-9 do by hand, for every queue already installed:

  1. read what is installed from Task Scheduler ('Orch Engine (<queue>)': install folder, Python, boot/logon, user)
     and who may write the install folder (accounts once given -AllowUser keep their access)
  2. wait until no run is Running (-NoWait: go on; a run still running goes back to Pending and runs again)
  3. back up orch.db with tools\backup_db.py from this folder, to <install folder>\backup\pre-update-<time>
  4. ask to close the GUI windows that are open
  5. setup.ps1 once per queue: boot queues first ('default' first), then logon queues (with -User of their task).
     setup.ps1 stops and restarts the web page and the screen helper of that queue if they are installed.
  6. check: the same tasks as before, all Ready or Running, the same jobs; -TestJob NAME also runs a job and waits for it

  It never installs a queue, the web page or the screen helper that was not installed before, except -Web
  (passed to the first setup run: needs ORCH_WEB_TEAM / ORCH_WEB_AUD, see docs\MANUAL.md §1.3 part C).
  A machine without Orch: use setup.bat.

  Example: update.bat
           update.bat -TestJob backup-db
           update.bat -NoWait -Yes          (no questions: for a remote session)
#>
param(
    [string]$TestJob = '',
    [switch]$NoWait,
    [switch]$Yes,
    [switch]$Web
)

$ErrorActionPreference = 'Stop'
$Src = $PSScriptRoot.TrimEnd('\')
$Setup = Join-Path $Src 'setup.ps1'
$script:Step = 'เริ่มต้น'

function Step([string]$Text) {
    $script:Step = $Text
    Write-Host ''
    Write-Host "==> $Text" -ForegroundColor Cyan
}

function Ok([string]$Text) { Write-Host "    OK  $Text" -ForegroundColor Green }
function Warn([string]$Text) { Write-Host "    !!  $Text" -ForegroundColor Yellow }

function Invoke-Orch([string]$Py, [string]$OrchPy, [string]$Db, [string[]]$ArgList) {
    # Runs an orch.py verb and returns its stdout as text; throws on a non-zero exit code
    $oldPref = $ErrorActionPreference
    $oldEnc = [Console]::OutputEncoding
    $ErrorActionPreference = 'Continue'
    $env:PYTHONIOENCODING = 'utf-8'
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    try {
        $out = & $Py @(@($OrchPy, '--db', $Db) + $ArgList) 2>&1
        $code = $LASTEXITCODE
    } finally {
        [Console]::OutputEncoding = $oldEnc
        $ErrorActionPreference = $oldPref
    }
    $text = ($out | ForEach-Object { "$_" }) -join "`n"
    if ($code -ne 0) { throw "orch.py $($ArgList -join ' ') จบด้วย exit code $code`n$text" }
    return $text
}

function Get-OrchJson([string]$Py, [string]$OrchPy, [string]$Db, [string[]]$ArgList) {
    $text = Invoke-Orch $Py $OrchPy $Db ($ArgList + @('--json'))
    if (-not $text.Trim()) { return @() }
    # PowerShell 5.1 hands a JSON array over as one object: the pipe unrolls it
    return @(ConvertFrom-Json $text | ForEach-Object { $_ })
}

function Read-EngineArguments([string]$Arguments) {
    # The task's arguments as install-startup writes them: "<dir>\orch.py" --db "<dir>\orch.db" engine --queue <queue>
    # (quotes only around a path with spaces). Returns @{ OrchPy; Db } or $null.
    if ($Arguments -notmatch '^\s*"?(?<py>[^"]*?orch\.py)"?\s+--db\s+"?(?<db>[^"]*?)"?\s+engine\b') { return $null }
    return @{ OrchPy = $Matches['py']; Db = $Matches['db'] }
}

function Get-InstalledQueues {
    # One entry per 'Orch Engine (<queue>)' task, read from what install-startup registered
    $queues = @()
    foreach ($t in @(Get-ScheduledTask -TaskName 'Orch Engine (*)' -ErrorAction SilentlyContinue)) {
        if ($t.TaskName -notmatch '^Orch Engine \((.+)\)$') { continue }
        $queue = $Matches[1]
        $a = $t.Actions[0]
        $parsed = Read-EngineArguments $a.Arguments
        if (-not $parsed) {
            throw "อ่าน task '$($t.TaskName)' ไม่ออก (Arguments: $($a.Arguments)) ให้อัปเดตเองตาม docs\MANUAL.md §1.3"
        }
        $logon = [bool]($t.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' })
        $queues += [pscustomobject]@{
            Queue  = $queue
            Task   = $t.TaskName
            Dir    = Split-Path $parsed.OrchPy
            Db     = $parsed.Db
            Py     = Join-Path (Split-Path $a.Execute) 'python.exe'
            Logon  = $logon
            User   = $(if ($logon) { $t.Principal.UserId } else { '' })
        }
    }
    # boot queues first ('default' first of all), then logon queues: the same order as MANUAL §1.3
    return @($queues | Sort-Object @{ Expression = { $_.Logon } }, @{ Expression = { $_.Queue -ne 'default' } }, Queue)
}

function Get-ExtraWriters([string]$Dir, [string[]]$Except) {
    # Accounts with their own Modify entry on the install folder, other than the built-in groups and the logon
    # engines' users (setup.ps1 adds those itself): the accounts once given -AllowUser and the admins who ran setup.
    # setup.ps1 does not remember -AllowUser, so passing these again keeps their access as it is now.
    $skip = @{ 'S-1-5-18' = 1; 'S-1-5-32-544' = 1; 'S-1-5-32-545' = 1; 'S-1-3-0' = 1 }
    foreach ($u in $Except) {
        try { $skip[([Security.Principal.NTAccount]$u).Translate([Security.Principal.SecurityIdentifier]).Value] = 1 } catch {}
    }
    $out = @()
    foreach ($r in (Get-Acl $Dir).Access) {
        if ($r.IsInherited -or $r.AccessControlType -ne 'Allow') { continue }
        if (($r.FileSystemRights -band [Security.AccessControl.FileSystemRights]::Modify) -ne
            [Security.AccessControl.FileSystemRights]::Modify) { continue }
        try { $sid = $r.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value }
        catch { continue }  # an account that no longer exists
        if ($skip.ContainsKey($sid)) { continue }
        $skip[$sid] = 1
        try { $out += $r.IdentityReference.Translate([Security.Principal.NTAccount]).Value } catch {}
    }
    return $out
}

function Confirm-Go([string]$Question) {
    if ($Yes) { return }
    $a = Read-Host "$Question [Y/n]"
    if ($a -and $a -notmatch '^(y|yes|ใช่)$') { throw 'ยกเลิกโดยผู้ใช้ ยังไม่ได้เปลี่ยนอะไร' }
}

# ---------------------------------------------------------------------------

$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host 'ต้องรันด้วยสิทธิ์ Administrator: ดับเบิลคลิก update.bat แล้วกด Yes ที่หน้าต่าง UAC' -ForegroundColor Red
    exit 1
}

$queues = Get-InstalledQueues
if (-not $queues) {
    Write-Host 'ไม่พบ Orch ที่ติดตั้งไว้ในเครื่องนี้ (ไม่มี task "Orch Engine (...)") ให้ติดตั้งใหม่ด้วย setup.bat' -ForegroundColor Red
    exit 1
}
$dirs = @($queues | ForEach-Object { $_.Dir.TrimEnd('\').ToLower() } | Select-Object -Unique)
if ($dirs.Count -ne 1) {
    Write-Host "engine แต่ละคิวใช้โฟลเดอร์ต่างกัน ($($dirs -join ', ')) สคริปต์นี้อัปเดตให้ไม่ได้ ให้ทำเองตาม docs\MANUAL.md §1.3" -ForegroundColor Red
    exit 1
}
$InstallDir = $queues[0].Dir.TrimEnd('\')
$Db = $queues[0].Db
$OldOrch = Join-Path $InstallDir 'orch.py'
$Py = $queues[0].Py
if ($Db -ine (Join-Path $InstallDir 'orch.db')) {
    Write-Host "ฐานข้อมูลอยู่ที่ $Db ไม่ใช่ orch.db ในโฟลเดอร์ติดตั้ง setup.bat ใช้แบบนี้ไม่ได้ ให้ทำเองตาม docs\MANUAL.md §1.3" -ForegroundColor Red
    exit 1
}
if ($Src -ieq $InstallDir) {
    Write-Host "ให้รัน update.bat จากโฟลเดอร์ที่แตก zip ใหม่ ไม่ใช่จาก $InstallDir" -ForegroundColor Red
    exit 1
}

New-Item -ItemType Directory -Force -Path (Join-Path $InstallDir 'logs') | Out-Null
$Started = Get-Date
$LogFile = Join-Path $InstallDir ("logs\update-{0:yyyyMMdd-HHmmss}.log" -f $Started)
Start-Transcript -Path $LogFile | Out-Null

$done = @()
try {
    Step 'สภาพเดิมของเครื่อง'
    Ok "โฟลเดอร์ติดตั้ง $InstallDir · Python $Py"
    foreach ($q in $queues) {
        Ok ("คิว '{0}': {1}" -f $q.Queue, $(if ($q.Logon) { "logon ของ $($q.User)" } else { 'boot (SYSTEM)' }))
    }
    $tasksBefore = @(Get-ScheduledTask -TaskName 'Orch*' | Select-Object TaskName, State, @{ n = 'User'; e = { $_.Principal.UserId } })
    $tasksBefore | Format-Table -AutoSize | Out-String | Write-Host
    $logonUsers = @($queues | Where-Object { $_.Logon } | ForEach-Object { $_.User })
    $allow = @(Get-ExtraWriters $InstallDir $logonUsers)
    if ($allow) { Ok "บัญชีที่เขียนโฟลเดอร์ได้อยู่แล้วและจะเขียนได้ต่อ: $($allow -join ', ')" }
    $jobsBefore = @(Get-OrchJson $Py $OldOrch $Db @('query'))
    Ok "มี Job $($jobsBefore.Count) ตัว"
    Confirm-Go "อัปเดต Orch ที่ $InstallDir ด้วยไฟล์จาก $Src ทั้ง $($queues.Count) คิว?"

    Step 'ตรวจงานที่รันอยู่'
    while ($true) {
        $running = @(Get-OrchJson $Py $OldOrch $Db @('runs', '--status', 'Running'))
        if (-not $running) { Ok 'ไม่มีงานรันอยู่'; break }
        foreach ($r in $running) { Warn "run #$($r.id) '$($r.job_name)' คิว '$($r.queue)' รันอยู่ตั้งแต่ $($r.started_at)" }
        if ($NoWait) { Warn '-NoWait: ไปต่อ งานเหล่านี้จะกลับเป็น Pending แล้วรันใหม่หลังอัปเดต'; break }
        Write-Host '    รอให้จบ ตรวจใหม่ทุก 15 วินาที (กด Ctrl+C เพื่อเลิก ยังไม่ได้เปลี่ยนอะไร)'
        Start-Sleep -Seconds 15
    }

    Step 'backup ฐานข้อมูล'
    $dest = Join-Path $InstallDir ("backup\pre-update-{0:yyyyMMdd-HHmmss}" -f $Started)
    $oldPref = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Py -I (Join-Path $Src 'tools\backup_db.py') --db $Db --dest $dest 2>&1 | ForEach-Object { "    $_" } | Out-Host
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $oldPref }
    $copy = Get-ChildItem -Path $dest -Filter 'orch-*.db' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($code -ne 0 -or -not $copy) { throw "backup ไม่สำเร็จ (exit code $code) ยังไม่ได้เปลี่ยนอะไร" }
    Ok "$($copy.FullName) ($([math]::Round($copy.Length / 1KB)) KB) ถ้าต้องย้อนกลับ ดู docs\MANUAL.md §10.6.5"

    Step 'ตรวจหน้าต่าง GUI ที่เปิดอยู่'
    $guis = @(Get-CimInstance Win32_Process -Filter "Name LIKE 'python%.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match 'orch_gui\.py' })
    if ($guis) {
        foreach ($g in $guis) {
            $o = Invoke-CimMethod -InputObject $g -MethodName GetOwner -ErrorAction SilentlyContinue
            Warn "GUI ของ $($o.Domain)\$($o.User) (PID $($g.ProcessId)) เปิดอยู่"
        }
        Confirm-Go 'ปิด GUI ทุกหน้าต่างแล้ว (หรือยอมให้เปิดค้างไว้) ไปต่อ?'
    } else { Ok 'ไม่มี GUI เปิดอยู่' }

    $first = $true
    foreach ($q in $queues) {
        Step "อัปเดตคิว '$($q.Queue)' ด้วย setup.ps1"
        $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $Setup, '-InstallDir', $InstallDir, '-Queue', $q.Queue)
        if ($q.Logon) { $argList += @('-Trigger', 'logon', '-User', $q.User) } else { $argList += @('-Trigger', 'boot') }
        if ($allow) { $argList += @('-AllowUser', ($allow -join ',')) }
        if ($Web -and $first) { $argList += '-Web' }
        & powershell.exe @argList
        if ($LASTEXITCODE -ne 0) {
            throw "setup.ps1 ของคิว '$($q.Queue)' ไม่สำเร็จ (setup เปิด engine เดิมของคิวนี้กลับให้แล้ว) ดู $InstallDir\logs\setup-*.log"
        }
        $done += $q.Queue
        $first = $false
    }

    Step 'ตรวจผลหลังอัปเดต'
    $problems = 0
    $tasksAfter = @(Get-ScheduledTask -TaskName 'Orch*')
    $tasksAfter | Select-Object TaskName, State, @{ n = 'User'; e = { $_.Principal.UserId } } |
        Format-Table -AutoSize | Out-String | Write-Host
    foreach ($t in $tasksBefore) {
        $now = $tasksAfter | Where-Object { $_.TaskName -eq $t.TaskName }
        if (-not $now) { Warn "task '$($t.TaskName)' หายไป"; $problems++ }
        elseif ("$($now.State)" -notin @('Ready', 'Running')) { Warn "task '$($t.TaskName)' อยู่ในสถานะ $($now.State)"; $problems++ }
    }
    if (-not $problems) { Ok "task ครบ $($tasksBefore.Count) ตัวเท่าเดิม ทุกตัว Ready หรือ Running" }

    $NewOrch = Join-Path $InstallDir 'orch.py'
    $jobsAfter = @(Get-OrchJson $Py $NewOrch $Db @('query'))
    $missing = @($jobsBefore | Where-Object { $_.name -notin @($jobsAfter | ForEach-Object { $_.name }) })
    if ($missing) { Warn "Job หายไป: $(($missing | ForEach-Object { $_.name }) -join ', ')"; $problems++ }
    else { Ok "Job ครบ $($jobsAfter.Count) ตัว" }
    foreach ($j in $jobsBefore) {
        $n = $jobsAfter | Where-Object { $_.name -eq $j.name }
        if ($n -and $j.next_run_at -and $n.next_run_at -ne $j.next_run_at -and
            $j.next_run_at -gt ('{0:yyyy-MM-dd HH:mm:ss}' -f (Get-Date))) {
            Warn "เวลารันถัดไปของ '$($j.name)' เปลี่ยนจาก $($j.next_run_at) เป็น $($n.next_run_at)"; $problems++
        }
    }

    if ($TestJob) {
        Step "ลองรัน Job '$TestJob'"
        Write-Host (Invoke-Orch $Py $NewOrch $Db @('run', $TestJob))
        $status = ''
        for ($i = 0; $i -lt 60; $i++) {
            Start-Sleep -Seconds 5
            $last = @(Get-OrchJson $Py $NewOrch $Db @('runs', '--job', $TestJob, '--limit', '1'))
            if ($last) { $status = $last[0].status }
            if ($status -in @('Succeeded', 'Failed', 'Dead', 'Cancelled')) { break }
        }
        if ($status -eq 'Succeeded') { Ok "run #$($last[0].id) Succeeded" }
        else { Warn "run ล่าสุดของ '$TestJob' เป็น '$status' (ดู orch logs $($last[0].id))"; $problems++ }
    }

    Write-Host ''
    if ($problems) {
        Write-Host "============ อัปเดตแล้ว แต่มี $problems เรื่องต้องดู (บรรทัด !! ด้านบน) ============" -ForegroundColor Yellow
        $rc = 2
    } else {
        Write-Host '==================== อัปเดตเสร็จแล้ว ====================' -ForegroundColor Green
        $rc = 0
    }
    Write-Host "  คิวที่อัปเดต   : $($done -join ', ')"
    Write-Host "  backup         : $($copy.FullName)"
    Write-Host "  log            : $LogFile และ $InstallDir\logs\setup-*.log"
    Write-Host '  ต่อไป          : เปิด GUI ดูว่าทุกคิวเป็น ● running แล้วจดผลใน docs\runbook.md'
} catch {
    Write-Host ''
    Write-Host "อัปเดตไม่สำเร็จที่ขั้น: $script:Step" -ForegroundColor Red
    Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
    if ($done) {
        Warn "คิวที่อัปเดตแล้ว: $($done -join ', ') คิวที่เหลือยังใช้โปรแกรมเดิมและทำงานอยู่"
        Warn 'แก้สาเหตุแล้วรัน update.bat ใหม่ได้เลย (คิวที่อัปเดตแล้วจะถูกติดตั้งซ้ำ ไม่เสียหาย)'
    }
    Write-Host "  ดูรายละเอียดใน $LogFile"
    $rc = 1
} finally {
    Stop-Transcript | Out-Null
}
exit $rc
