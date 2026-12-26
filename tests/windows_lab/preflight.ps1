# A successful process launch alone does not establish an interactive desktop.
$ErrorActionPreference = 'Stop'
$session = (Get-Process -Id $PID).SessionId
if ($env:WB_LAB -ne 'github-hosted' -or $env:GITHUB_ACTIONS -ne 'true' -or
    $session -le 0 -or ![Environment]::UserInteractive) {
    throw 'Expected an interactive GitHub-hosted Windows runner'
}

[void][Reflection.Assembly]::LoadFrom((Resolve-Path 'windows\bin\WinBack.exe').Path)
Add-Type -AssemblyName System.Windows.Forms
$form = New-Object System.Windows.Forms.Form
$form.Text = 'WinBack test desktop'
$field = New-Object System.Windows.Forms.TextBox
$form.Controls.Add($field)
try {
    $form.Show()
    $form.Activate()
    [void]$field.Focus()
    for ($i = 0; $i -lt 50; $i++) {
        [System.Windows.Forms.Application]::DoEvents()
        if ($field.Focused -and [Grant]::GetForegroundWindow() -eq $form.Handle) { break }
        Start-Sleep -Milliseconds 50
    }
    $interactive = $field.Focused -and [Grant]::GetForegroundWindow() -eq $form.Handle
    $os = (Get-CimInstance -ClassName Win32_OperatingSystem).Caption
    Write-Host "OS=$os session=$session console=$([SessionGuard]::ConsoleId) active=$([SessionGuard]::Active($session)) focus=$interactive"
    if (!$interactive -or ![SessionGuard]::Active($session)) { throw 'No active desktop' }
} finally {
    $form.Dispose()
}

foreach ($path in @('Google\Chrome\Application\chrome.exe', 'Microsoft Office\root\Office16\WINWORD.EXE',
    'Microsoft Office\root\Office16\EXCEL.EXE', 'Microsoft Office\root\Office16\POWERPNT.EXE',
    'Tencent\Weixin\Weixin.exe', 'Tencent\WeChat\WeChat.exe')) {
    $program = @($env:ProgramFiles, $env:ProgramFilesX86, [Environment]::GetFolderPath('ProgramFilesX86')) |
        Where-Object { $_ } | ForEach-Object { Get-Item -LiteralPath (Join-Path $_ $path) -ErrorAction SilentlyContinue } |
        Select-Object -First 1
    $version = if ($program) { $program.VersionInfo.FileVersion } else { 'absent' }
    Write-Host "$path $version"
}
python --version
