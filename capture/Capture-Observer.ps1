param([switch]$Elevated)

$ErrorActionPreference = 'Stop'
$pktmon = Join-Path ([Environment]::SystemDirectory) 'pktmon.exe'

function Invoke-PacketMonitor {
    # Windows PowerShell reports stderr from native commands as an ErrorRecord.
    $ErrorActionPreference = 'Continue'
    $message = (& $pktmon @args 2>&1 | ForEach-Object { $_.ToString() }) -join "`n"
    [pscustomobject]@{ Code = $LASTEXITCODE; Message = $message.Trim() }
}

function Assert-PacketMonitorSucceeded($Result, $Action) {
    if ($Result.Code -ne 0) {
        throw "$Action（$($Result.Code)）`n$($Result.Message)"
    }
}

function Test-OwnedFilter($Result, $Name) {
    if ($Result.Code -ne 0) { return $false }
    $rows = [regex]::Matches($Result.Message, '(?m)^[ \t]*\d+[ \t]+[^\r\n]+')
    return $rows.Count -eq 1 -and $rows[0].Value -match ('^[ \t]*\d+[ \t]+' + [regex]::Escape($Name) + '(\s|$)')
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    try {
        if ($Elevated) { throw '当前窗口没有管理员权限。' }
        $powershell = Join-Path $PSHOME 'powershell.exe'
        $arguments = '-NoProfile -ExecutionPolicy Bypass -File "{0}" -Elevated' -f $PSCommandPath
        Start-Process -FilePath $powershell -Verb RunAs -ArgumentList $arguments -ErrorAction Stop
        exit 0
    } catch {
        Write-Host "无法启动管理员窗口。$($_.Exception.Message)" -ForegroundColor Red
        [void](Read-Host '按 Enter 关闭')
        exit 1
    }
}

$exitCode = 0
$started = $false
$filterAdded = $false
$lockHeld = $false
$work = $null
$captureCompleted = $false
$archiveWritten = $false
$mutex = [Threading.Mutex]::new($false, 'Global\LongyuanObserverPacketCapture')
try {
    if (-not (Test-Path -LiteralPath $pktmon -PathType Leaf)) {
        throw '找不到 Windows 自带的 PktMon。请使用 Windows 10 20H2 或更新版本。'
    }

    Write-Host '请在原来能连接设备的 Windows 电脑上取样。'
    Write-Host '待提示开始后，用原 Observer 连接设备，按这里的说明操作。'
    $target = ([string](Read-Host '输入设备或网关 IPv4 地址，直接按 Enter 则按默认端口抓包')).Trim()
    $address = $null
    if ($target -and ($target -notmatch '^\d{1,3}(\.\d{1,3}){3}$' -or
        -not [Net.IPAddress]::TryParse($target, [ref]$address) -or $address.ToString() -ne $target)) {
        throw 'IPv4 地址格式有误。请重新运行，输入 Observer 连接框里填写的地址。'
    }
    $model = ([string](Read-Host '机型（Observer15 / Observer20 / 2.3.1b / 2.4.1，直接按 Enter 跳过）')).Trim()
    $action = ([string](Read-Host '要复现的操作（录波 / 故障记录 / 调试，直接按 Enter 跳过）')).Trim()
    if ($model -notmatch '^[\w.\-]{0,16}$') { $model = '' }
    if ($action -notmatch '^[\w一-龥.\-]{0,16}$') { $action = '' }

    try { $lockHeld = $mutex.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $lockHeld = $true }
    if (-not $lockHeld) { throw '已有一个 Observer 抓包窗口在运行。' }
    $status = Invoke-PacketMonitor status
    $filters = Invoke-PacketMonitor filter list
    # An unloaded driver returns ERROR_FILE_NOT_FOUND for both queries.
    $driverAbsent = $status.Code -eq 2 -and $filters.Code -eq 2
    $isStopped = $status.Code -eq 0 -and $status.Message -match '^(?:Packet Monitor (?:is )?not running\.?|数据包监视器没有运行。|数据包监视器未运行。)$'
    $filtersEmpty = $filters.Code -eq 0 -and $filters.Message -match '^(?:No packet filters (?:are )?(?:specified|set|configured)\.?|未指定数据包筛选器。)$'
    if (-not ($driverAbsent -or ($isStopped -and $filtersEmpty))) {
        throw "检测到 PktMon 已启用、已有筛选器或无法确认空闲状态。请联系现有抓包的操作人员。`n$($status.Message)`n$($filters.Message)"
    }

    $token = [guid]::NewGuid().ToString('N').Substring(0, 8)
    $filterName = "Obs$token"
    $label = @($model, $action) | Where-Object { $_ } | Select-Object -First 1
    $name = 'Observer-Capture-{0}-{1}' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $token
    if ($label) { $name = "【$label】$name" }
    $work = Join-Path $PSScriptRoot $name
    New-Item -ItemType Directory -Path $work | Out-Null
    $etl = Join-Path $work 'observer.etl'
    $pcap = Join-Path $work 'observer.pcapng'
    $notes = Join-Path $work 'session.txt'
    $archive = "$work.zip"

    $filterArgs = @('filter', 'add', $filterName, '-t', 'UDP', '-p', '8090', '8091')
    if ($target) { $filterArgs += @('-i', $target) }
    $added = Invoke-PacketMonitor @filterArgs
    Assert-PacketMonitorSucceeded $added '添加 UDP 端口筛选器失败'
    $filterAdded = $true
    if (-not (Test-OwnedFilter (Invoke-PacketMonitor filter list) $filterName)) {
        throw '无法确认当前只有本脚本添加的筛选器。'
    }

    $result = Invoke-PacketMonitor start --capture --comp nics --pkt-size 0 --file-name $etl --file-size 64 --log-mode circular
    Assert-PacketMonitorSucceeded $result '启动抓包失败'
    $started = $true
    $startTime = (Get-Date).ToString('o')
    Write-Host '抓包已开始。请在 180 秒内连接设备，完整做一遍要复现的操作（录波请一直等到它出结果或报错）。' -ForegroundColor Green
    Write-Host '操作完成后回到这里按 Enter 停止，也会在 180 秒后自动停止。'
    $watch = [Diagnostics.Stopwatch]::StartNew()
    while ($watch.Elapsed.TotalSeconds -lt 180) {
        if ([Console]::KeyAvailable -and [Console]::ReadKey($true).Key -eq [ConsoleKey]::Enter) { break }
        Start-Sleep -Milliseconds 200
    }
    $captureCompleted = $true
} catch {
    $exitCode = 1
    Write-Host $_.Exception.Message -ForegroundColor Red
} finally {
    if ($started) {
        $stopped = Invoke-PacketMonitor stop
        if ($stopped.Code -ne 0) {
            $exitCode = 1
            $captureCompleted = $false
            Write-Warning "停止抓包失败，请让现场管理员检查 PktMon 状态。`n$($stopped.Message)"
        }
    }
    if ($filterAdded) {
        if (Test-OwnedFilter (Invoke-PacketMonitor filter list) $filterName) {
            $removed = Invoke-PacketMonitor filter remove
            if ($removed.Code -ne 0) { Write-Warning "筛选器清理失败。`n$($removed.Message)" }
        } else {
            Write-Warning '当前筛选器状态已变化，请让现场管理员检查。'
        }
    }
    if ($lockHeld) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}

try {
    if ($captureCompleted -and (Test-Path -LiteralPath $etl -PathType Leaf)) {
        $endTime = (Get-Date).ToString('o')
        $result = Invoke-PacketMonitor etl2pcap $etl --out $pcap
        if ($result.Code -ne 0) {
            # Some Windows versions call this conversion pcapng.
            $result = Invoke-PacketMonitor pcapng $etl -o $pcap
        }
        $content = @("开始 $startTime", "结束 $endTime", 'UDP 8090 ↔ 8091')
        if ($target) { $content += "设备或网关 $target" }
        if ($model) { $content += "机型 $model" }
        if ($action) { $content += "复现操作 $action" }
        $content += 'Observer 窗口上的提示（录波结果、报错等），请照抄一行：'
        $content += ([string](Read-Host '录波/操作结果提示（直接按 Enter 跳过）')).Trim()
        $content += $result.Message
        # UTF-8 with BOM: Notepad on the field PC shows Chinese correctly, and
        # this file is never GBK — the mojibake in earlier notes came from
        # reading the original program's GBK text as UTF-8.
        Set-Content -LiteralPath $notes -Value $content -Encoding UTF8
        $artifact = $etl
        if ($result.Code -eq 0 -and (Test-Path -LiteralPath $pcap -PathType Leaf) -and
            (Get-Item -LiteralPath $pcap).Length -gt 0) {
            $artifact = $pcap
        } else {
            Write-Warning '转换为 pcapng 失败，压缩包将包含原始 ETL。'
        }
        Compress-Archive -LiteralPath $artifact, $notes -DestinationPath $archive
        $archiveWritten = $true
        # Delete only the temporary files made by this invocation, after saving the ZIP.
        Remove-Item -LiteralPath $etl, $notes
        if (Test-Path -LiteralPath $pcap -PathType Leaf) { Remove-Item -LiteralPath $pcap }
        Remove-Item -LiteralPath $work
    } elseif ($captureCompleted) {
        throw '已停止抓包，未找到 PktMon 文件。'
    }
} catch {
    $exitCode = 1
    Write-Warning $_.Exception.Message
}
if ($archiveWritten) {
    Write-Host "请回传下面的文件。`n$archive" -ForegroundColor Green
} elseif ($work -and (Test-Path -LiteralPath $work)) {
    Write-Host "已有文件保存于 $work"
}
[void](Read-Host '按 Enter 关闭')
exit $exitCode
