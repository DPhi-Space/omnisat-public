param(
    [ValidateSet('Install', 'Start', 'Finish', 'Remove')]
    [string]$Mode,
    [string]$ConfigBase64
)
$ErrorActionPreference = 'Stop'
$bridgeRoot = Join-Path $env:LOCALAPPDATA 'OmniCloud\WslEnrollment'
$scriptPath = Join-Path $bridgeRoot 'bridge.ps1'
$launcherPath = Join-Path $bridgeRoot 'callback.exe'
$manifestPath = Join-Path $bridgeRoot 'manifest.json'
$activePath = Join-Path $bridgeRoot 'active.json'
$key = 'HKCU:\Software\Classes\com.cloudflare.warp'
$owner = 'OmniCloud.WslEnrollment.v1'
$config = $null
if ($ConfigBase64) {
    $config = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($ConfigBase64)) | ConvertFrom-Json
}

function With-Lock([scriptblock]$Action) {
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $mutex = New-Object Threading.Mutex($false, "Local\OmniCloudWslEnrollment-$sid")
    $held = $false
    try {
        try { $held = $mutex.WaitOne(5000) }
        catch [Threading.AbandonedMutexException] { $held = $true }
        if (-not $held) { throw 'Another enrollment operation is busy. Retry setup.' }
        & $Action
    } finally {
        if ($held) { $mutex.ReleaseMutex() }
        $mutex.Dispose()
    }
}
function Read-Active {
    if (Test-Path -LiteralPath $activePath) {
        return Get-Content -Raw -Encoding UTF8 -LiteralPath $activePath | ConvertFrom-Json
    }
    return $null
}
function Assert-Owned {
    if (-not (Test-Path -LiteralPath $manifestPath)) { throw 'Windows callback handler is not owned by OmniCloud. Review the Windows default app for com.cloudflare.warp.' }
    $manifest = Get-Content -Raw -Encoding UTF8 -LiteralPath $manifestPath | ConvertFrom-Json
    if ($manifest.owner -ne $owner -or -not (Test-Path -LiteralPath $scriptPath)) { throw 'Windows bridge ownership could not be verified.' }
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $scriptPath).Hash -ne $manifest.hash) { throw 'Windows bridge was modified; review it before rerunning setup.' }
    if (-not (Test-Path -LiteralPath "$key\shell\open\command")) { throw 'Windows callback registration was changed; review it before rerunning setup.' }
    if ((Get-Item -LiteralPath "$key\shell\open\command").GetValue('') -ne $manifest.command -or
        (Get-Item -LiteralPath $key).GetValue('OmniCloudOwner') -ne $owner -or
        (Get-Item -LiteralPath $key).GetValue('') -ne 'URL:OmniCloud WSL enrollment' -or
        (Get-Item -LiteralPath $key).GetValue('URL Protocol') -ne '') { throw 'Windows callback registration belongs to another application or was modified.' }
    # Refuse to delete or update registry trees with additional application data.
    $items = @((Get-Item -LiteralPath $key)) + @(Get-ChildItem -Recurse -LiteralPath $key)
    if ($items.Count -ne 4) { throw 'Windows callback registration has additional data; review it manually.' }
    foreach ($item in $items) {
        $names = @($item.GetValueNames())
        if ($item.Name -eq (Get-Item -LiteralPath $key).Name) {
            if ($names.Count -ne 3 -or $names -notcontains '' -or $names -notcontains 'URL Protocol' -or $names -notcontains 'OmniCloudOwner') { throw 'Windows callback registration was modified.' }
        } elseif ($item.Name -eq (Get-Item -LiteralPath "$key\shell\open\command").Name) {
            if ($names.Count -ne 1 -or $names[0] -ne '') { throw 'Windows callback command was modified.' }
        } elseif ($names.Count -ne 0) { throw 'Windows callback registration was modified.' }
    }
    if (-not (Test-Path -LiteralPath $launcherPath) -or (Get-FileHash -Algorithm SHA256 -LiteralPath $launcherPath).Hash -ne $manifest.launcherHash) { throw 'Windows callback launcher was modified; review it manually.' }
    return $manifest
}

try {
    With-Lock {
        switch ($Mode) {
            'Install' {
                $choice = 'HKCU:\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\com.cloudflare.warp\UserChoice'
                if ((Test-Path -LiteralPath $choice) -and
                    ((Get-ItemProperty -LiteralPath $choice).ProgId -ne 'com.cloudflare.warp' -or -not (Test-Path -LiteralPath $manifestPath))) { throw 'Windows has an explicit default app for com.cloudflare.warp. Review that association in Windows Settings before installing the WSL bridge.' }
                if ((Test-Path -LiteralPath $key) -or (Test-Path -LiteralPath $manifestPath)) { $null = Assert-Owned }
                elseif (Test-Path 'Registry::HKEY_CLASSES_ROOT\com.cloudflare.warp') { throw 'Another Windows application owns com.cloudflare.warp. Review its protocol association before installing the WSL bridge.' }
                elseif (Test-Path -LiteralPath $bridgeRoot) { throw 'Unrecognized Windows bridge directory; review it manually.' }
                $active = Read-Active
                if ($active -and [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -lt $active.deadline) { throw 'Another WSL enrollment is active. Finish it or wait five minutes.' }
                $source = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($config.launcher))
                $staged = [IO.Path]::GetTempFileName() + '.exe'
                try {
                    Add-Type -TypeDefinition $source -Language CSharp -ReferencedAssemblies @('System.dll', 'System.Core.dll', 'System.Xml.dll', 'System.Runtime.Serialization.dll', 'System.Windows.Forms.dll') -OutputAssembly $staged -OutputType WindowsApplication
                    $null = New-Item -ItemType Directory -Force -Path $bridgeRoot
                    Move-Item -Force -LiteralPath $staged -Destination $launcherPath
                } finally {
                    if (Test-Path -LiteralPath $staged) { Remove-Item -LiteralPath $staged }
                    $temporary = $staged.Substring(0, $staged.Length - 4)
                    if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary }
                }
                [IO.File]::WriteAllBytes($scriptPath, [Convert]::FromBase64String($config.script))
                $command = '"' + $launcherPath + '" "%1"'
                $null = New-Item -Force -Path "$key\shell\open\command"
                Set-Item -LiteralPath $key -Value 'URL:OmniCloud WSL enrollment'
                $null = New-ItemProperty -LiteralPath $key -Name 'URL Protocol' -Value '' -PropertyType String -Force
                $null = New-ItemProperty -LiteralPath $key -Name 'OmniCloudOwner' -Value $owner -PropertyType String -Force
                Set-Item -LiteralPath "$key\shell\open\command" -Value $command
                @{owner=$owner; hash=(Get-FileHash -Algorithm SHA256 -LiteralPath $scriptPath).Hash; launcherHash=(Get-FileHash -Algorithm SHA256 -LiteralPath $launcherPath).Hash; command=$command} | ConvertTo-Json | Set-Content -Encoding UTF8 -LiteralPath $manifestPath
            }
            'Start' {
                $null = Assert-Owned
                $active = Read-Active
                if ($active -and [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -lt $active.deadline) { throw 'Another WSL enrollment is active. Finish it or wait five minutes.' }
                $json = @{id=$config.id; arguments=$config.arguments; deadline=([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()+300); consumed=$false} | ConvertTo-Json
                [IO.File]::WriteAllText($activePath, $json, (New-Object Text.UTF8Encoding($false)))
            }
            'Finish' {
                $active = Read-Active
                if ($active -and $active.id -eq $config.id) { Remove-Item -LiteralPath $activePath }
            }
            'Remove' {
                if (-not (Test-Path -LiteralPath $bridgeRoot)) { return }
                $null = Assert-Owned
                $active = Read-Active
                if ($active -and [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -lt $active.deadline) { throw 'An enrollment is active; finish it before uninstalling the bridge.' }
                $files = @(Get-ChildItem -Force -LiteralPath $bridgeRoot)
                if (@($files | Where-Object { $_.Name -notin @('bridge.ps1', 'callback.exe', 'manifest.json', 'active.json') }).Count) { throw 'Windows bridge directory contains other files; review it manually.' }
                Remove-Item -Recurse -LiteralPath $key
                foreach ($file in $files) { Remove-Item -LiteralPath $file.FullName }
                Remove-Item -LiteralPath $bridgeRoot
            }
            default { throw 'Invalid bridge operation.' }
        }
    }
    [Console]::Out.WriteLine('OMNICLOUD_BRIDGE_OK')
} catch {
    # Administrative operations contain routing metadata only, never a callback.
    [Console]::Error.WriteLine('Windows enrollment bridge: ' + $_.Exception.Message)
    exit 1
}
