# Creates a shortcut in the Startup folder so GestureScroll starts with Windows, in the tray only (webcam stays off until Ctrl+Alt+S).
# Remove it with:  Remove-Item "$([Environment]::GetFolderPath('Startup'))\GestureScroll.lnk"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'GestureScroll.lnk'
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath = Join-Path $root '.venv\Scripts\pythonw.exe'
$s.Arguments = '"' + (Join-Path $root 'GestureScroll.pyw') + '" --tray'
$s.WorkingDirectory = $root
$s.IconLocation = Join-Path $root 'assets\icon.ico'
$s.Description = 'GestureScroll: scroll with your hand'
$s.Save()
"Created: $lnk"
