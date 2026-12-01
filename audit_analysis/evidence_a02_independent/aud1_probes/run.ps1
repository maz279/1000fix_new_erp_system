param([string]$probe)
$W = "C:\software_project\software_project_14\1000 fix\a02aud-wt\1000_fix_codebase"
Set-Location $W
$env:PYTHONPATH = $W; $env:TZ = "UTC"; $env:PYTHONWARNINGS = "ignore"
$out = $probe -replace '\.py$', '.out.txt'
$slot = & python "$env:TEMP\a04erp\slot.py" acquire aud1 2>$null
try {
  cmd /c "`".venv\Scripts\python.exe`" vendor/odoo/odoo-bin shell -c infra/odoo-conf/local.resolved.conf -d fix_real_a02aud --no-http --log-level=error < `"$probe`" > `"$out`" 2>&1"
} finally { & python "$env:TEMP\a04erp\slot.py" release $slot 2>$null }
Get-Content $out | Where-Object { $_ -notmatch 'DeprecationWarning|py.warnings|^\s+File |^\s+odoo\.|^\s+command\(|^\s+self\.|^\s+registry|^\s+return |^\s+load_|^\s+__import__|^\s+from \.|^\s+class |^\s+warnings\.|^<module>|^\s*$|_sql_constraints|odoo.fields:|^fix\\a02aud|unknown parameter|^relevant model|^parameter|^unknown' } | Select-Object -Last 250
