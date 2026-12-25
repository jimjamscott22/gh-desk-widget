<#
.SYNOPSIS
    Installs the GitHub desktop widget for the current user.
.DESCRIPTION
    Builds the Python environment with uv, then adds shortcuts so the widget
    appears in the Start menu and starts when you sign in. No admin rights needed.
.EXAMPLE
    .\install.ps1
.EXAMPLE
    .\install.ps1 -WidgetArgs '--commits 8 --prs 3'
.EXAMPLE
    .\install.ps1 -NoStartup
.EXAMPLE
    .\install.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    # Extra options for the widget, kept in the shortcuts.
    [string]$WidgetArgs = '',
    # Add the Start menu entry only.
    [switch]$NoStartup,
    # Remove the shortcuts and saved settings.
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'

$exe = Join-Path $PSScriptRoot '.venv\Scripts\gh-widget.exe'
$startupLink = Join-Path ([Environment]::GetFolderPath('Startup')) 'GitHub widget.lnk'
$menuLink = Join-Path ([Environment]::GetFolderPath('Programs')) 'GitHub widget.lnk'

if ($Uninstall) {
    $settings = Join-Path $env:APPDATA 'gh-desk-widget'
    foreach ($path in $startupLink, $menuLink, $settings) {
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse }
    }
    Write-Host 'Shortcuts and settings removed. Quit the widget from its right-click menu, then delete this folder.'
    return
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'uv is not installed. Run "winget install --id=astral-sh.uv -e", open a new terminal, and try again.'
}

# uv reports progress on stderr, which Windows PowerShell can mistake for a failure.
$ErrorActionPreference = 'Continue'
uv sync --project $PSScriptRoot --no-dev --quiet
$ErrorActionPreference = 'Stop'
if ($LASTEXITCODE -ne 0) { throw 'uv could not set up the widget. See the message above.' }

$links = @($menuLink)
if ($NoStartup) {
    if (Test-Path -LiteralPath $startupLink) { Remove-Item -LiteralPath $startupLink }
} else {
    $links += $startupLink
}

$shell = New-Object -ComObject WScript.Shell
foreach ($path in $links) {
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $exe
    $link.Arguments = $WidgetArgs
    $link.WorkingDirectory = $PSScriptRoot
    $link.IconLocation = Join-Path $PSScriptRoot 'docs\icon.ico'
    $link.Description = 'Latest GitHub commits and open pull requests'
    $link.Save()
}

Start-Process -FilePath $menuLink
Write-Host 'Installed. The widget is on your desktop.'

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    Write-Host 'Showing public repos only. For private ones: "winget install --id GitHub.cli -e", then "gh auth login".'
}
