@echo off
cd /d "C:\software_project\software_project_14\1000 fix\a02aud-wt\1000_fix_codebase"
set PYTHONPATH=C:\software_project\software_project_14\1000 fix\a02aud-wt\1000_fix_codebase
set TZ=UTC
.venv\Scripts\python.exe vendor/odoo/odoo-bin shell -c infra/odoo-conf/local.resolved.conf -d fix_real_a02aud --no-http --log-level=error < "%~1" > "%~2" 2>&1
