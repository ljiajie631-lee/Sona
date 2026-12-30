# Run after cargo test --bin sayhand continuity. Only this throwaway form receives UIA actions.
param([switch]$Fixture, [string]$TestBinary)
$ErrorActionPreference = "Stop"
if ($Fixture) {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    $form = New-Object System.Windows.Forms.Form
    $form.Text = "Sona Skill Fixture"
    $form.StartPosition = "CenterScreen"
    $form.ClientSize = New-Object System.Drawing.Size(320, 180)
    $form.TopMost = $true
    $button = New-Object System.Windows.Forms.Button
    $button.Location = New-Object System.Drawing.Point(16, 16)
    $button.Size = New-Object System.Drawing.Size(288, 92)
    $button.Text = "Settings"
    $button.Add_Click({
        $button.Text = switch ($button.Text) {
            "Settings" { "Appearance" }
            "Appearance" { "Home" }
            "Home" { "Settings" }
        }
    })
    $noop = New-Object System.Windows.Forms.Button
    $noop.Location = New-Object System.Drawing.Point(16, 118)
    $noop.Size = New-Object System.Drawing.Size(288, 46)
    $noop.Text = "Refresh"
    $form.Controls.Add($button)
    $form.Controls.Add($noop)
    $timer = New-Object System.Windows.Forms.Timer
    $timer.Interval = 45000
    $timer.Add_Tick({$form.Close()})
    $form.Add_Shown({$form.Activate(); $timer.Start()})
    [void]$form.ShowDialog()
    return
}
if (!$TestBinary) { throw "Pass the current cargo test executable with -TestBinary" }
$child = Start-Process powershell.exe -PassThru -ArgumentList "-NoProfile -STA -File `"$PSCommandPath`" -Fixture"
try {
    $env:SONA_FIXTURE_PID = [string]$child.Id
    $shell = New-Object -ComObject WScript.Shell
    Start-Sleep -Seconds 2
    for ($i = 0; $i -lt 20; $i++) {
        if ($child.HasExited) { throw "Fixture process exited prematurely with code $($child.ExitCode)" }
        if ($shell.AppActivate("Sona Skill Fixture")) {
            Start-Sleep -Milliseconds 400
            break
        }
        Start-Sleep -Milliseconds 150
    }
    & $TestBinary isolated_live_demo --ignored --nocapture
    if ($LASTEXITCODE) {throw "Live skill verification failed"}
} finally {
    Remove-Item Env:SONA_FIXTURE_PID -ErrorAction SilentlyContinue
    if (!$child.HasExited) {[void]$child.CloseMainWindow()}
}
