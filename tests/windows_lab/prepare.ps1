# Disposable GitHub runner only. Never use a consumer profile or a license key.
$ErrorActionPreference = 'Stop'
if ($env:WB_LAB -ne 'github-hosted' -or $env:GITHUB_ACTIONS -ne 'true' -or
    $env:GITHUB_EVENT_NAME -ne 'workflow_dispatch' -or [IntPtr]::Size -ne 8) { throw 'Hosted runner only' }
$work = Join-Path $env:RUNNER_TEMP 'wb-programs'
New-Item -Type Directory -Path $work -ErrorAction Stop | Out-Null

function Get-SignedProgram($url, $name, $sha, $vendor) {
    $path = Join-Path $work $name
    & curl.exe -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 20 --max-time 260 --retry 1 -o $path $url
    if ($LASTEXITCODE) { throw "download failed ($LASTEXITCODE)" }
    $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
    $sig = Get-AuthenticodeSignature -FilePath $path
    Write-Host "LAB-package $name sha256=$actual signature=$($sig.Status)"
    if ($actual -ne $sha -or $sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch $vendor) {
        throw 'Hash or publisher check failed'
    }
    return $path
}

if ($env:WB_CLASSIC -eq 'true') {
    # SHA-256 from microsoft/winget-pkgs, Tencent.WeChat 3.9.12.57 (classic).
    $wx = Get-SignedProgram 'https://dldir1v6.qq.com/weixin/Windows/WeChatSetup.exe' 'WeChatClassic.exe' `
        'C29FC05630CFC95EF6483F6B5B52AABFE74265BB260E210E78AE437D305D8990' 'Tencent'
    $dest = Join-Path $work 'wx'
    & 7z.exe x -y "-o$dest" $wx | Out-Null
    if ($LASTEXITCODE) { throw 'NSIS extraction failed' }
    $binary = Get-Item -LiteralPath (Join-Path $dest '[3.9.12.57]\WeChat.exe')
    $sig = Get-AuthenticodeSignature -LiteralPath $binary.FullName
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Tencent') {
        throw 'WeChat publisher check failed'
    }
    Write-Host "LAB-WeChat Classic version=$($binary.VersionInfo.FileVersion)"
    New-Item -Type File -Path (Join-Path $work 'wx-ready') | Out-Null
    return
}

# SHA-256 from microsoft/winget-pkgs, Tencent.WeChat.Universal 4.2.2.13.
try {
    $wx = Get-SignedProgram 'https://dldir1v6.qq.com/weixin/Universal/Windows/WeChatWin_4.2.2.exe' 'WeChatWin.exe' `
        'B844DE4F3A13C3BCA14B5946FAC657C91CC4A2BFAA7F61FA227CFD9E28BB58E3' 'Tencent'
    $dest = Join-Path $work 'wx'
    & 7z.exe x -y "-o$dest" $wx | Out-Null
    if ($LASTEXITCODE) { throw 'NSIS extraction failed' }
    $archive = @(Get-ChildItem $dest -Recurse -Filter 'install.7z' -File)
    if ($archive.Count -ne 1) { throw 'Missing the application payload' }
    & 7z.exe x -y "-o$dest" $archive[0].FullName | Out-Null
    if ($LASTEXITCODE) { throw 'Payload extraction failed' }
    $binary = @(Get-ChildItem $dest -Recurse -Filter 'Weixin.exe' -File)
    if ($binary.Count -ne 1) { throw "found $($binary.Count) Weixin executables" }
    $sig = Get-AuthenticodeSignature -FilePath $binary[0].FullName
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Tencent') {
        throw 'Weixin publisher check failed'
    }
    Write-Host "LAB-Weixin version=$($binary[0].VersionInfo.FileVersion)"
    New-Item -Type File -Path (Join-Path $work 'wx-ready') | Out-Null
} catch { throw "Weixin preparation failed. $($_.Exception.Message)" }

# SHA-256 from microsoft/winget-pkgs, Microsoft.Office 16.0.20527.20150.
if ($env:WB_VIEWER -ne 'true') { return }
try {
    $setup = Get-SignedProgram 'https://officecdn.microsoft.com/pr/wsus/setup.exe' 'setup.exe' `
        'DAEA2A1C2BEEF16E88DDED58916B9C4D816FF247E76EE5EBB41C3810FEE16BE1' 'Microsoft Corporation'
    # Microsoft Office16.admx L_ViewerMode, only on the fresh hosted VM.
    $policy = 'HKLM:\Software\Policies\Microsoft\Office\16.0\Common\Licensing'
    New-Item -Path $policy -Force | Out-Null
    New-ItemProperty -Path $policy -Name ViewerMode -Value 1 -PropertyType DWord -Force | Out-Null
    if ((Get-ItemPropertyValue $policy -Name ViewerMode) -ne 1) { throw 'Viewer mode unavailable' }
    Write-Host 'LAB-Office ViewerMode=1 AutoActivate=0'
    # Disable optional diagnostic data / connected experiences, and the
    # first-run opt-in wizard on this disposable account (Office16.admx).
    function Set-ViewerPolicy($branch, $key, $value) {
        $path = "HKCU:\Software\Policies\Microsoft\Office\$branch"
        New-Item -Path $path -Force | Out-Null
        New-ItemProperty -Path $path -Name $key -Value $value -PropertyType DWord -Force | Out-Null
    }
    Set-ViewerPolicy 'common\clienttelemetry' 'sendtelemetry' 3
    Set-ViewerPolicy '16.0\common\privacy' 'disconnectedstate' 2
    Set-ViewerPolicy '16.0\common\general' 'shownfirstrunoptin' 1
    Set-ViewerPolicy '16.0\firstrun' 'bootedrtm' 1
    $config = Join-Path $work 'office.xml'
    @'
<Configuration>
  <Add OfficeClientEdition="64" Channel="Current">
    <Product ID="O365ProPlusRetail">
      <Language ID="en-us" />
      <ExcludeApp ID="Access" />
      <ExcludeApp ID="Groove" />
      <ExcludeApp ID="Lync" />
      <ExcludeApp ID="OneDrive" />
      <ExcludeApp ID="OneNote" />
      <ExcludeApp ID="Outlook" />
      <ExcludeApp ID="OutlookForWindows" />
      <ExcludeApp ID="Publisher" />
      <ExcludeApp ID="Teams" />
    </Product>
  </Add>
  <Display Level="None" AcceptEULA="TRUE" />
  <Property Name="AUTOACTIVATE" Value="0" />
</Configuration>
'@ | Set-Content -Encoding ASCII -LiteralPath $config
    $proc = Start-Process -FilePath $setup -ArgumentList @('/configure', ('"' + $config + '"')) -PassThru
    if (!$proc.WaitForExit(300000)) { throw 'Setup timeout' }
    Write-Host "LAB-Office setup=$($proc.ExitCode)"
    if ($proc.ExitCode -ne 0 -or (Get-ItemPropertyValue $policy -Name ViewerMode) -ne 1) {
        throw 'Viewer setup failed'
    }
    New-Item -Type File -Path (Join-Path $work 'office-ready') | Out-Null
    foreach ($exe in @('WINWORD', 'EXCEL', 'POWERPNT')) {
        $app = Join-Path $env:ProgramFiles "Microsoft Office\root\Office16\$exe.EXE"
        if (Test-Path $app) { Write-Host "LAB-Office $exe $((Get-Item $app).VersionInfo.FileVersion)" }
    }
} catch { throw "Office preparation failed. $($_.Exception.Message)" }
