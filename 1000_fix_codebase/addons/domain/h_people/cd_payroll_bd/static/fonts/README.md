# Lohit Bengali (payslip and report font, first in the stack)

`Lohit-Bengali.ttf`, Lohit Bengali 2.91.5, Copyright 2006 Modular Infotech Pvt Ltd,
licensed under the SIL Open Font License 1.1 (`OFL-Lohit-Bengali.txt`). Taken unmodified
from the Debian package fonts-lohit-beng-bengali 2.91.5-4 (owner approval, 2 Dec 2026).
It carries the legacy `beng` OpenType tables, which the PDF engine's old shaper (wkhtmltopdf)
applies: reph and ya-phala (কর্মী, প্রদত্ত, ব্যাংক) are shaped, where Noto Sans Bengali came out
decomposed (কমর্ী). Noto stays embedded as the fallback.

# Noto Sans Bengali (payslip font)

`NotoSansBengali-Regular.ttf` and `NotoSansBengali-Bold.ttf`, version 3.011,
Copyright 2025 The Noto Project Authors (https://github.com/notofonts/bengali).

Licensed under the SIL Open Font License, Version 1.1
(https://openfontlicense.org). The licence travels with the font files; the
fonts are embedded unmodified in the Bengali payslip PDF
(`report/report_payslip_bn.xml`, `fix.payslip._payslip_font_css`) so the PDF
engine never falls back to a font without Bengali glyphs or the Taka sign
(ERP readiness D5, TR-07).
