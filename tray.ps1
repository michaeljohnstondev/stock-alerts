# Tray launcher for the stock-alerts terminal.
#
# Starts the data server (port 8000) and the website (port 3000) with no
# windows, and puts an icon by the clock. Right-click it:
#   Open terminal - opens localhost:3000/terminal
#   Restart       - stops and starts both servers
#   Quit          - stops both servers and removes the icon
# Double-clicking the icon also opens the terminal.
# Server output goes to state\tray_api.log and state\tray_web.log.
#
# Run it with:  powershell -WindowStyle Hidden -ExecutionPolicy Bypass -File tray.ps1

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$root = 'C:\dev\stock-alerts'
$url = 'http://localhost:3000/terminal'
$state = Join-Path $root 'state'

# One tray icon at a time.
$created = $false
$mutex = New-Object System.Threading.Mutex($true, 'stock-alerts-tray', [ref]$created)
if (-not $created) {
    Start-Process $url
    exit
}

function Start-Hidden($cmd, $dir) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = 'cmd.exe'
    $psi.Arguments = "/c $cmd"
    $psi.WorkingDirectory = $dir
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    [System.Diagnostics.Process]::Start($psi)
}

function Test-Port($port) {
    $c = New-Object System.Net.Sockets.TcpClient
    try { $c.Connect('127.0.0.1', $port); $true } catch { $false } finally { $c.Close() }
}

$script:procs = @()

function Start-Servers {
    # Skip a server that's already up (e.g. one Claude started).
    if (-not (Test-Port 8000)) {
        $script:procs += Start-Hidden "C:\Python313\python.exe -m uvicorn api.main:app --port 8000 > `"$state\tray_api.log`" 2>&1" $root
    }
    if (-not (Test-Port 3000)) {
        $script:procs += Start-Hidden "C:\nvm4w\nodejs\npm.cmd run dev > `"$state\tray_web.log`" 2>&1" (Join-Path $root 'web')
    }
}

function Stop-Servers {
    # /T takes the whole tree (cmd -> npm -> node, cmd -> python).
    foreach ($p in $script:procs) {
        if ($p -and -not $p.HasExited) { & taskkill.exe /PID $p.Id /T /F | Out-Null }
    }
    $script:procs = @()
}

# A small green candlestick icon.
$bmp = New-Object System.Drawing.Bitmap 16, 16
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.Clear([System.Drawing.Color]::Transparent)
$green = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(38, 166, 154))
$red = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(239, 83, 80))
$g.FillRectangle($red, 2, 5, 4, 7);   $g.FillRectangle($red, 3, 2, 2, 13)
$g.FillRectangle($green, 10, 3, 4, 8); $g.FillRectangle($green, 11, 1, 2, 13)
$g.Dispose()
$icon = [System.Drawing.Icon]::FromHandle($bmp.GetHicon())

$tray = New-Object System.Windows.Forms.NotifyIcon
$tray.Icon = $icon
$tray.Text = 'stock-alerts terminal'
$tray.Visible = $true

$menu = New-Object System.Windows.Forms.ContextMenuStrip
$open = $menu.Items.Add('Open terminal')
$restart = $menu.Items.Add('Restart')
$quit = $menu.Items.Add('Quit')
$tray.ContextMenuStrip = $menu

$open.add_Click({ Start-Process $url })
$tray.add_DoubleClick({ Start-Process $url })
$restart.add_Click({
    Stop-Servers
    Start-Sleep -Seconds 2
    Start-Servers
    $tray.ShowBalloonTip(2000, 'stock-alerts', 'Restarted', 'Info')
})
$quit.add_Click({
    Stop-Servers
    $tray.Visible = $false
    $tray.Dispose()
    [System.Windows.Forms.Application]::Exit()
})

Start-Servers

# Open the browser once the website answers (up to ~40s).
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 2000
$script:tries = 0
$timer.add_Tick({
    $script:tries++
    if ((Test-Port 3000) -or $script:tries -ge 20) {
        $timer.Stop()
        Start-Process $url
    }
})
$timer.Start()

[System.Windows.Forms.Application]::Run()
$mutex.ReleaseMutex()
