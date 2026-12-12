"""Read-only local Windows inventory. No device identifiers leave this local API."""

import base64
import json
import os
import subprocess
import sys

from pydantic import BaseModel, Field


class NetworkInformation(BaseModel):
    name: str
    addresses: list[str] = Field(default_factory=list)
    mac: str | None = None


class SystemInformation(BaseModel):
    cpu: str | None = None
    memory_bytes: int | None = None
    resolution: str | None = None
    operating_system: str | None = None
    computer_name: str | None = None
    networks: list[NetworkInformation] = Field(default_factory=list)
    reason: str = ""


SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
function Read-Class($name) {
  try { Get-CimInstance -ClassName $name -ErrorAction Stop } catch { }
}
$cpu = @(Read-Class 'Win32_Processor')
$computer = Read-Class 'Win32_ComputerSystem'
$os = Read-Class 'Win32_OperatingSystem'
$video = @(Read-Class 'Win32_VideoController' | Where-Object {
  $_.CurrentHorizontalResolution -gt 0 -and $_.CurrentVerticalResolution -gt 0
})
$networks = @(Read-Class 'Win32_NetworkAdapterConfiguration' | Where-Object {
  $_.IPEnabled -and $_.IPAddress
} | Sort-Object Index | ForEach-Object {
  @{name=$_.Description; addresses=@($_.IPAddress); mac=$_.MACAddress}
})
@{
 cpu=($cpu.Name -join ' / ')
 memory_bytes=$(if ($computer.TotalPhysicalMemory) {
   [long]$computer.TotalPhysicalMemory
 } else { $null })
 resolution=(($video | ForEach-Object {
   "$($_.CurrentHorizontalResolution) × $($_.CurrentVerticalResolution)"
 }) -join ' / ')
 operating_system=$(if ($os) { "$($os.Caption) $($os.OSArchitecture)" } else { $null })
 computer_name=$computer.Name
 networks=$networks
} | ConvertTo-Json -Depth 5 -Compress
"""


def read_system_information() -> SystemInformation:
    if sys.platform != "win32":
        return SystemInformation(reason="系统信息读取仅支持 Windows")
    try:
        executable = os.path.join(
            os.environ.get("SystemRoot", r"C:\Windows"),
            "System32", "WindowsPowerShell", "v1.0", "powershell.exe",
        )
        result = subprocess.run(
            [executable, "-NoProfile", "-NonInteractive", "-EncodedCommand",
             base64.b64encode(SCRIPT.encode("utf-16le")).decode("ascii")],
            capture_output=True, timeout=20, check=True, encoding="utf-8-sig",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        data = json.loads(result.stdout)
        for key in ("cpu", "resolution", "operating_system", "computer_name"):
            data[key] = data.get(key) or None
        return SystemInformation.model_validate(data)
    except (OSError, subprocess.SubprocessError, ValueError):
        return SystemInformation(reason="系统信息暂时无法读取，请刷新重试")
