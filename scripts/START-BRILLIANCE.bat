@echo off
chcp 65001 >nul
title Brilliance Auto-Swap Router (Uncensored IQ4R-V4 + DFlash2) - Port 18338
echo ====================================================================
echo   Brilliance Qwen4-35B-A3B Uncensored IQ4R-V4 + DFlash2
echo   Endpoint : http://127.0.0.1:18338/v1  (Dashboard: http://127.0.0.1:18338/)
echo   Models   : qwen4-256k-fast (default, 256K pure-VRAM + native vision, 208K auto-compact)
echo              qwen4-chat (256K OpenUncensored) / qwen4-512k-long (512K pure-VRAM, 448K auto-compact)
echo   Tip      : Double-click to cleanly restart; [X] frees VRAM; 15m idle unload.
echo ====================================================================
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=@(Get-CimInstance Win32_Process -Filter 'Name=''python.exe''' | Where-Object {$_.CommandLine -like '*brilliance_router.py*'}); $r=@(Get-Process -Name 'radiance','radiance-patched' -ErrorAction SilentlyContinue); if(($p.Count + $r.Count) -gt 0){ Write-Host '[startup] Stopping previous Brilliance instance...'; $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; $r | Stop-Process -Force -ErrorAction SilentlyContinue; Start-Sleep -Seconds 2 }; Write-Host '[startup] Top 5 GPU Dedicated VRAM processes:'; $c=(Get-Counter '\GPU Process Memory(*)\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples | Where-Object {$_.CookedValue -gt 0}; $by=@{}; foreach($s in $c){if($s.InstanceName -match 'pid_(\d+)_'){$id=[int]$matches[1];$by[$id]+=$s.CookedValue}}; $by.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 5 | ForEach-Object{ $pr=Get-Process -Id $_.Key -ErrorAction SilentlyContinue; Write-Host ('  {0,6} {1,-22} {2,7:N1} MiB' -f $_.Key,$pr.ProcessName,($_.Value/1MB)) }"
"C:\Program Files\Python312\python.exe" -X utf8 "E:\Brilliance\brilliance_router.py"
pause
